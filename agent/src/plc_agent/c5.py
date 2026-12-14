"""Core of the agent for C5: create a function block (FB) or AOI and include it in a program.

This is the correction loop of the thesis with logic the model generates:

    generate -> contract -> verifier -> import -> compile -> call -> compile -> simulation

One iteration is one proposal of the model. The first stage that finds an error rejects the
proposal and its structured errors go back to the model with the block it wrote, never XML.
Every rejection is recorded with its source, so that the evaluation can tell who caught what.

The model only writes the neutral Ladder block. Everything with a single right answer is code:
the translation to SimaticML or L5X (in the servers), the wiring of the call to the tags of the
project, and the decision of whether an error is the model's to fix or the engineer's.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any

import plc_contract
from plc_agent import messages
from plc_agent.console import tables, theme
from plc_agent.console.views import Table
from plc_agent.core import (
    DOMAIN,
    ENGINEER_ONLY_KINDS,
    Model,
    ModelError,
    ModelUnreachable,
    Outcome,
    Settings,
    Tools,
    Ui,
    _plural,
)

CONTRACT = "contract"
VERIFIER = "verifier"
IMPORT = "import"
COMPILER = "compiler"
SIMULATION = "simulation"
# Not a source of rejection: the error is not the model's to fix.
ENGINEER = "engineer"
# How far a candidate gets in the stages that do not touch the engineering software.
SCREEN_RANKS = {CONTRACT: 0, VERIFIER: 1, SIMULATION: 2}
SCREEN_CLEAN = 3

MAIN_TARGET = {"tia": "Main", "logix": "MainRoutine"}
FALSE_LITERAL = {"tia": "false", "logix": "0"}
COMPARE_SIGNS = {"EQ": "=", "NE": "<>", "GT": ">", "GE": ">=", "LT": "<", "LE": "<="}
MATH_SIGNS = {"ADD": "+", "SUB": "-", "MUL": "*", "DIV": "/"}


def free_tags(tags: Iterable[str], used: Iterable[str]) -> list[str]:
    """The tags no call uses yet, in the order of the project."""
    taken = {tag.lower() for tag in used}
    return [tag for tag in tags if tag.lower() not in taken]


@dataclass
class BlockTarget:
    """The project that receives the block and the digital tags a call can be wired to."""

    platform: str
    project_path: str
    input_tags: list[str] = field(default_factory=list)
    output_tags: list[str] = field(default_factory=list)
    # An existing project of the engineer (a copy of it): the agent does not know its tags,
    # so it never guesses which signal goes to which parameter.
    existing: bool = False
    # Operands the calls of the project already use: a new call is never wired to them.
    used_tags: list[str] = field(default_factory=list)

    def free(self) -> BlockTarget:
        """The same project with only the tags no call uses."""
        return replace(
            self,
            input_tags=free_tags(self.input_tags, self.used_tags),
            output_tags=free_tags(self.output_tags, self.used_tags),
            used_tags=[],
        )

    @classmethod
    def from_outcome(cls, outcome: Outcome) -> BlockTarget:
        """The project a C1 run created; tags in use first, spare ones last."""
        model = outcome.project_model or {}
        tags = sorted(model.get("tags", []), key=lambda tag: bool(tag.get("reserve")))
        return cls(
            platform=model.get("platform", ""),
            project_path=outcome.project_path or "",
            input_tags=[tag["name"] for tag in tags if tag["kind"] == "DI"],
            output_tags=[tag["name"] for tag in tags if tag["kind"] == "DO"],
        )


def call_arguments(
    block: dict[str, Any], target: BlockTarget
) -> tuple[list[dict[str, str]], list[str]]:
    """Wire the parameters of a block to the project by code, in interface order.

    BOOL inputs take the next digital input tag and BOOL outputs the next digital output tag.
    What has no tag is left for the engineer: an input gets a neutral literal (false or 0) and
    an output is not connected. Returns the arguments and the names left for the engineer.
    """
    arguments: list[dict[str, str]] = []
    unconnected: list[str] = []
    free_inputs = list(target.input_tags)
    free_outputs = list(target.output_tags)
    for variable in block["interface"]["inputs"]:
        if variable["type"] == "BOOL" and free_inputs:
            operand = free_inputs.pop(0)
        else:
            operand = FALSE_LITERAL[target.platform] if variable["type"] == "BOOL" else "0"
            unconnected.append(variable["name"])
        arguments.append({"parameter": variable["name"], "operand": operand})
    for variable in block["interface"]["outputs"]:
        if variable["type"] == "BOOL" and free_outputs:
            arguments.append({"parameter": variable["name"], "operand": free_outputs.pop(0)})
        else:
            unconnected.append(variable["name"])
    return arguments, unconnected


# ---------------------------------------------------------------------- readable block


def _condition_text(condition: dict[str, Any]) -> str:
    instruction = condition["instruction"]
    if instruction == "OR":
        branches = []
        for branch in condition["branches"]:
            text = _series_text(branch)
            branches.append(f"({text})" if len(branch) > 1 else text)
        return "(" + messages.LADDER_OR.join(branches) + ")"
    if instruction in COMPARE_SIGNS:
        return f"{condition['left']} {COMPARE_SIGNS[instruction]} {condition['right']}"
    prefix = {
        "NO": "",
        "NC": messages.LADDER_NOT,
        "P": messages.LADDER_RISING,
        "N": messages.LADDER_FALLING,
    }[instruction]
    return prefix + condition["operand"]


def _series_text(conditions: list[dict[str, Any]]) -> str:
    return messages.LADDER_AND.join(_condition_text(condition) for condition in conditions)


def _output_text(output: dict[str, Any]) -> str:
    instruction = output["instruction"]
    if instruction in ("COIL", "SET", "RESET"):
        return f"{instruction} {output['operand']}"
    if instruction in ("TON", "TOF"):
        return messages.LADDER_TIMER.format(
            instruction=instruction, instance=output["instance"], preset=output["preset_ms"]
        )
    if instruction in ("CTU", "CTD"):
        text = messages.LADDER_CTU if instruction == "CTU" else messages.LADDER_CTD
        return text.format(
            instance=output["instance"], preset=output["preset"], reset=output["reset"]
        )
    if instruction == "MOVE":
        return messages.LADDER_MOVE.format(source=output["in"], target=output["out"])
    return f"{output['out']} = {output['in1']} {MATH_SIGNS[instruction]} {output['in2']}"


def interface_rows(interface: dict[str, Any]) -> list[tuple[str, str, str]]:
    """The variables of an interface as rows: section, name and type."""
    return [
        (label, variable["name"], variable["type"])
        for section, label in (
            ("inputs", messages.BLOCK_INPUTS),
            ("outputs", messages.BLOCK_OUTPUTS),
            ("statics", messages.BLOCK_STATICS),
        )
        for variable in interface.get(section) or []
    ]


def interface_lines(interface: dict[str, Any], indent: str) -> list[str]:
    """The variables of an interface, one line per section (the plain text of its table)."""
    lines = []
    for section, label in (
        ("inputs", messages.BLOCK_INPUTS),
        ("outputs", messages.BLOCK_OUTPUTS),
        ("statics", messages.BLOCK_STATICS),
    ):
        variables = interface.get(section) or []
        if variables:
            listed = ", ".join(f"{variable['name']} {variable['type']}" for variable in variables)
            lines.append(f"{indent}{label}: {listed}")
    return lines


def outputs_cell(outputs: list[dict[str, Any]]) -> str:
    """The outputs of a network, one per line of the cell."""
    return "\n".join(_output_text(output) for output in outputs)


def block_views(block: dict[str, Any]) -> list[Table]:
    """The block the engineer confirms: its interface and its networks, as tables."""
    header = messages.BLOCK_HEADER.format(name=block["name"], description=block["description"])
    interface = Table(
        title=header,
        columns=messages.INTERFACE_COLUMNS,
        rows=tuple(interface_rows(block["interface"])),
        plain=(header, *interface_lines(block["interface"], "  ")),
    )
    rows = []
    plain = []
    for number, network in enumerate(block["networks"], start=1):
        conditions = _series_text(network["conditions"]) or messages.LADDER_ALWAYS
        rows.append((str(number), network["title"], conditions, outputs_cell(network["outputs"])))
        plain.append(
            messages.BLOCK_NETWORK.format(
                number=number,
                title=network["title"],
                conditions=conditions,
                outputs="; ".join(_output_text(output) for output in network["outputs"]),
            )
        )
    networks = Table(
        title="",
        columns=(theme.NETWORK_TERMS["tia"], *messages.NETWORK_COLUMNS),
        rows=tuple(rows),
        plain=tuple(plain),
    )
    return [interface, networks]


def render_block(block: dict[str, Any]) -> list[str]:
    """The block as lines the engineer can read: interface and one line per network."""
    return [line for view in block_views(block) for line in view.as_lines()]


# ---------------------------------------------------------------------- flow


class _Cancelled(Exception):
    """The engineer said no to an import."""


def _error(platform: str, block: str, message: str) -> dict[str, Any]:
    """An error of the agent's own checks, in the common format."""
    return {
        "platform": platform,
        "location": {"block": block} if block else {},
        "kind": "other",
        "message": message,
        "original_message": "",
    }


