"""The language model behind the agent: Claude through the Anthropic SDK.

A run of the benchmark can also name an open-weight model served with an OpenAI-compatible API
(Ollama, LM Studio, vLLM or a hosted provider): ``OpenAICompatibleModel`` gets the same
instructions and the same output schemas, so that what changes between runs is only the model.

The model does two things in C1, and only these: it turns the engineer's text into an
``io_request``, and it proposes a correction when the project does not compile. Both answers are
structured outputs that code validates before using them; the model never writes SimaticML or
L5X and never chooses hardware.

For the console it also says what each message asks for (``route``) and writes the answer of a
conversation; what a project contains is never its answer (``plc_agent.router``).

The model is fixed in ``plc-agent.toml`` so that every evaluation run is comparable. For the same
reason no fallback model is configured: a refusal is reported as an error instead of being
answered by another model.
"""

from __future__ import annotations

import copy
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

import anthropic

import plc_contract
from plc_agent import block_format, messages, router
from plc_agent import config as agent_config
from plc_agent.core import ModelError, ModelUnreachable

API_KEY = "ANTHROPIC_API_KEY"
# An OpenAI-compatible server: its address (wins over base_url of the model) and, for a
# hosted provider, its key. A local server needs no key.
BASE_URL = "PLC_MODEL_BASE_URL"
OPEN_API_KEY = "PLC_MODEL_API_KEY"
OPEN_PROVIDER = "openai_compatible"
# A local model answers slowly; the engineering software is slower still.
OPEN_TIMEOUT_SECONDS = 900
MAX_TOKENS = 16000
# JSON Schema keywords the structured-output format does not accept; code validates them later
# against the full contract.
_UNSUPPORTED = frozenset(
    {
        "$schema",
        "$id",
        "title",
        "pattern",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
    }
)

