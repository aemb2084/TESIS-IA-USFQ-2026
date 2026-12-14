"""Core of the agent for C1: create a project from scratch.

The same code runs behind the console and behind the evaluation harness, so what is used and
what is measured is the same agent. The model proposes (the request, a correction); code decides
everything with a single right answer and verifies every proposal before acting on it. The agent
never touches the engineering software except through MCP tools.

Flow: text -> io_request (model) -> confirmation -> recommend_hardware -> acceptance ->
build_project_model -> create_project -> compile_project -> correction up to the limit.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import plc_contract
from plc_agent import messages
from plc_agent.console import tables, theme
from plc_agent.console.views import BulletList, Choice, Panel, Table, View

DOMAIN = "dominio"
SIGNAL_KINDS = ("DI", "DO", "AI", "AO")
# Errors the model cannot correct by changing the request or the model: the engineer has to act.
ENGINEER_ONLY_KINDS = frozenset({"protection"})
# Who rejected an attempt of C1, for the summary of the loop.
CREATION = "creation"
COMPILER = "compiler"


class ToolError(RuntimeError):
    """A tool call failed at the protocol level (server down, unknown tool, exception)."""


class ModelError(RuntimeError):
    """The language model did not give a usable answer (refusal, cut-off, API failure)."""


class ModelUnreachable(ModelError):
    """The server of the model did not take the connection, even after its retries.

    A failure of the infrastructure, not an answer of the model: the evaluation counts it apart.
    """


class Model(Protocol):
    """What the core needs from the language model."""

    def interpret(self, text: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        """Turn the engineer's text into ``{"io_request": {...}, "missing": [...]}``."""
        ...

    def propose_fix(
        self,
        io_request: dict[str, Any],
        project_model: dict[str, Any],
        errors: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Propose ``{"action", "explanation", "io_request" | "project_model"}``."""
        ...

    def generate_block(self, request: dict[str, Any]) -> dict[str, Any]:
        """Write a neutral Ladder block: ``{"block": ladder_block | None, "explanation"}``.

        ``request`` carries ``platform``, ``description``, the required ``interface`` (or None),
        and, for a correction, ``previous_block`` and the structured ``errors`` with their source.
        """
        ...

    def edit_block(self, request: dict[str, Any]) -> dict[str, Any]:
        """Propose the edit of an existing block: a ``ladder_edit`` of the contract.

        ``request`` carries ``platform``, ``request`` (the engineer's text), ``block`` (the
        block that was read), ``first_network_number`` and, for a correction, ``previous_edit``
        and the structured ``errors`` with their source.
        """
        ...

    def edit_network(self, request: dict[str, Any]) -> dict[str, Any]:
        """Propose the edit of one network: ``{"possible", "explanation", "network"}``.

        ``request`` carries ``platform``, ``request``, ``block_name``, ``network`` (the network
        as it is), ``network_number``, ``operands`` (the names the network may use) and, for a
        correction, ``previous_network`` and the structured ``errors`` with their source.
        """
        ...


class Tools(Protocol):
    """MCP tool calls by server name: ``dominio``, ``tia`` or ``logix``."""

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class Ui(Protocol):
    """How the core talks to the engineer; the harness answers in the engineer's place.

    ``show`` draws a structured view (a table, a list, a panel); ``choose`` asks for one of
    numbered options and returns its number, the free text when the choice allows it, or None.
    """

    def say(self, text: str) -> None: ...

    def confirm(self, question: str) -> bool: ...

    def ask(self, prompt: str) -> str: ...

    def show(self, view: View) -> None: ...

    def choose(self, choice: Choice) -> int | str | None: ...


def show_all(ui: Ui, items: list[View | str]) -> None:
    """Say the lines and show the views, in order."""
    for item in items:
        if isinstance(item, str):
            ui.say(item)
        else:
            ui.show(item)


@dataclass
class Settings:
    """Run settings, from ``plc-agent.toml``."""

    work_dir: Path
    max_iterations: int = 5
    color: bool | None = None
    # C5: proposals of the model per iteration; code keeps the one that gets furthest.
    candidates: int = 1


@dataclass
class Outcome:
    """Result of one run of C1, C4 or C5; the harness evaluates it."""

    # compiled | not_compiled | not_correct | needs_engineer | does_not_fit | unsupported |
    # cancelled | not_editable | not_verified (C4)
    status: str
    iterations: int = 0
    io_request: dict[str, Any] | None = None
    project_model: dict[str, Any] | None = None
    project_path: str | None = None
    errors: list[dict[str, Any]] = field(default_factory=list)
    not_created: list[dict[str, Any]] = field(default_factory=list)
    slots_required: int | None = None
    slots_available: int | None = None
    # C5: the last block the model proposed, who rejected each proposal (iteration, source and
    # errors), whether the last block compiled, and whether it passed the simulation (None when
    # the run had no test).
    block: dict[str, Any] | None = None
    rejections: list[dict[str, Any]] = field(default_factory=list)
    block_compiled: bool = False
    functional_passed: bool | None = None
    # C5: blocks the model proposed, counting every candidate of every iteration (copies of a
    # block it had already proposed are not counted).
    proposals: int = 0
    # C4: what code found the last checked proposal changes (network numbers from 1 and the
    # names of the internal variables), and whether the block that was read was put back.
    edit: dict[str, Any] | None = None
    restored: bool = False


def _plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


# How the flow asks for the interpretation of a request: ``Model.interpret`` or a detailed one.
Interpreter = Callable[[str, dict[str, Any] | None], dict[str, Any]]


def _names(items: Any) -> list[str]:
    """The texts of a list the model wrote: stripped, without empty ones or repetitions."""
    names: list[str] = []
    for item in items if isinstance(items, list) else []:
        name = item.strip() if isinstance(item, str) else ""
        if name and name not in names:
            names.append(name)
    return names


def _detail_views(io_request: dict[str, Any], answer: dict[str, Any]) -> list[View | str]:
    """What a detailed interpretation adds to the summary; nothing for a plain one.

    The model names the signals; code counts them against the totals of the request, shows one
    row per signal (those given only as a number say so) and says when the detail and the total
    disagree, so that the engineer can correct a signal before accepting.
    """
    shown: list[View | str] = []
    rows: list[tuple[str, str, str]] = []
    plain = [messages.REQUEST_SIGNALS_TITLE]
    warnings: list[str] = []
    listed = answer.get("signal_list")
    for kind in SIGNAL_KINDS if isinstance(listed, list) else ():
        names = _names(
            [
                item.get("name")
                for item in listed
                if isinstance(item, dict) and item.get("kind") == kind
            ]
        )
        if not names:
            continue
        count = io_request["signals"][kind]
        if len(names) > count:
            warnings.append(
                messages.REQUEST_SIGNALS_MISMATCH.format(kind=kind, count=count, listed=len(names))
            )
        entries = names + [messages.REQUEST_UNNAMED] * (count - len(names))
        for number, name in enumerate(entries, start=1):
            rows.append((kind, str(number), name))
            plain.append(messages.REQUEST_SIGNAL_ROW.format(kind=kind, number=number, name=name))
    if rows:
        shown.append(
            Table(
                title=messages.REQUEST_SIGNALS_TITLE,
                columns=messages.REQUEST_SIGNAL_COLUMNS,
                rows=tuple(rows),
                plain=tuple(plain),
            )
        )
    shown += warnings
    to_confirm = _names(answer.get("confirm"))
    if to_confirm:
        shown.append(
            BulletList(
                title=messages.REQUEST_TO_CONFIRM_TITLE, items=tuple(to_confirm), numbered=True
            )
        )
    return shown


def _hardware_view(recommendation: dict[str, Any]) -> View | str:
    """The proposed hardware: one row per I/O module in its slot, under the reason."""
    line = messages.HARDWARE_PROPOSAL.format(reason=recommendation["reason"])
    modules = recommendation.get("modules") or []
    if not modules:
        return line
    # The domain places the modules in consecutive slots from the first I/O slot, in order.
    slot = int((recommendation.get("rack") or {}).get("first_io_slot", 1))
    rows = []
    for module in modules:
        for _ in range(int(module.get("count", 1))):
            reason = messages.HARDWARE_MODULE_REASON.format(
                kind=module["kind"], channels=module["channels"]
            )
            rows.append((str(slot), module["catalog_ref"], reason))
            slot += 1
    return Table(title=line, columns=messages.HARDWARE_COLUMNS, rows=tuple(rows), plain=(line,))


class C1Flow:
    """One run of "create a project from scratch"."""

    def __init__(
        self,
        model: Model,
        tools: Tools,
        ui: Ui,
        settings: Settings,
        interpreter: Interpreter | None = None,
    ) -> None:
        self._model = model
        self._tools = tools
        self._ui = ui
        self._settings = settings
        # The console asks for the interpretation with its detail (the signals that were
        # understood, the blocks the text describes, what to confirm). Without it, as in the
        # evaluation harness, the model is asked exactly as the ``Model`` of the core says.
        self._interpret = interpreter or model.interpret
        # The last valid request that was understood, also when the run was cancelled, and the
        # blocks the text describes (only a detailed interpretation gives them).
        self.understood: dict[str, Any] | None = None
        self.described_blocks: list[str] = []
        # The text of the request, for the summary; a correction does not replace it.
        self._description = ""
        # The correction loop as the engineer reads it at the end: iteration, source, errors.
        self._cycle: list[tables.CycleEntry] = []
        self._stage = COMPILER

    async def run(self, text: str, previous: dict[str, Any] | None = None) -> Outcome:
        """Create the project ``text`` asks for.

        ``previous`` is a request understood before (a creation the engineer cancelled): the
        text is then a correction of it.
        """
        self._description = text
        io_request = self._agree_on_request(text, previous)
        if io_request is None:
            self._ui.say(messages.CANCELLED)
            return Outcome(status="cancelled")

        recommendation = await self._tools.call(
            DOMAIN, "recommend_hardware", {"io_request": io_request}
        )
        refused = self._refusal(recommendation, io_request)
        if refused is not None:
            return refused
        show_all(self._ui, [_hardware_view(recommendation)])
        if not self._ui.confirm(messages.CONFIRM_HARDWARE):
            self._ui.say(messages.CANCELLED)
            return Outcome(status="cancelled", io_request=io_request)

        built = await self._tools.call(DOMAIN, "build_project_model", {"io_request": io_request})
        refused = self._refusal(built, io_request)
        if refused is not None:
            return refused
        return await self._create_and_compile(io_request, built["project_model"])

    # ------------------------------------------------------------------ request

    def _agree_on_request(
        self, text: str, previous: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """Interpret, show and confirm; no tool is called until the engineer says yes."""
        while True:
            answer = self._interpret(text, previous)
            io_request = answer.get("io_request") or {}
            missing = [item for item in answer.get("missing", []) if item]
            problems = plc_contract.validate("io_request", io_request)
            if missing or problems:
                if missing:
                    self._ui.say(messages.REQUEST_MISSING.format(missing=", ".join(missing)))
                else:
                    first = problems[0]
                    self._ui.say(
                        messages.REQUEST_INVALID.format(path=first.path, detail=first.message)
                    )
            else:
                self.understood = io_request
                # A correction says nothing about the logic: the blocks described before stay.
                self.described_blocks = _names(answer.get("blocks")) or self.described_blocks
                self._ui.show(self._summary_panel(io_request))
                show_all(self._ui, _detail_views(io_request, answer))
                if self._ui.confirm(messages.CONFIRM_REQUEST):
                    return io_request
            text = self._ui.ask(messages.ASK_CORRECTION).strip()
            if not text:
                return None
            previous = io_request or previous

    @staticmethod
    def _summary(io_request: dict[str, Any]) -> str:
        signals = io_request["signals"]
        platform = theme.PLATFORM_NAMES[io_request["platform"]]
        family = io_request.get("controller_family")
        if family:
            # The engineer confirms the family that was understood with the rest of the request.
            platform = messages.PLATFORM_WITH_FAMILY.format(
                platform=platform, family=messages.FAMILY_NAMES.get(family, family)
            )
        return messages.REQUEST_SUMMARY.format(
            name=io_request["project_name"],
            platform=platform,
            di=signals["DI"],
            do=signals["DO"],
            ai=signals["AI"],
            ao=signals["AO"],
            reserve=f"{io_request['reserve_percent']:g}",
        )

    def _summary_panel(self, io_request: dict[str, Any]) -> Panel:
        """The summary as a panel; its plain text is the one line of 0.29.0."""
        signals = io_request["signals"]
        platform = theme.PLATFORM_NAMES[io_request["platform"]]
        family = io_request.get("controller_family")
        if family:
            platform = messages.PLATFORM_WITH_FAMILY.format(
                platform=platform, family=messages.FAMILY_NAMES.get(family, family)
            )
        counts = messages.REQUEST_SIGNAL_COUNTS.format(
            di=signals["DI"], do=signals["DO"], ai=signals["AI"], ao=signals["AO"]
        )
        reserve = messages.REQUEST_RESERVE.format(reserve=f"{io_request['reserve_percent']:g}")
        return Panel(
            title=messages.REQUEST_PANEL_TITLE,
            fields=(
                (messages.REQUEST_FIELD_PROJECT, io_request["project_name"]),
                (messages.REQUEST_FIELD_PLATFORM, platform),
                (messages.REQUEST_FIELD_SIGNALS, counts),
                (messages.REQUEST_FIELD_RESERVE, reserve),
                (messages.REQUEST_FIELD_DESCRIPTION, self._description),
            ),
            plain=(self._summary(io_request),),
        )

    def _refusal(self, result: dict[str, Any], io_request: dict[str, Any]) -> Outcome | None:
        """Turn a domain result that is not a go-ahead into the outcome that ends the run."""
        status = result.get("status")
        if status in ("fits", "ok"):
            return None
        if status == "does_not_fit":
            self._ui.say(
                messages.DOES_NOT_FIT.format(
                    required=result["slots_required"], available=result["slots_available"]
                )
            )
            return Outcome(
                status="does_not_fit",
                io_request=io_request,
                slots_required=result["slots_required"],
                slots_available=result["slots_available"],
            )
        reason = result.get("reason") or "; ".join(
            f"{error['path']}: {error['message']}" for error in result.get("errors", [])
        )
        self._ui.say(messages.UNSUPPORTED.format(reason=reason))
        return Outcome(status="unsupported", io_request=io_request)

    # ------------------------------------------------------------------ correction loop

    async def _create_and_compile(
        self, io_request: dict[str, Any], project_model: dict[str, Any]
    ) -> Outcome:
        limit = self._settings.max_iterations
        platform = project_model["platform"]
        outcome = Outcome(status="not_compiled", io_request=io_request, project_model=project_model)
        self._cycle = []
        for iteration in range(1, limit + 1):
            outcome.iterations = iteration
            outcome.io_request, outcome.project_model = io_request, project_model
            errors = await self._attempt(platform, project_model, iteration, outcome)
            if not errors:
                outcome.status = "compiled"
                outcome.errors = []
                self._cycle.append((iteration, "", 0))
                self._report_not_created(outcome)
                self._say_cycle()
                self._ui.say(
                    messages.COMPILED.format(
                        iterations=iteration,
                        noun=_plural(
                            iteration, messages.ITERATION_NOUN_ONE, messages.ITERATION_NOUN_MANY
                        ),
                        path=outcome.project_path,
                    )
                )
                return outcome

            outcome.errors = errors
            self._cycle.append((iteration, self._stage, len(errors)))
            self._ui.say(
                messages.ITERATION.format(
                    iteration=iteration,
                    limit=limit,
                    count=len(errors),
                    noun=_plural(len(errors), messages.ERROR_NOUN_ONE, messages.ERROR_NOUN_MANY),
                )
            )
            if all(error.get("kind") in ENGINEER_ONLY_KINDS for error in errors):
                outcome.status = "needs_engineer"
                self._ui.say(messages.NEEDS_ENGINEER)
                self._say_errors(errors)
                self._report_not_created(outcome)
                return outcome
            if iteration == limit:
                break
            self._say_errors(errors)
            proposal = await self._corrected(io_request, project_model, errors)
            if proposal is None:
                break
            io_request, project_model = proposal

        # The limit is never hidden: say it ran out and show the last errors.
        self._say_cycle()
        self._ui.say(
            messages.NOT_COMPILED.format(
                limit=limit,
                noun=_plural(limit, messages.ITERATION_NOUN_ONE, messages.ITERATION_NOUN_MANY),
            )
        )
        self._say_errors(outcome.errors)
        self._report_not_created(outcome)
        return outcome

    async def _attempt(
        self, platform: str, project_model: dict[str, Any], iteration: int, outcome: Outcome
    ) -> list[dict[str, Any]]:
        """Create and compile once; return the errors (empty when it compiled)."""
        name = theme.PLATFORM_NAMES[platform]
        work_dir = self._settings.work_dir / f"iter-{iteration}"
        self._ui.say(
            theme.status_line(
                "connecting", messages.CREATING.format(platform=name), color=self._settings.color
            )
        )
        created = await self._tools.call(
            platform, "create_project", {"project_model": project_model, "work_dir": str(work_dir)}
        )
        outcome.not_created = created.get("not_created", [])
        outcome.project_path = created.get("project_path")
        self._stage = CREATION
        if created.get("errors") or not outcome.project_path:
            return created.get("errors") or []
        self._stage = COMPILER
        self._ui.say(messages.PROJECT_CREATED.format(path=outcome.project_path))
        self._ui.say(theme.status_line("compiling", messages.COMPILING, color=self._settings.color))
        compiled = await self._tools.call(
            platform, "compile_project", {"project_path": outcome.project_path}
        )
        return [] if compiled.get("success") else compiled.get("errors", [])

    async def _corrected(
        self,
        io_request: dict[str, Any],
        project_model: dict[str, Any],
        errors: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """Ask the model for a correction and verify it with code before it is used."""
        proposal = self._model.propose_fix(io_request, project_model, errors)
        explanation = proposal.get("explanation", "")
        action = proposal.get("action")
        if action == "change_request" and proposal.get("io_request"):
            candidate = proposal["io_request"]
            problems = plc_contract.validate("io_request", candidate)
            if problems:
                self._ui.say(
                    messages.FIX_REJECTED.format(
                        detail=f"{problems[0].path}: {problems[0].message}"
                    )
                )
                return io_request, project_model
            built = await self._tools.call(DOMAIN, "build_project_model", {"io_request": candidate})
            if built.get("status") != "ok":
                self._ui.say(
                    messages.FIX_REJECTED.format(
                        detail=built.get("reason", built.get("status", ""))
                    )
                )
                return io_request, project_model
            self._ui.say(messages.PROPOSED_FIX.format(explanation=explanation))
            return candidate, built["project_model"]
        if action == "change_model" and proposal.get("project_model"):
            candidate = proposal["project_model"]
            verified = await self._tools.call(
                DOMAIN, "verify_project_model", {"project_model": candidate}
            )
            if not verified.get("valid"):
                issues = verified.get("issues", [])
                detail = issues[0]["message"] if issues else ""
                self._ui.say(messages.FIX_REJECTED.format(detail=detail))
                return io_request, project_model
            self._ui.say(messages.PROPOSED_FIX.format(explanation=explanation))
            return io_request, candidate
        self._ui.say(messages.MODEL_GAVE_UP.format(explanation=explanation))
        return None

    # ------------------------------------------------------------------ output

    def _say_errors(self, errors: list[dict[str, Any]]) -> None:
        if errors:
            self._ui.show(tables.error_table(errors, self._settings.color))

    def _say_cycle(self) -> None:
        if tables.needs_summary(self._cycle):
            self._ui.show(tables.cycle_table(self._cycle))

    def _report_not_created(self, outcome: Outcome) -> None:
        if not outcome.not_created:
            return
        header = messages.NOT_CREATED_HEADER.format(count=len(outcome.not_created))
        items = [(item["item"], item["manual_instruction"]) for item in outcome.not_created]
        plain = [header] + [
            messages.NOT_CREATED_ITEM.format(item=item, instruction=instruction)
            for item, instruction in items
        ]
        self._ui.show(
            Table(
                title=header,
                columns=messages.NOT_CREATED_COLUMNS,
                rows=tuple(items),
                plain=tuple(plain),
            )
        )