def _last_source(outcome: Outcome) -> str | None:
    """Who rejected the last proposal of a run, when one was rejected."""
    return outcome.rejections[-1]["source"] if outcome.rejections else None


def wiring_view(
    interface: dict[str, Any],
    arguments: list[dict[str, str]],
    unconnected: list[str],
    target: str,
) -> Table:
    """The call that was added: which operand goes to each parameter."""
    inputs = {variable["name"] for variable in interface["inputs"]}
    connected = [argument for argument in arguments if argument["parameter"] not in unconnected]
    wired = [
        (messages.WIRED_INPUT if argument["parameter"] in inputs else messages.WIRED_OUTPUT).format(
            parameter=argument["parameter"], operand=argument["operand"]
        )
        for argument in connected
    ]
    line = messages.CALL_ADDED.format(target=target, wiring=", ".join(wired) or messages.NOTHING)
    return Table(
        title=line,
        columns=messages.CALL_COLUMNS,
        rows=tuple((argument["parameter"], argument["operand"]) for argument in connected),
        plain=(line,),
    )


def _signature(interface: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Inputs and outputs of an interface: what a call depends on."""
    return [
        (section, variable["name"], variable["type"])
        for section in ("inputs", "outputs")
        for variable in interface.get(section, [])
    ]


def _signature_text(signature: list[tuple[str, str, str]]) -> str:
    return ", ".join(f"{name} {kind}" for _, name, kind in signature) or messages.NOTHING


class C5Flow:
    """One run of "create a block and include it in the program of a project"."""

    def __init__(self, model: Model, tools: Tools, ui: Ui, settings: Settings) -> None:
        self._model = model
        self._tools = tools
        self._ui = ui
        self._settings = settings
        self._confirmed = False
        self._imported = False
        self._call_added = False
        self._manual_call = False
        self._frozen: list[tuple[str, str, str]] | None = None
        # The last simulation that found differences: they are shown as a table.
        self._simulated: dict[str, Any] | None = None
        # The call this run added to the main block, as it was passed to ``add_block_call``.
        self.call: dict[str, Any] | None = None
        # What the last run had done so far; it survives a failure of the model or of a tool.
        self.progress: Outcome | None = None

    async def run(
        self,
        text: str,
        target: BlockTarget,
        interface: dict[str, Any] | None = None,
        test: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
    ) -> Outcome:
        """Generate, check and correct up to the limit.

        ``interface`` fixes the inputs and outputs the block must have (the benchmark needs it to
        apply its test); ``test`` adds the simulation as the last stage. ``context`` is what the
        console knows about the project from its memory; without it the model is asked exactly
        as before (the evaluation harness never gives it).
        """
        limit = self._settings.max_iterations
        outcome = Outcome(status="not_compiled", project_path=target.project_path)
        self.progress = outcome
        if interface is not None:
            self._frozen = _signature(interface)
        previous: dict[str, Any] | None = None
        errors: list[dict[str, Any]] = []
        for iteration in range(1, limit + 1):
            outcome.iterations = iteration
            request = {
                "platform": target.platform,
                "description": text,
                "interface": interface,
                "previous_block": previous,
                "errors": errors,
            }
            if context is not None:
                request["project_context"] = context
            block, explanation, repeated = await self._propose(
                request, previous, target, test, outcome
            )
            if not block and not repeated:
                if outcome.block_compiled:
                    # Giving up does not hide that the block compiled and failed its test.
                    outcome.status = "not_correct"
                self._ui.say(messages.MODEL_NO_BLOCK.format(explanation=explanation))
                return outcome
            if not block:
                if outcome.block_compiled:
                    # Stopping early does not hide that the block compiled and failed its test.
                    outcome.status = "not_correct"
                self._ui.say(messages.SAME_PROPOSAL)
                self._say_errors(outcome.errors, _last_source(outcome))
                return outcome
            previous = block
            outcome.block = block

            try:
                source, found = await self._check(block, target, test, outcome)
            except _Cancelled:
                self._ui.say(messages.BLOCK_CANCELLED)
                outcome.status = "cancelled"
                return outcome

            if source is None:
                outcome.status = "compiled"
                outcome.errors = []
                self._say_cycle(outcome, passed=iteration)
                self._ui.say(
                    (
                        messages.BLOCK_IMPORTED_ONLY
                        if self._manual_call
                        else messages.BLOCK_COMPILED
                    ).format(
                        iterations=iteration,
                        noun=_plural(
                            iteration, messages.ITERATION_NOUN_ONE, messages.ITERATION_NOUN_MANY
                        ),
                        name=block["name"],
                        target=MAIN_TARGET[target.platform],
                        path=target.project_path,
                    )
                )
                return outcome

            outcome.errors = found
            if source == ENGINEER:
                outcome.status = "needs_engineer"
                self._ui.say(messages.NEEDS_ENGINEER)
                self._say_errors(found)
                return outcome
            outcome.rejections.append({"iteration": iteration, "source": source, "errors": found})
            self._ui.say(
                messages.BLOCK_ITERATION.format(
                    iteration=iteration,
                    limit=limit,
                    count=len(found),
                    noun=_plural(len(found), messages.ERROR_NOUN_ONE, messages.ERROR_NOUN_MANY),
                    source=messages.SOURCE_NAMES[source],
                )
            )
            if iteration < limit:
                self._say_errors(found, source)
            errors = [{**error, "source": source} for error in found]

        # The limit is never hidden: say it ran out and show the last errors.
        self._say_cycle(outcome)
        noun = _plural(limit, messages.ITERATION_NOUN_ONE, messages.ITERATION_NOUN_MANY)
        if outcome.block_compiled:
            outcome.status = "not_correct"
            self._ui.say(messages.NOT_CORRECT.format(limit=limit, noun=noun))
        else:
            self._ui.say(messages.NOT_COMPILED.format(limit=limit, noun=noun))
        self._say_errors(outcome.errors, _last_source(outcome))
        return outcome

    async def _propose(
        self,
        request: dict[str, Any],
        previous: dict[str, Any] | None,
        target: BlockTarget,
        test: dict[str, Any] | None,
        outcome: Outcome,
    ) -> tuple[dict[str, Any] | None, str, bool]:
        """Ask the model for the proposals of one iteration and keep one.

        Returns the block that goes on (None when there is none), the last explanation of the
        model and whether it only repeated the previous block. With one candidate this is one
        call. With more, code ranks every new block by the stages that do not touch the
        engineering software and keeps the first one that gets furthest; a block that passes
        all of them ends the sampling.
        """
        count = max(1, self._settings.candidates)
        explanation = ""
        repeated = False
        failure: ModelError | None = None
        failures = 0
        seen: list[dict[str, Any]] = []
        best: tuple[int, str, dict[str, Any]] | None = None
        for _ in range(count):
            try:
                proposal = self._model.generate_block(request)
            except ModelError as error:
                # Without its server no other candidate can answer either.
                if count == 1 or isinstance(error, ModelUnreachable):
                    raise
                failure, failures = error, failures + 1
                continue
            explanation = proposal.get("explanation", "")
            block = proposal.get("block")
            if not block:
                continue
            if previous is not None and block == previous:
                repeated = True
                continue
            if block in seen:
                continue
            seen.append(block)
            outcome.proposals += 1
            if count == 1:
                return block, explanation, False
            rank, stage = await self._screen(block, target, test)
            if best is None or rank > best[0]:
                best = (rank, stage, block)
            if rank == SCREEN_CLEAN:
                break
        if best is not None:
            reached = (
                messages.CANDIDATE_CLEAN
                if best[0] == SCREEN_CLEAN
                else messages.SOURCE_NAMES[best[1]]
            )
            self._ui.say(
                messages.CANDIDATES_CHOSEN.format(
                    iteration=outcome.iterations, count=len(seen), stage=reached
                )
            )
            return best[2], explanation, False
        if failure is not None and failures == count:
            raise failure
        return None, explanation, repeated

    async def _screen(
        self, block: dict[str, Any], target: BlockTarget, test: dict[str, Any] | None
    ) -> tuple[int, str]:
        """How far a candidate gets without the engineering software, and where it stops."""
        name = block.get("name", "") if isinstance(block, dict) else ""
        if self._contract_errors(block, target.platform, name):
            return SCREEN_RANKS[CONTRACT], CONTRACT
        verified = await self._tools.call(
            DOMAIN, "verify_ladder_block", {"platform": target.platform, "block": block}
        )
        if not verified.get("valid"):
            return SCREEN_RANKS[VERIFIER], VERIFIER
        if test is not None:
            simulated = await self._tools.call(
                DOMAIN, "simulate_ladder_block", {"block": block, "test": test}
            )
            if not simulated.get("passed"):
                return SCREEN_RANKS[SIMULATION], SIMULATION
        return SCREEN_CLEAN, ""

    def _contract_errors(
        self, block: dict[str, Any], platform: str, name: str
    ) -> list[dict[str, Any]]:
        """The errors of the contract and of the required interface; empty when it passes."""
        problems = plc_contract.validate("ladder_block", block)
        if problems:
            first = problems[0]
            detail = messages.BLOCK_CONTRACT.format(path=first.path, detail=first.message)
            return [_error(platform, name, detail)]
        signature = _signature(block["interface"])
        if self._frozen is not None and signature != self._frozen:
            text = messages.INTERFACE_CHANGED if self._call_added else messages.INTERFACE_REQUIRED
            detail = text.format(
                expected=_signature_text(self._frozen), found=_signature_text(signature)
            )
            return [_error(platform, name, detail)]
        return []

    async def _check(
        self,
        block: dict[str, Any],
        target: BlockTarget,
        test: dict[str, Any] | None,
        outcome: Outcome,
    ) -> tuple[str | None, list[dict[str, Any]]]:
        """Run the stages in order; the first one with errors rejects the proposal."""
        platform = target.platform
        name = block.get("name", "") if isinstance(block, dict) else ""
        outcome.block_compiled = False

        contract = self._contract_errors(block, platform, name)
        if contract:
            return CONTRACT, contract
        signature = _signature(block["interface"])

        verified = await self._tools.call(
            DOMAIN, "verify_ladder_block", {"platform": platform, "block": block}
        )
        if not verified.get("valid"):
            return VERIFIER, verified.get("errors", [])

        overwrite = await self._agree_to_import(block, target)
        self._ui.say(
            theme.status_line(
                "connecting",
                messages.IMPORTING.format(platform=theme.PLATFORM_NAMES[platform]),
                color=self._settings.color,
            )
        )
        imported = await self._tools.call(
            platform,
            "import_block",
            {
                "platform": platform,
                "project_path": target.project_path,
                "block": block,
                "overwrite": overwrite,
            },
        )
        if not imported.get("imported"):
            return self._blame(IMPORT, imported.get("errors", []))
        self._imported = True

        errors = await self._compile(target)
        if errors:
            return self._blame(COMPILER, errors)

        if not self._call_added and target.existing and platform == "logix":
            # Studio 5000 needs a tag for every operand of the call and the agent does not know
            # the tags of the plant: the call is given to the engineer as text, never guessed.
            interface = block["interface"]
            operands = [variable["name"] for variable in interface["inputs"]] + [
                variable["name"] for variable in interface["outputs"] if variable["type"] == "BOOL"
            ]
            rung = "{name}({instance}{operands})".format(
                name=name,
                instance=name + messages.INSTANCE_SUFFIX,
                operands="".join(f",<{operand}>" for operand in operands),
            )
            self._ui.say(messages.MANUAL_CALL.format(rung=rung))
            self._call_added = self._manual_call = True
            self._frozen = signature
        if not self._call_added:
            arguments, unconnected = call_arguments(block, target.free())
            if target.existing:
                arguments = []
                unconnected = [
                    variable["name"]
                    for section in ("inputs", "outputs")
                    for variable in block["interface"][section]
                ]
            missing = [
                variable["name"]
                for variable in block["interface"]["outputs"]
                if variable["type"] == "BOOL" and variable["name"] in unconnected
            ]
            if platform == "logix" and missing:
                # In Studio 5000 every BOOL output is an operand of the call and needs a tag.
                return ENGINEER, [
                    _error(platform, name, messages.NO_FREE_OUTPUT.format(name=missing[0]))
                ]
            called = await self._tools.call(
                platform,
                "add_block_call",
                {
                    "platform": platform,
                    "project_path": target.project_path,
                    "target_block": MAIN_TARGET[platform],
                    "block_name": name,
                    "instance_name": name + messages.INSTANCE_SUFFIX,
                    "arguments": arguments,
                },
            )
            if not called.get("added"):
                return ENGINEER, called.get("errors", [])
            self._call_added = True
            self.call = {
                "block": name,
                "instance": name + messages.INSTANCE_SUFFIX,
                "target_block": MAIN_TARGET[platform],
                "arguments": arguments,
            }
            self._frozen = signature  # the call depends on it from now on
            self._say_wiring(block, arguments, unconnected, MAIN_TARGET[platform])
            errors = await self._compile(target)
            if errors:
                return self._blame(COMPILER, errors)
        outcome.block_compiled = True

        if test is None:
            return None, []
        self._ui.say(
            theme.status_line("simulating", messages.SIMULATING, color=self._settings.color)
        )
        simulated = await self._tools.call(
            DOMAIN, "simulate_ladder_block", {"block": block, "test": test}
        )
        outcome.functional_passed = bool(simulated.get("passed"))
        if outcome.functional_passed:
            return None, []
        self._simulated = simulated
        return SIMULATION, self._differences(platform, name, simulated)

    async def _agree_to_import(self, block: dict[str, Any], target: BlockTarget) -> bool:
        """Show the block and ask before the first import; returns whether to overwrite."""
        if self._imported:
            return True  # a correction replaces the agent's own block
        if not self._confirmed:
            for view in block_views(block):
                self._ui.show(view)
            if not self._ui.confirm(messages.CONFIRM_IMPORT):
                raise _Cancelled
            self._confirmed = True
        listed = await self._tools.call(
            target.platform,
            "list_blocks",
            {"platform": target.platform, "project_path": target.project_path},
        )
        existing = {item["name"].lower() for item in listed.get("blocks", [])}
        if block["name"].lower() not in existing:
            return False
        if not self._ui.confirm(messages.CONFIRM_REPLACE.format(name=block["name"])):
            raise _Cancelled
        return True

    async def _compile(self, target: BlockTarget) -> list[dict[str, Any]]:
        self._ui.say(theme.status_line("compiling", messages.COMPILING, color=self._settings.color))
        compiled = await self._tools.call(
            target.platform, "compile_project", {"project_path": target.project_path}
        )
        return [] if compiled.get("success") else compiled.get("errors", [])

    @staticmethod
    def _blame(source: str, errors: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
        """An error only the engineer can act on does not spend iterations of the model."""
        engineer = bool(errors) and all(
            error.get("kind") in ENGINEER_ONLY_KINDS
            or (error.get("kind") == "other" and not error.get("location", {}).get("block"))
            for error in errors
        )
        return (ENGINEER if engineer else source), errors

    @staticmethod
    def _differences(platform: str, name: str, simulated: dict[str, Any]) -> list[dict[str, Any]]:
        """What the simulation found, as errors the model can read."""
        failure = simulated.get("error")
        if failure:
            return [_error(platform, name, failure.get("message", ""))]
        return [
            _error(
                platform,
                name,
                messages.SIM_DIFFERENCE.format(
                    step=step["index"] + 1,
                    variable=difference["variable"],
                    expected=messages.value_text(difference["expected"]),
                    actual=messages.value_text(difference["actual"]),
                ),
            )
            for step in simulated.get("steps", [])
            for difference in step["differences"]
        ]

    def _say_wiring(
        self,
        block: dict[str, Any],
        arguments: list[dict[str, str]],
        unconnected: list[str],
        target: str,
    ) -> None:
        self._ui.show(wiring_view(block["interface"], arguments, unconnected, target))
        if unconnected:
            self._ui.say(messages.CALL_UNCONNECTED.format(names=", ".join(unconnected)))

    def _say_errors(self, errors: list[dict[str, Any]], source: str | None = None) -> None:
        """The errors as a table; the differences of a simulation as their own table."""
        if not errors:
            return
        shown = tables.error_table(errors, self._settings.color)
        if source == SIMULATION and self._simulated is not None:
            shown = tables.simulation_table(self._simulated, list(shown.as_lines())) or shown
        self._ui.show(shown)

    def _say_cycle(self, outcome: Outcome, passed: int | None = None) -> None:
        """What each iteration of the loop ended with, when there was more than one."""
        entries = tables.cycle_entries(outcome.rejections, passed)
        if tables.needs_summary(entries):
            self._ui.show(tables.cycle_table(entries))