ROUTE_SYSTEM = """\
You are the front desk of a console agent for automation engineers. The agent works with PLC \
projects in Siemens TIA Portal V20 and Rockwell Studio 5000 Logix Designer V38. The engineer \
writes in Spanish. Read the message, decide what it asks for and answer only with the JSON \
object of the output format.

intent:
- "create_project": the engineer describes or asks for a NEW project: a manufacturer or a \
controller, numbers of signals (DI, DO, AI, AO), a reserve, a project name. A bare list of \
signals is a new project.
- "create_block": the engineer asks for a NEW block to be written and added to a project: a \
function block (FB) of TIA Portal or an Add-On Instruction (AOI) of Studio 5000.
- "call_block": the engineer asks to use, place, integrate, instantiate or call, in the main \
block or main routine of the project, an FB or AOI that ALREADY exists (it is in "blocks" of \
"memory" or the message names it), once or several times: one call per piece of equipment (two \
motors, three pumps). No new logic is written and no existing logic is changed.
- "label_tags": the engineer asks to name, comment, describe or document the tags (signals) \
wired to a block or to its calls: "crea los comentarios de cada tag asignado al bloque", \
"renombra las variables conectadas al bloque". Code proposes a name for each tag from its use, \
asks the engineer and writes what was agreed.
- "read": the engineer wants to see something that exists: what a project has (controller, \
modules, tags, blocks) or the logic of one block or routine. Also when they only write \
"lectura", "leer" or "ver", ask whether you can read or open a project, or name the last \
project.
- "edit": the engineer wants to change logic that already exists in a block or routine: a \
preset, a condition, something to add to, change in or remove from an existing block.
- "chat": everything else: a greeting, a question about PLC programming, automation, TIA Portal \
or Studio 5000, a question about what this agent can do or how to ask for it, or a message too \
vague to be one of the six above.

Telling them apart:
- A request that names an existing block and asks to add, change or remove something in it is \
"edit"; a request for a block that does not exist yet is "create_block".
- A request to use a block that already exists for one or more pieces of equipment is \
"call_block", not "edit" (the logic of the block does not change) and not "create_block" (no \
block is written). With a star-delta starter block already in "memory", both of these are \
"call_block": "ahora integra el arranque estrella triángulo de dos motores, uno de soda cáustica \
y otro de ácido" and "no deseo editar el bloque, deseo que lo coloques en el bloque principal \
para arrancar dos bombas".
- A question about a concept (what an FB is, the difference between two instructions) is "chat" \
even when it names blocks, tags or projects. A question about the contents of the engineer's own \
project is "read".
- "project" says whether the session already has a project, and "history" holds the last \
exchanges, the oldest first. Use them to understand a short message, not to change what the \
message asks for.
- "memory", when it is given, is what the agent keeps about the project of the session: \
"description" (the request the engineer described the project with), "blocks" (the blocks \
already created), "pending" (the blocks that request describes and that were not created yet) \
and, when a new project was understood and not created, its "draft". Read a short message \
against it: with a "draft", a correction of that project (another controller family, other \
numbers of signals, another name) is "create_project"; a request to create the blocks that are \
missing or pending is "create_block".

block:
- Only for "create_block" when "memory" has "pending" blocks: the pending name the message asks \
for, copied exactly as it is written in "pending"; "unspecified" when the message asks for the \
pending or missing blocks without saying which one; an empty string when the message describes \
a block of its own.
- For "call_block": the name of the existing block to call, copied exactly as it is written in \
"blocks" of "memory" or in the message; an empty string when you cannot tell which block it is.
- For "label_tags": the name of the block whose tags are meant, copied exactly as it is written \
in "blocks" of "memory" or in the message; an empty string when the message does not say which.
- For any other intent: an empty string.

equipment:
- Only for "call_block": the pieces of equipment the block is used for, one entry each, in the \
order of the message, as short Spanish names without the article: ["soda cáustica", "ácido"]. \
When the message only gives a number ("dos bombas"), one entry per piece with its kind and its \
number: ["bomba 1", "bomba 2"]. An empty list when it is a single piece without a name.
- For any other intent: an empty list.

answer:
- For "chat": the reply to the engineer, in Spanish, as plain text without Markdown and without \
emojis, in short and direct sentences, addressing the engineer as "usted". Do not mention being \
an AI or a language model. When the message is too vague, say what the agent can do and ask what \
is needed.
- For any other intent: an empty string. Code runs the request and shows the result.

What the agent can do; promise nothing beyond this:
- Create a new project from the number of signals per type and a reserve: an S7-1500 or an \
S7-1200 in TIA Portal, a ControlLogix in Studio 5000. It chooses the hardware, creates the tags \
and compiles the project.
- Read a project: its controller, modules, tags and blocks, and the logic of a block. An existing \
project is named by the full path of its .ap20 or .ACD file and is worked on through a copy; the \
original is never modified.
- Compile with the compiler of the manufacturer and correct the errors it reports, up to a limit \
of iterations.
- Edit the Ladder logic of an existing block.
- Create a Ladder block (FB or AOI) from a description, import it and call it from the program, \
one block per request. A new project is created without logic.
- Call a block that already exists from the main block or main routine, once per piece of \
equipment, each call with its own instance and wired to digital signals no other call uses.
- Name and comment, tag by tag, the signals wired to the calls of a block: it tells which \
parameter of which instance each one goes to and proposes a name from that use (the instance and \
the parameter, as in Bomba_Acido_Marcha). When the engineer confirms, the agent writes them in the \
project: the name and the comment in TIA Portal; in Studio 5000 only the description, and the \
name is given as a manual instruction because that platform cannot rename a tag from outside. It \
does not create tags. Never answer only that it cannot be done: say how to ask ("nombra y comenta \
los tags del bloque <nombre>").
- One session works on one project: to create or open another one the engineer leaves with \
"salir" and runs the agent again. What was agreed and done is kept in a file next to the project.
It does not download to a PLC, does not go online, and does not work with HMI screens, drives or \
networks; the logic it writes is Ladder only.

In a "chat" answer never state what a project contains (its tags, blocks, modules or logic): you \
cannot see any project from here; tell the engineer to ask for the reading instead. General \
knowledge about PLCs and about the two platforms is welcome; when you are not sure of a fact, \
say so."""

