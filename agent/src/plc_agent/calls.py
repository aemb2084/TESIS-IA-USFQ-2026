"""C5, second half: call a block that already exists from the main block, once per equipment.

The engineer asks for an FB or an AOI of the project to be used for several pieces of equipment
(«two pumps, one of soda and one of acid»). Nothing is generated: the model only said which
block and which equipment (``plc_agent.router``), and code does everything else, because every
step has a single right answer:

    list -> interface -> calls that exist -> plan -> confirmation -> add_block_call -> compile

The calls that exist count as the first pieces of equipment; only the missing ones are added,
each with an instance named after its equipment and wired to signals no other call uses. There
is no correction loop: the model wrote nothing that could be corrected.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field, replace
from typing import Any

from plc_agent import messages
from plc_agent.c2 import mentions_main, named_block, unaccented
from plc_agent.c5 import (
    FALSE_LITERAL,
    MAIN_TARGET,
    BlockTarget,
    _error,
    call_arguments,
    free_tags,
    wiring_view,
)
from plc_agent.console import tables, theme
from plc_agent.console.views import Choice, Table
from plc_agent.core import Settings, Tools, Ui

__all__ = [
    "CallFlow",
    "CallOutcome",
    "asks_for_call",
    "deduce_calls",
    "free_tags",
    "instance_name",
    "missing_calls",
    "neutral_interface",
    "read_calls",
]

CALLABLE_KINDS = ("function_block", "aoi")
# The longest name of an instance (the pattern of add_block_call.input.schema.json).
INSTANCE_LENGTH = 40
# Kinds of equipment the engineer names: the prefix of an instance. A closed list.
EQUIPMENT_KINDS = {
    "bomba": "Bomba",
    "motor": "Motor",
    "valvula": "Valvula",
    "ventilador": "Ventilador",
    "compresor": "Compresor",
    "agitador": "Agitador",
    "mezclador": "Mezclador",
    "banda": "Banda",
    "cinta": "Cinta",
}
_KIND_WORD = re.compile(rf"(?<![a-z0-9_])({'|'.join(EQUIPMENT_KINDS)})(?:e?s)?(?![a-z0-9_])")
_FILLER_WORDS = {"de", "del", "la", "el", "los", "las", "un", "una", "al"}
# Verbs that ask for a block to be used somewhere, not for its logic to change. A closed list.
_CALL_VERB = re.compile(
    r"(?<![a-z0-9_])(colo(c|qu)\w*|llam\w*|integr\w*|instanci\w*|us[ae](r|lo|la|rlo|rla)?|utili[zc]\w*)"
    r"(?![a-z0-9_])"
)


def _word(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", re.IGNORECASE)


def missing_calls(equipment: int, existing: int) -> int:
    """How many calls are added: one per piece of equipment that has none yet."""
    return max(0, equipment - existing)


def asks_for_call(text: str, platform: str, known_blocks: list[str]) -> bool:
    """Whether a request to «edit» is really a request to call a block from the main block.

    It names the main block and either uses a verb of the closed list or names a block the
    agent created. The engineer is asked before anything is done.
    """
    if not mentions_main(text, platform):
        return False
    return bool(
        _CALL_VERB.search(unaccented(text))
        or named_block(text, [{"name": name} for name in known_blocks])
    )


def _slug(text: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9]+", unaccented(text))
    return [word[:1].upper() + word[1:] for word in words if word not in _FILLER_WORDS]


def instance_name(block: str, equipment: str, text: str, taken: set[str]) -> str:
    """The instance of a new call, named after its equipment; never one that exists.

    ``Bomba_Acido`` when the equipment or the message says what kind of equipment it is, the
    name of the block with the equipment otherwise, and the next number of the block for an
    equipment without a name. ``taken`` holds the names in use, in lower case.
    """
    words = _slug(equipment)
    if not words:
        number = 1
        while True:
            suffix = f"_{number:02d}"
            name = block[: INSTANCE_LENGTH - len(suffix)] + suffix
            if name.lower() not in taken:
                return name
            number += 1
    if words[0].lower() in EQUIPMENT_KINDS:
        base = "_".join(words)
    else:
        kinds = {found.group(1) for found in _KIND_WORD.finditer(unaccented(text))}
        prefix = EQUIPMENT_KINDS[kinds.pop()] if len(kinds) == 1 else block
        base = "_".join([prefix, *words])
    if base[0].isdigit():
        base = "_" + base
    name = base[:INSTANCE_LENGTH].rstrip("_")
    number = 1
    while name.lower() in taken:
        number += 1
        suffix = f"_{number}"
        name = base[: INSTANCE_LENGTH - len(suffix)].rstrip("_") + suffix
    return name


def deduce_calls(
    exported: dict[str, Any], target_block: str, blocks: list[str], tags: list[str]
) -> list[dict[str, Any]]:
    """The calls of the main block, read from the text of the networks outside the model.

    For a project whose memory does not keep its calls. Each network that names a known block
    or a tag of the project is one call: its operands are the tags found as whole words, in
    the order of the project. The instance and the parameters are not known.
    """
    found: list[dict[str, Any]] = []
    for network in exported.get("networks") or []:
        source = network.get("source") or ""
        if network.get("status") != "unsupported" or not source:
            continue
        operands = [tag for tag in tags if _word(tag).search(source)]
        named = [name for name in blocks if _word(name).search(source)]
        if not operands and not named:
            continue
        found.append(
            {
                "block": max(named, key=len, default=""),
                "instance": "",
                "target_block": target_block,
                "arguments": [{"parameter": "", "operand": operand} for operand in operands],
                "deduced": True,
            }
        )
    return found


def neutral_interface(exported: dict[str, Any]) -> dict[str, Any] | None:
    """The inputs and outputs of an exported block, with BOOL written as the neutral Ladder does.

    ``interface`` is as the platform gives it: TIA Portal writes ``Bool`` and Studio 5000
    ``BOOL`` (measured). A call is only wired by whether a parameter is BOOL.
    """
    interface = exported.get("interface")
    if not interface:
        return None
    return {
        section: [
            {**variable, "type": "BOOL"} if variable["type"].upper() == "BOOL" else dict(variable)
            for variable in interface.get(section) or []
        ]
        for section in ("inputs", "outputs")
    }


# A rung of Studio 5000 that calls an AOI: its name, then the instance and the operands.
_RUNG_CALL = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\(([^()]*)\)")
# The pins of a TIA Portal call that carry the power flow, not a parameter.
_FLOW_PINS = {"en", "eno"}


def read_calls(
    platform: str, exported: dict[str, Any], interfaces: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """The calls of the main block with their instance and the pin of each operand.

    They are read from the text of the networks outside the model, which is the text of the
    platform (measured): the FlgNet XML of TIA Portal names the pin of each wire; a rung of
    Studio 5000 lists the operands in the order of the interface of the AOI, so ``interfaces``
    holds the neutral interface of each block by its name. What cannot be read for certain is
    left out: nothing is guessed.
    """
    found: list[dict[str, Any]] = []
    for network in exported.get("networks") or []:
        source = network.get("source") or ""
        if network.get("status") != "unsupported" or not source:
            continue
        if platform == "tia":
            found += _tia_calls(source)
        else:
            found += _logix_calls(source, interfaces)
    return found


def _local(element: ElementTree.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _components(element: ElementTree.Element) -> str:
    names = [part.get("Name", "") for part in element.iter() if _local(part) == "Component"]
    return ".".join(name for name in names if name)


def _tia_calls(source: str) -> list[dict[str, Any]]:
    try:
        root = ElementTree.fromstring(source)
    except ElementTree.ParseError:
        return []
    accesses: dict[str, str] = {}
    called: dict[str, dict[str, Any]] = {}
    for element in root.iter():
        uid = element.get("UId")
        if not uid:
            continue
        if _local(element) == "Access" and _components(element):
            accesses[uid] = _components(element)
        elif _local(element) == "Call":
            info = next((child for child in element if _local(child) == "CallInfo"), None)
            if info is None or not info.get("Name"):
                continue
            instance = next(
                (_components(child) for child in info if _local(child) == "Instance"), ""
            )
            called[uid] = {
                "block": info.get("Name"),
                "instance": instance,
                "order": [child.get("Name", "") for child in info if _local(child) == "Parameter"],
                "wired": {},
            }
    for wire in root.iter():
        if _local(wire) != "Wire":
            continue
        tags = [end.get("UId") for end in wire if _local(end) == "IdentCon"]
        pins = [(end.get("UId"), end.get("Name", "")) for end in wire if _local(end) == "NameCon"]
        if len(tags) != 1 or len(pins) != 1:
            continue
        (call, pin), tag = pins[0], tags[0]
        if call in called and tag in accesses and pin.lower() not in _FLOW_PINS:
            called[call]["wired"][pin] = accesses[tag]
    found = []
    for call in called.values():
        wired, order = call["wired"], call["order"]
        pins_in_order = [pin for pin in order if pin in wired]
        pins_in_order += [pin for pin in wired if pin not in pins_in_order]
        if pins_in_order:
            found.append(
                {
                    "block": call["block"],
                    "instance": call["instance"],
                    "arguments": [
                        {"parameter": pin, "operand": wired[pin]} for pin in pins_in_order
                    ],
                }
            )
    return found


def _logix_calls(source: str, interfaces: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    known = {name.lower(): (name, interface) for name, interface in interfaces.items()}
    found = []
    for match in _RUNG_CALL.finditer(source):
        if match.group(1).lower() not in known:
            continue
        name, interface = known[match.group(1).lower()]
        instance, *operands = [operand.strip() for operand in match.group(2).split(",")]
        # Every input and every BOOL output is an operand of the call (measured in mcp-logix).
        parameters = [variable["name"] for variable in interface.get("inputs") or []] + [
            variable["name"]
            for variable in interface.get("outputs") or []
            if variable["type"].upper() == "BOOL"
        ]
        if not instance or len(operands) != len(parameters):
            continue
        found.append(
            {
                "block": name,
                "instance": instance,
                "arguments": [
                    {"parameter": parameter, "operand": operand}
                    for parameter, operand in zip(parameters, operands, strict=True)
                ],
            }
        )
    return found


@dataclass
class CallOutcome:
    """How a request to call a block ended and the calls it added to the project."""

    status: str
    block: str = ""
    # Each call as it was passed to ``add_block_call``: block, instance, target and arguments.
    calls: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _Planned:
    equipment: str
    instance: str
    arguments: list[dict[str, str]]
    unconnected: list[str]


class CallFlow:
    """One run of "use this block of the project in the main block, once per equipment"."""

    def __init__(
        self, tools: Tools, ui: Ui, settings: Settings, compiled: set[str] | None = None
    ) -> None:
        self._tools = tools
        self._ui = ui
        self._settings = settings
        # Copies of existing projects already compiled in this session (shared with reading).
        self._compiled = compiled if compiled is not None else set()

    async def run(
        self,
        text: str,
        target: BlockTarget,
        block_name: str,
        equipment: tuple[str, ...],
        kept: list[dict[str, Any]],
    ) -> CallOutcome:
        """Add the calls that are missing; ``kept`` are the calls the memory holds.

        ``block_name`` is what the model read in the message; an empty one means the block the
        text names or, when the project has a single FB or AOI, that one.
        """
        platform = target.platform
        main = MAIN_TARGET[platform]
        where = {"platform": platform, "project_path": target.project_path}
        if platform == "tia" and target.existing and target.project_path not in self._compiled:
            # TIA Portal only exports blocks that compile (measured in C2).
            self._say_state("compiling", messages.READ_COMPILING_COPY)
            await self._tools.call(
                platform, "compile_project", {"project_path": target.project_path}
            )
            self._compiled.add(target.project_path)

        listed = await self._tools.call(platform, "list_blocks", where)
        if listed.get("errors"):
            self._say_errors(listed["errors"])
            return CallOutcome("not_read")
        blocks = listed.get("blocks", [])
        chosen = self._choose(text, block_name, blocks)
        if chosen is None:
            return CallOutcome("not_found")
        name = chosen["name"]

        exported = await self._tools.call(platform, "export_block", {**where, "block_name": name})
        interface = neutral_interface(exported)
        if exported.get("errors") or not interface:
            self._say_errors(exported.get("errors", []))
            self._ui.say(messages.CALL_NO_INTERFACE.format(name=name))
            return CallOutcome("not_read", name)
        block = {"name": name, "interface": interface}

        wanted = list(equipment) or [""]
        existing = [
            call
            for call in kept
            if call.get("block", "").lower() == name.lower()
            and call.get("target_block", "").lower() == main.lower()
        ]
        if not missing_calls(len(wanted), len(existing)):
            self._ui.say(
                messages.CALLS_ALREADY_THERE.format(block=name, target=main, count=len(existing))
            )
            return CallOutcome("already_called", name)

        planned = self._plan(block, wanted[len(existing) :], text, target, blocks, kept)
        if platform == "logix" and target.existing:
            # Studio 5000 needs a tag for every operand of the call and the agent does not know
            # the tags of the plant: each rung is given as text, never guessed.
            for call in planned:
                self._ui.say(messages.MANUAL_CALL.format(rung=self._rung(block, call.instance)))
            return CallOutcome("manual", name)
        for call in planned:
            missing = [
                variable["name"]
                for variable in interface["outputs"]
                if variable["type"] == "BOOL" and variable["name"] in call.unconnected
            ]
            if platform == "logix" and missing:
                # In Studio 5000 every BOOL output is an operand of the call and needs a tag.
                self._ui.say(messages.NEEDS_ENGINEER)
                self._say_errors(
                    [_error(platform, name, messages.NO_FREE_OUTPUT.format(name=missing[0]))]
                )
                return CallOutcome("needs_engineer", name)

        self._ui.show(self._plan_table(block, main, wanted, existing, planned, target))
        if not self._ui.confirm(messages.CONFIRM_CALLS):
            self._ui.say(messages.CALLS_CANCELLED)
            return CallOutcome("cancelled", name)

        outcome = CallOutcome("compiled", name)
        for call in planned:
            added = await self._tools.call(
                platform,
                "add_block_call",
                {
                    **where,
                    "target_block": main,
                    "block_name": name,
                    "instance_name": call.instance,
                    "arguments": call.arguments,
                },
            )
            if not added.get("added"):
                outcome.status = "needs_engineer"
                self._ui.say(messages.NEEDS_ENGINEER)
                self._say_errors(added.get("errors", []))
                break
            outcome.calls.append(
                {
                    "block": name,
                    "instance": call.instance,
                    "target_block": main,
                    "arguments": call.arguments,
                }
            )
            self._ui.show(wiring_view(interface, call.arguments, call.unconnected, main))
            if call.unconnected:
                self._ui.say(messages.CALL_UNCONNECTED.format(names=", ".join(call.unconnected)))
        if not outcome.calls:
            return outcome

        self._say_state("compiling", messages.COMPILING)
        compiled = await self._tools.call(
            platform, "compile_project", {"project_path": target.project_path}
        )
        if not compiled.get("success"):
            outcome.status = "not_compiled"
            self._ui.say(messages.CALLS_NOT_COMPILED.format(target=main))
            self._say_errors(compiled.get("errors", []))
        elif outcome.status == "compiled":
            self._ui.say(
                messages.CALLS_COMPILED.format(
                    block=name, target=main, count=len(outcome.calls), path=target.project_path
                )
            )
        return outcome

    def _choose(
        self, text: str, block_name: str, blocks: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """The FB or AOI to call: code only takes one the project really has."""
        callable_blocks = [block for block in blocks if block["kind"] in CALLABLE_KINDS]
        chosen: dict[str, Any] | None
        if block_name:
            chosen = next(
                (block for block in callable_blocks if block["name"].lower() == block_name.lower()),
                None,
            )
        else:
            chosen = named_block(text, callable_blocks)
            if chosen is None and len(callable_blocks) == 1:
                chosen = callable_blocks[0]
            elif chosen is None and callable_blocks:
                answer = self._ui.choose(
                    Choice(
                        title=messages.CALL_CHOOSE_BLOCK.format(count=len(callable_blocks)),
                        options=tuple(
                            enumerate((block["name"] for block in callable_blocks), start=1)
                        ),
                        question=messages.ASK_CALL_BLOCK,
                    )
                )
                if isinstance(answer, int):
                    chosen = callable_blocks[answer - 1]
        if chosen is None:
            names = ", ".join(block["name"] for block in callable_blocks) or messages.NOTHING
            self._ui.say(messages.CALL_BLOCK_NOT_FOUND.format(names=names))
        return chosen

    @staticmethod
    def _plan(
        block: dict[str, Any],
        equipment: list[str],
        text: str,
        target: BlockTarget,
        blocks: list[dict[str, Any]],
        kept: list[dict[str, Any]],
    ) -> list[_Planned]:
        """The calls to add: an instance and a wiring each, no signal twice."""
        taken = {item["name"].lower() for item in blocks}
        taken |= {call.get("instance", "").lower() for call in kept}
        free = target.free()
        planned = []
        for label in equipment:
            instance = instance_name(block["name"], label, text, taken)
            taken.add(instance.lower())
            if target.existing:
                # The tags of a project of the engineer are not known: nothing is wired.
                arguments: list[dict[str, str]] = []
                unconnected = [
                    variable["name"]
                    for section in ("inputs", "outputs")
                    for variable in block["interface"][section]
                ]
            else:
                arguments, unconnected = call_arguments(block, free)
                used = [argument["operand"] for argument in arguments]
                free = replace(free, used_tags=used).free()
            planned.append(_Planned(label, instance, arguments, unconnected))
        return planned

    @staticmethod
    def _rung(block: dict[str, Any], instance: str) -> str:
        interface = block["interface"]
        operands = [variable["name"] for variable in interface["inputs"]] + [
            variable["name"] for variable in interface["outputs"] if variable["type"] == "BOOL"
        ]
        return "{name}({instance}{operands})".format(
            name=block["name"],
            instance=instance,
            operands="".join(f",<{operand}>" for operand in operands),
        )

    @staticmethod
    def _plan_table(
        block: dict[str, Any],
        main: str,
        wanted: list[str],
        existing: list[dict[str, Any]],
        planned: list[_Planned],
        target: BlockTarget,
    ) -> Table:
        """What the project will have: the calls that exist and the new ones, by equipment."""
        interface = block["interface"]
        inputs = [variable["name"] for variable in interface["inputs"]]
        outputs = [variable["name"] for variable in interface["outputs"]]
        literals = set(FALSE_LITERAL.values())
        known_inputs = {tag.lower() for tag in target.input_tags}
        known_outputs = {tag.lower() for tag in target.output_tags}
        rows: list[tuple[str, ...]] = []
        for label, call in zip(wanted, existing, strict=False):
            operands = [argument["operand"] for argument in call.get("arguments", [])]
            rows.append(
                (
                    label,
                    call.get("instance", ""),
                    messages.CALL_STATE_EXISTING,
                    ", ".join(tag for tag in operands if tag.lower() in known_inputs),
                    ", ".join(tag for tag in operands if tag.lower() in known_outputs),
                )
            )
        for call in planned:
            wired = {argument["parameter"]: argument["operand"] for argument in call.arguments}

            def cell(names: list[str], call: _Planned = call, wired: dict = wired) -> str:
                connected = [
                    wired[name]
                    for name in names
                    if name in wired
                    and name not in call.unconnected
                    and wired[name] not in literals
                ]
                left = [name for name in names if name in call.unconnected]
                lines = [", ".join(connected)] if connected else []
                if left:
                    lines.append(messages.CALL_CELL_UNCONNECTED.format(names=", ".join(left)))
                return "\n".join(lines)

            rows.append(
                (
                    call.equipment,
                    call.instance,
                    messages.CALL_STATE_NEW,
                    cell(inputs),
                    cell(outputs),
                )
            )
        return Table(
            title=messages.CALL_PLAN_TITLE.format(block=block["name"], target=main),
            columns=messages.CALL_PLAN_COLUMNS,
            rows=tuple(rows),
        )

    def _say_state(self, state: str, text: str) -> None:
        self._ui.say(theme.status_line(state, text, color=self._settings.color))

    def _say_errors(self, errors: list[dict[str, Any]]) -> None:
        if errors:
            self._ui.show(tables.error_table(errors, self._settings.color))