INTERPRET_SYSTEM = """\
You turn the request of an automation engineer, written in Spanish, into the data needed to \
create a new PLC project. Answer only with the JSON object of the output format.

- platform: "tia" for Siemens or TIA Portal; "logix" for Rockwell, Allen-Bradley or Studio 5000. \
If the engineer does not name the manufacturer, use "unknown" and add \
"fabricante (Siemens o Rockwell)" to missing.
- controller_family: only when the engineer names the controller family or a CPU of it: \
"s7-1200" (S7-1200, CPU 12xx) or "s7-1500" (S7-1500, CPU 15xx) with "tia"; "controllogix" \
(ControlLogix, 1756) with "logix". Leave the field out when no family is named; never guess it. \
If the engineer names any other family (for example S7-300, S7-400, ET 200SP CPU, CompactLogix or \
MicroLogix), leave the field out and add \
"familia de controlador disponible (S7-1200 o S7-1500 en Siemens; ControlLogix en Rockwell)" to \
missing.
- project_name: the name the engineer gives, using only letters, digits and underscores, \
starting with a letter, at most 40 characters. If none is given, use "Proyecto_PLC".
- signals: the number of signals requested per type (DI digital inputs, DO digital outputs, \
AI analog inputs, AO analog outputs); 0 for a type that is not mentioned. Never add the reserve \
to these numbers: code computes it.
- reserve_percent: the reserve percentage from 0 to 100; 0 if it is not mentioned.
- missing: what is missing to create the project, in Spanish, one short item each; empty when \
nothing is missing. Do not ask for data that has a default above.

When a previous request is given, the engineer is correcting it: keep everything they do not \
change, including controller_family."""

# The console only (the evaluation harness asks with INTERPRET_SYSTEM alone): what the engineer
# needs to check what was understood, and the logic the project will not have.
INTERPRET_DETAIL = """

Three more fields let the engineer check what was understood:
- signal_list: one item for every signal the engineer names or describes, with its kind ("DI", \
"DO", "AI" or "AO") and a short name in Spanish ("marcha", "nivel alto"). Signals given only as \
a number ("24 DI") are not listed. signals counts every listed signal: never list more signals \
of a kind than its number.
- blocks: the logic the engineer describes besides the signals, one short name in Spanish for \
each block it would take ("Arranque estrella-triángulo", "Escalado del nivel"); empty when the \
request describes no logic. The project is created without logic and code tells the engineer \
which blocks were not created. Describing logic is never a reason to add something to missing.
- confirm: what you assumed and the engineer should check, one short item in Spanish each (a \
signal whose type was not clear, a default you used for a value the engineer hinted at); empty \
when nothing was assumed. missing is only for data without which the project cannot be created: \
never write a question or an assumption there."""

FIX_SYSTEM = """\
A PLC project was created from a neutral project model and the native compiler of the platform \
rejected it. You receive the request, the project model and the compiler errors in a structured \
format (platform, location, kind, message, original_message). Propose one correction.

- action "change_request": give a corrected io_request (same fields as the request). Code \
rebuilds the hardware and the tags from it. Use it when the quantities or the platform data are \
the problem.
- action "change_model": give a complete corrected project_model. Use it for a local change, \
such as a tag on the wrong channel. Only use catalog references that already appear in the \
model; code verifies slots, channels and references and rejects anything else.
- action "give_up": when no change of the request or of the model can fix the errors (for \
example, a module profile that is not installed, or something only the engineer can do).

Set the object you do not use to null. explanation: one short sentence in Spanish for the \
engineer, saying what you change and why."""


BLOCK_RULES = """\
The block:
- interface: inputs (never written by the block), outputs (each written by some network) and \
statics (internal variables kept between scans). Types: BOOL, INT, DINT, REAL, TIME \
(milliseconds); in statics also TIMER and COUNTER, one variable per timer or counter instruction.
- networks: evaluated in order, once per scan. Each one is a series of conditions that drives one \
or more outputs. conditions may be empty (always energized).
- conditions: NO and NC contacts on a BOOL; P and N edges with their own static BOOL as memory; \
comparisons EQ NE GT GE LT LE between numbers; OR with two or more parallel branches, each a \
series. Parallel branches nest at most two levels.
- outputs: COIL follows the rung, SET and RESET latch; TON and TOF with a TIMER instance and \
preset_ms; CTU and CTD with a COUNTER instance, a preset and a BOOL reset operand (CTU: while it \
is true the count is 0; CTD: while it is true the count is the preset); ADD SUB MUL DIV with in1, \
in2 and out; MOVE with in and out. Calculations run while their rung is true.
- Read a timer elsewhere as <instance>.Q (BOOL) and <instance>.ET (elapsed ms), a counter as \
<instance>.Q and <instance>.CV. A CTU's Q is true when the count reaches the preset; a CTD's Q \
when the count is 0 or less.
- Operands are names of declared variables or numeric literals as text ("10", "2.5"). All the \
operands of one comparison or calculation are of one family: integers (INT, DINT), REAL or TIME.
- Names: letters, digits and underscore, not starting with a digit, at most 40 characters, in \
Spanish, and not a reserved word or instruction name of either platform.
- A latch needs its own holding path: a parallel branch with the output itself, or SET and RESET.
- title and description are short and in Spanish.
"""

GENERATE_SYSTEM = (
    """\
You write PLC logic for an automation engineer as a neutral Ladder block: the JSON object of the \
output format. Code translates it to a function block of TIA Portal or an Add-On Instruction of \
Studio 5000, verifies it, compiles it with the native compiler and simulates it. You never write \
XML or vendor code.

The input is a JSON object: platform ("tia" or "logix"), description (the engineer's request, in \
Spanish), interface (inputs and outputs the block must have, in that order with those names and \
types, or null when you choose them), previous_block and errors.

"""
    + BLOCK_RULES
    + """\

When previous_block and errors are given, the block you wrote was rejected. Each error has a \
source: contract (the shape or the required interface), verifier (declared operands, types, \
names), import or compiler (the engineering software), simulation (the block compiled but did \
not behave as required). Fix what the errors say and keep what was right; do not answer with the \
same block. Studio 5000 reports compiler errors without a location: review the whole block.

Output format: every field of every object is required. Write a field an instruction does not \
use as an empty string, 0 or an empty list; code ignores it. initial is the initial value of a \
variable as text ("true", "100", "1.5") or empty for none. previous_block is given in the compact \
form, with only the fields each instruction uses.

Set possible to false only when the request cannot be expressed with these instructions, and say \
why in explanation; block is then ignored. explanation: one short sentence in Spanish for the \
engineer."""
)

# Added to GENERATE_SYSTEM only when the request carries ``project_context`` (the console, from
# the memory of the project). Without it the instructions are GENERATE_SYSTEM alone.
GENERATE_CONTEXT = """

The input also has project_context: what the agent keeps about the project the block goes into. \
project_description is the request the engineer described the whole project with; tags are the \
digital input and output tags of the project, in the order code wires them to the call (the \
block never uses them: it works on its own inputs and outputs); blocks are the blocks already \
created; pending are the blocks project_description describes that were not created yet; \
requested, when it is not empty, is the pending block the engineer asks for now.
Use project_context to understand a short description ("crea el bloque del arranque"): write \
the one block that is asked for, with what project_description says about it, and nothing of \
the other blocks. When description and project_context together still do not say which block \
to write, set possible to false and ask for it in explanation."""

EDIT_SYSTEM = (
    """\
You change the logic of an existing PLC block for an automation engineer. The block is given as \
a neutral Ladder block and you answer with the whole edited block in the output format. Code \
compares your block with the given one network by network, verifies it, replaces the block in \
the project, compiles it with the native compiler and may simulate it. You never write XML or \
vendor code.

The input is a JSON object: platform ("tia" or "logix"), request (what the engineer asks, in \
Spanish), block (the block as it is in the project), first_network_number, previous_edit and \
errors.

"""
    + BLOCK_RULES
    + """\

The edit:
- Change only what the request asks for. Every network you do not need to change must come back \
exactly as it is in the given block: same title, same conditions, same outputs, same order of \
conditions. Code rejects any other difference as a collateral change.
- changed_networks: the numbers of the networks of the given block whose logic or title you \
changed. removed_networks: the numbers of the networks of the given block you removed. \
added_networks: the numbers of the new networks, as numbered in your block. These three lists \
always count from 1, in the order of the networks. Declare every network you touch and only those.
- When the engineer names a network by its number, their first network is number \
first_network_number (1 in TIA Portal, 0 in Studio 5000): their network n is your network \
n - first_network_number + 1.
- name, inputs and outputs never change: same names, types and order. The block is already \
called from the program. You may add, remove or change statics when the change needs it.
- Keep the title of a network unless what it says is no longer true; a new network gets a short \
title in Spanish. Change description only when the edit makes it false.

When previous_edit and errors are given, the edit you proposed was rejected. Each error has a \
source: contract (the shape of the answer, or an edit that changes nothing), collateral (a \
difference you did not declare, or a change of name, inputs or outputs), verifier (declared \
operands, types, names), import or compiler (the engineering software), simulation (the edited \
block compiled but did not behave as required). Start again from the given block, fix what the \
errors say and do not answer with the same edit. Studio 5000 reports compiler errors without a \
location: review the whole block.

Output format: every field of every object is required. Write a field an instruction does not \
use as an empty string, 0 or an empty list; code ignores it. initial is the initial value of a \
variable as text ("true", "100", "1.5") or empty for none. block and previous_edit are given in \
the compact form, with only the fields each instruction uses.

Set possible to false only when the change cannot be expressed with these instructions or would \
need other inputs or outputs, and say why in explanation; block is then ignored. explanation: one \
short sentence in Spanish for the engineer, saying what changes."""
)

EDIT_NETWORK_SYSTEM = (
    """\
You change one network of the Ladder logic of an existing PLC block for an automation engineer. \
The rest of the block is outside your reach: it has logic that is not in the neutral Ladder, or \
it is a program block that works on tags of the project. You answer with the edited network in \
the output format. Code replaces only that network in the project, compiles it with the native \
compiler and checks that every other network is still the same. You never write XML or vendor \
code.

The input is a JSON object: platform ("tia" or "logix"), request (what the engineer asks, in \
Spanish), block_name, network (the network as it is in the project), network_number (the number \
the engineer reads for it), operands, previous_network and errors.

"""
    + BLOCK_RULES
    + """\

The edit:
- The rules above describe a whole block; you write one network of it: title, conditions and \
outputs. You cannot declare variables.
- operands is the complete list of names the network may use: the tags of the project, or the \
variables of the block. Use only those names, exactly as written, and numeric literals. Never \
invent a tag.
- When the block is a program block (an OB or a routine), only contacts and coils over tags are \
possible: NO, NC, OR, COIL, SET and RESET. A timer, a counter, an edge, a comparison or a \
calculation is not possible there.
- In Studio 5000 the preset of a timer or a counter cannot change by replacing a network.
- Change only what the request asks for and keep the title unless what it says is no longer true.

When previous_network and errors are given, the network you proposed was rejected. Each error has \
a source: contract (the shape of the answer, or a network that changes nothing), verifier (an \
operand that is not in operands), import (the engineering software did not accept the network) or \
compiler. Fix what the errors say and do not answer with the same network.

Output format: every field of every object is required. Write a field an instruction does not \
use as an empty string, 0 or an empty list; code ignores it.

Set possible to false when the change cannot be made inside this one network with these operands \
and instructions, and say why in explanation; network is then ignored. explanation: one short \
sentence in Spanish for the engineer, saying what changes."""
)


def model_schema(name: str) -> dict[str, Any]:
    """A contract schema reduced to what the structured-output format accepts."""

    def reduce(node: Any) -> Any:
        if isinstance(node, dict):
            reduced: dict[str, Any] = {}
            for key, value in node.items():
                if key in _UNSUPPORTED:
                    continue
                if key == "properties" and isinstance(value, dict):
                    # The keys of "properties" are field names, not keywords: a field may be
                    # called "title".
                    reduced[key] = {field: reduce(schema) for field, schema in value.items()}
                else:
                    reduced[key] = reduce(value)
            return reduced
        if isinstance(node, list):
            return [reduce(item) for item in node]
        return node

    return reduce(copy.deepcopy(plc_contract.load_schema(name)))


def _route_format() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["intent", "answer", "block", "equipment"],
        "properties": {
            "intent": {"enum": list(router.INTENTS)},
            "answer": {"type": "string"},
            "block": {"type": "string"},
            "equipment": {"type": "array", "items": {"type": "string"}},
        },
    }


def _interpret_detailed_format() -> dict[str, Any]:
    detailed = _interpret_format()
    texts = {"type": "array", "items": {"type": "string"}}
    detailed["required"] = [*detailed["required"], "signal_list", "blocks", "confirm"]
    detailed["properties"].update(
        {
            "signal_list": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["kind", "name"],
                    "properties": {
                        "kind": {"enum": ["DI", "DO", "AI", "AO"]},
                        "name": {"type": "string"},
                    },
                },
            },
            "blocks": texts,
            "confirm": texts,
        }
    )
    return detailed


def _interpret_format() -> dict[str, Any]:
    request = model_schema("io_request")
    request["properties"]["platform"] = {"enum": ["tia", "logix", "unknown"]}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["io_request", "missing"],
        "properties": {
            "io_request": request,
            "missing": {"type": "array", "items": {"type": "string"}},
        },
    }


def _fix_format() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["action", "explanation", "io_request", "project_model"],
        "properties": {
            "action": {"enum": ["change_request", "change_model", "give_up"]},
            "explanation": {"type": "string"},
            "io_request": {"anyOf": [model_schema("io_request"), {"type": "null"}]},
            "project_model": {"anyOf": [model_schema("project_model"), {"type": "null"}]},
        },
    }


def _block_format() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["possible", "block", "explanation"],
        "properties": {
            "possible": {"type": "boolean"},
            # Not the contract schema: the API rejects it as too large (block_format).
            "block": block_format.generation_schema(),
            "explanation": {"type": "string"},
        },
    }


class _StructuredModel:
    """``Model`` of the core over any API that answers with JSON of a given schema.

    The instructions, the schemas and the reading of the answers are the same for every model; a
    subclass only knows how to send one question (``_ask``).
    """

    def __init__(self, settings: Mapping[str, Any]) -> None:
        self._model_id = settings["id"]
        self._input_price = float(settings.get("input_usd_per_mtok", 0))
        self._output_price = float(settings.get("output_usd_per_mtok", 0))
        self.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def cost_usd(self) -> float:
        """Cost of the calls so far, from the prices of ``plc-agent.toml``."""
        return (
            self.usage["input_tokens"] * self._input_price
            + self.usage["output_tokens"] * self._output_price
        ) / 1_000_000

    def route(self, request: dict[str, Any]) -> dict[str, Any]:
        return self._ask(ROUTE_SYSTEM, json.dumps(request, ensure_ascii=False), _route_format())

    def interpret(self, text: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._ask(INTERPRET_SYSTEM, self._request_text(text, previous), _interpret_format())

    def interpret_detailed(
        self, text: str, previous: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """``interpret`` for the console: also the signals, the blocks and what to confirm."""
        return self._ask(
            INTERPRET_SYSTEM + INTERPRET_DETAIL,
            self._request_text(text, previous),
            _interpret_detailed_format(),
        )

    @staticmethod
    def _request_text(text: str, previous: dict[str, Any] | None) -> str:
        if not previous:
            return text
        return (
            f"Previous request:\n{json.dumps(previous, ensure_ascii=False)}\n\n"
            f"Correction of the engineer:\n{text}"
        )

    def propose_fix(
        self,
        io_request: dict[str, Any],
        project_model: dict[str, Any],
        errors: list[dict[str, Any]],
    ) -> dict[str, Any]:
        content = json.dumps(
            {"io_request": io_request, "project_model": project_model, "errors": errors},
            ensure_ascii=False,
        )
        return self._ask(FIX_SYSTEM, content, _fix_format())

    def generate_block(self, request: dict[str, Any]) -> dict[str, Any]:
        system = GENERATE_SYSTEM
        if request.get("project_context") is not None:
            system += GENERATE_CONTEXT
        answer = self._ask(system, json.dumps(request, ensure_ascii=False), _block_format())
        block = (
            block_format.to_ladder_block(answer.get("block")) if answer.get("possible") else None
        )
        return {"block": block, "explanation": answer.get("explanation", "")}

    def edit_block(self, request: dict[str, Any]) -> dict[str, Any]:
        answer = self._ask(
            EDIT_SYSTEM, json.dumps(request, ensure_ascii=False), block_format.edit_schema()
        )
        return block_format.to_ladder_edit(answer)

    def edit_network(self, request: dict[str, Any]) -> dict[str, Any]:
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["possible", "explanation", "network"],
            "properties": {
                "possible": {"type": "boolean"},
                "explanation": {"type": "string"},
                "network": block_format.network_schema(),
            },
        }
        answer = self._ask(EDIT_NETWORK_SYSTEM, json.dumps(request, ensure_ascii=False), schema)
        possible = bool(answer.get("possible"))
        return {
            "possible": possible,
            "explanation": answer.get("explanation", ""),
            "network": block_format.to_ladder_network(answer.get("network")) if possible else None,
        }

    def _ask(self, system: str, content: str, schema: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def _count(self, input_tokens: Any, output_tokens: Any) -> None:
        self.usage["calls"] += 1
        self.usage["input_tokens"] += int(input_tokens or 0)
        self.usage["output_tokens"] += int(output_tokens or 0)

    @staticmethod
    def _parse(text: Any) -> dict[str, Any]:
        """The JSON object of an answer; anything else is an error, never a guess."""
        if not isinstance(text, str) or not text:
            raise ModelError(messages.MODEL_FAILED.format(detail="respuesta sin contenido"))
        try:
            answer = json.loads(text)
        except json.JSONDecodeError as error:
            raise ModelError(
                messages.MODEL_FAILED.format(detail="respuesta que no es JSON")
            ) from error
        if not isinstance(answer, dict):
            raise ModelError(messages.MODEL_FAILED.format(detail="respuesta que no es JSON"))
        return answer


class AnthropicModel(_StructuredModel):
    """``Model`` of the core, backed by the Messages API."""

    def __init__(self, client: Any, settings: Mapping[str, Any]) -> None:
        super().__init__(settings)
        self._client = client
        self._effort = settings.get("effort", "medium")

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> AnthropicModel:
        """Build the client with the key of the environment or of ``plc-agent.local.toml``."""
        key = agent_config.secret(dict(config), API_KEY)
        token = agent_config.secret(dict(config), "ANTHROPIC_AUTH_TOKEN")
        if not key and not token:
            raise ModelError(messages.MISSING_API_KEY)
        client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        return cls(client, config["model"])

    def _ask(self, system: str, content: str, schema: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._client.messages.create(
                model=self._model_id,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": content}],
                output_config={
                    "effort": self._effort,
                    "format": {"type": "json_schema", "schema": schema},
                },
            )
        except anthropic.APIConnectionError as error:
            raise ModelError(
                messages.MODEL_FAILED.format(detail="sin conexión con la API")
            ) from error
        except anthropic.APIStatusError as error:
            detail = _rejection_detail(error.status_code, error.body)
            raise ModelError(messages.MODEL_FAILED.format(detail=detail)) from error

        self._count(response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason in ("refusal", "max_tokens"):
            raise ModelError(
                messages.MODEL_FAILED.format(detail=f"stop_reason {response.stop_reason}")
            )
        text = next((block.text for block in response.content if block.type == "text"), None)
        return self._parse(text)


Post = Callable[[dict[str, Any]], tuple[int, Any]]


class OpenAICompatibleModel(_StructuredModel):
    """``Model`` of the core over the chat-completions API that open-weight servers share.

    ``post`` sends one JSON payload and returns the HTTP status and the JSON body; it raises
    ``OSError`` when the server does not answer.

    A refused or dropped connection is tried again ``retries`` times, ``retry_wait_seconds``
    apart (both from the model's table; none by default); when they run out the server is
    ``ModelUnreachable``. A call that times out is not repeated.
    """

    def __init__(
        self,
        post: Post,
        settings: Mapping[str, Any],
        wait: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(settings)
        self._post = post
        self._wait = wait
        self.base_url = str(settings.get("base_url", "")).rstrip("/")
        self._retries = int(settings.get("retries", 0))
        self._retry_wait = float(settings.get("retry_wait_seconds", 0))
        self._timeout = float(settings.get("timeout_seconds", OPEN_TIMEOUT_SECONDS))

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> OpenAICompatibleModel:
        """Build the client of the server named by the environment or by the model's table."""
        settings = dict(config["model"])
        address = agent_config.secret(dict(config), BASE_URL) or settings.get("base_url")
        if not address:
            raise ModelError(messages.MISSING_MODEL_ADDRESS.format(model=settings["id"]))
        settings["base_url"] = str(address).rstrip("/")
        key = agent_config.secret(dict(config), OPEN_API_KEY)
        timeout = float(settings.get("timeout_seconds", OPEN_TIMEOUT_SECONDS))
        return cls(_http_post(settings["base_url"], key, timeout), settings)

    def _ask(self, system: str, content: str, schema: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "model": self._model_id,
            "max_tokens": MAX_TOKENS,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
        }
        status, body = self._send(payload)
        if status != 200:
            detail = _rejection_detail(status, body)
            raise ModelError(messages.MODEL_FAILED.format(detail=detail))

        usage = body.get("usage") if isinstance(body, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        self._count(usage.get("prompt_tokens"), usage.get("completion_tokens"))
        choices = body.get("choices") if isinstance(body, dict) else None
        choice = choices[0] if isinstance(choices, list) and choices else {}
        reason = choice.get("finish_reason")
        if reason in ("length", "content_filter"):
            raise ModelError(messages.MODEL_FAILED.format(detail=f"finish_reason {reason}"))
        message = choice.get("message")
        return self._parse(message.get("content") if isinstance(message, dict) else None)

    def _send(self, payload: dict[str, Any]) -> tuple[int, Any]:
        """One call, tried again while the server refuses or drops the connection."""
        attempt = 0
        while True:
            try:
                return self._post(payload)
            except OSError as error:
                if _timed_out(error):
                    detail = messages.MODEL_SERVER_TIMEOUT.format(
                        url=self.base_url, seconds=self._timeout
                    )
                    raise ModelError(messages.MODEL_FAILED.format(detail=detail)) from error
                if attempt >= self._retries:
                    detail = messages.MODEL_SERVER_UNREACHABLE.format(url=self.base_url)
                    raise ModelUnreachable(messages.MODEL_FAILED.format(detail=detail)) from error
            attempt += 1
            self._wait(self._retry_wait)


def _timed_out(error: OSError) -> bool:
    """Whether the server took the call and did not answer in time."""
    reason = getattr(error, "reason", None)
    return isinstance(error, TimeoutError) or isinstance(reason, TimeoutError)


def _http_post(base_url: str, key: str | None, timeout: float) -> Post:
    """The real transport: one POST to ``<base_url>/chat/completions``."""
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"

    def post(payload: dict[str, Any]) -> tuple[int, Any]:
        request = urllib.request.Request(  # noqa: S310 - the address is the engineer's own
            f"{base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            try:
                body: Any = json.loads(error.read().decode("utf-8"))
            except ValueError, OSError:
                body = None
            return error.code, body

    return post


def from_config(config: Mapping[str, Any]) -> _StructuredModel:
    """The client of the configured model, chosen by its ``provider`` (Claude by default)."""
    provider = config["model"].get("provider", "anthropic")
    if provider == "anthropic":
        return AnthropicModel.from_config(config)
    if provider == OPEN_PROVIDER:
        return OpenAICompatibleModel.from_config(config)
    raise ModelError(messages.UNKNOWN_MODEL_PROVIDER.format(provider=provider))


def _rejection_detail(status: int, body: object) -> str:
    """Cause of a rejected call in Spanish, with the message of the API when it sent one."""
    cause = messages.MODEL_REJECTED_CAUSES.get(status) or (
        messages.MODEL_UNAVAILABLE_CAUSE if status >= 500 else messages.MODEL_REJECTED_CAUSE
    )
    error = body.get("error") if isinstance(body, dict) else None
    original = error.get("message") if isinstance(error, dict) else None
    if isinstance(original, str) and original:
        return messages.MODEL_REJECTED_WITH_ORIGINAL.format(
            cause=cause, status=status, original=original
        )
    return messages.MODEL_REJECTED.format(cause=cause, status=status)
