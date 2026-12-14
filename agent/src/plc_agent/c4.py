"""Core of the agent for C4: edit the logic of an existing block, without collateral changes.

The block is read (``export_block``), the model proposes the whole edited block and declares
which networks it changed, and code decides what really changed:

    edit -> contract -> collateral changes -> verifier -> confirmation -> import -> compile
         -> simulation -> read back

One iteration is one proposal of the model. The first stage that finds an error rejects it and
its structured errors go back to the model. A difference outside the networks the model declared
is a rejection of its own (``collateral``): nothing is imported for it.

The project always ends in a known state: when a proposal was imported and the edit did not end
well (the limit ran out, the engineer said no, an error only the engineer can fix), the block
that was read is imported again and the console says so.

This flow edits blocks that ``export_block`` returns whole (an FB or an AOI inside the neutral
Ladder). Inputs, outputs and the name of the block never change; internal variables may
(measured in TESIS-TASK-C4-FACTIBILIDAD).
"""

from __future__ import annotations

from typing import Any

import plc_contract
from plc_agent import messages
from plc_agent.c2 import main_block, named_block
from plc_agent.c5 import (
    COMPILER,
    CONTRACT,
    ENGINEER,
    IMPORT,
    MAIN_TARGET,
    SIMULATION,
    VERIFIER,
    BlockTarget,
    C5Flow,
    _error,
    _output_text,
    _series_text,
)
from plc_agent.console import tables, theme
from plc_agent.console.views import Table, View
from plc_agent.core import DOMAIN, Model, Outcome, Settings, Tools, Ui, _plural

COLLATERAL = "collateral"
# Not a source of rejection of the model: what the platform kept is not what was imported.
READ_BACK = "read_back"

# The number the engineer reads for the first network: export_block numbers from 1 in TIA
# Portal and from 0 in Studio 5000. The model always numbers from 1.
FIRST_NUMBER = {"tia": 1, "logix": 0}
EDITABLE_KINDS = ("function_block", "aoi")

# ---------------------------------------------------------------------- differences


def _logic_text(network: dict[str, Any]) -> str:
    conditions = _series_text(network["conditions"]) or messages.LADDER_ALWAYS
    outputs = "; ".join(_output_text(output) for output in network["outputs"])
    title = messages.READ_NETWORK_TITLE.format(title=network["title"]) if network["title"] else ""
    return messages.EDIT_LOGIC.format(title=title, conditions=conditions, outputs=outputs)


def _statics_changes(diff: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in diff.get("interface_changes", []) if item["section"] == "statics"]


def render_differences(
    platform: str,
    before: dict[str, Any],
    after: dict[str, Any],
    diff: dict[str, Any],
    explanation: str,
) -> list[str]:
    """What an edit changes, network by network, as the engineer reads it."""
    term = theme.NETWORK_TERMS[platform]
    offset = FIRST_NUMBER[platform] - 1
    lines = [messages.EDIT_HEADER.format(name=before["name"], explanation=explanation)]
    for change in _statics_changes(diff):
        variable = change["after"] or change["before"]
        lines.append(
            messages.EDIT_STATIC[change["change"]].format(
                name=variable["name"], type=variable["type"]
            )
        )
    for pair in diff["changed"]:
        number = pair["index"] + offset
        old = before["networks"][pair["index"] - 1]
        new = after["networks"][pair["new_index"] - 1]
        lines.append(messages.EDIT_BEFORE.format(term=term, number=number, logic=_logic_text(old)))
        lines.append(messages.EDIT_AFTER.format(term=term, number=number, logic=_logic_text(new)))
    for index in diff["removed"]:
        lines.append(
            messages.EDIT_REMOVED.format(
                term=term, number=index + offset, logic=_logic_text(before["networks"][index - 1])
            )
        )
    for index in diff["added"]:
        lines.append(
            messages.EDIT_ADDED.format(
                term=term, number=index + offset, logic=_logic_text(after["networks"][index - 1])
            )
        )
    one, many = messages.READ_NETWORK_NOUNS[platform]
    untouched = len(before["networks"]) - len(diff["changed"]) - len(diff["removed"])
    lines.append(
        messages.EDIT_UNTOUCHED.format(count=untouched, noun=_plural(untouched, one, many))
    )
    return lines


def _logic_cell(network: dict[str, Any]) -> str:
    return _logic_text(network).lstrip(" ·:").strip()


def differences_views(
    platform: str,
    before: dict[str, Any],
    after: dict[str, Any],
    diff: dict[str, Any],
    explanation: str,
) -> list[View | str]:
    """What an edit changes as a table (one row per network state) and the untouched count."""
    lines = render_differences(platform, before, after, diff, explanation)
    offset = FIRST_NUMBER[platform] - 1
    rows: list[tuple[str, str, str]] = []
    for change in _statics_changes(diff):
        variable = change["after"] or change["before"]
        rows.append(("", messages.EDIT_CHANGE_STATIC, f"{variable['name']} {variable['type']}"))
    for pair in diff["changed"]:
        number = str(pair["index"] + offset)
        old = before["networks"][pair["index"] - 1]
        new = after["networks"][pair["new_index"] - 1]
        rows.append((number, messages.EDIT_CHANGE_BEFORE, _logic_cell(old)))
        rows.append((number, messages.EDIT_CHANGE_AFTER, _logic_cell(new)))
    for index in diff["removed"]:
        network = before["networks"][index - 1]
        rows.append((str(index + offset), messages.EDIT_CHANGE_REMOVED, _logic_cell(network)))
    for index in diff["added"]:
        network = after["networks"][index - 1]
        rows.append((str(index + offset), messages.EDIT_CHANGE_ADDED, _logic_cell(network)))
    table = Table(
        title=lines[0],
        columns=(theme.NETWORK_TERMS[platform], *messages.EDIT_COLUMNS),
        rows=tuple(rows),
        plain=tuple(lines[:-1]),
    )
    return [table, lines[-1]]


def _summary(platform: str, edit: dict[str, Any]) -> str:
    """One line with the networks an applied edit changed, in the engineer's numbering."""
    term = theme.NETWORK_TERMS[platform]
    offset = FIRST_NUMBER[platform] - 1
    parts = [
        text.format(term=term, number=number + offset)
        for key, text in (
            ("changed", messages.EDIT_SUMMARY_CHANGED),
            ("added", messages.EDIT_SUMMARY_ADDED),
            ("removed", messages.EDIT_SUMMARY_REMOVED),
        )
        for number in edit[key]
    ]
    if edit["statics"]:
        parts.append(messages.EDIT_SUMMARY_STATICS.format(names=", ".join(edit["statics"])))
    return "; ".join(parts)


# ---------------------------------------------------------------------- flow


class _Cancelled(Exception):
    """The engineer said no to a proposal."""


class EditFlow:
    """One run of "change this block of the project"."""

    def __init__(
        self,
        model: Model,
        tools: Tools,
        ui: Ui,
        settings: Settings,
        compiled: set[str] | None = None,
    ) -> None:
        self._model = model
        self._tools = tools
        self._ui = ui
        self._settings = settings
        # Copies of existing projects already compiled in this session (shared with reading).
        self._compiled = compiled if compiled is not None else set()
        # Whether the project holds a proposal instead of the block that was read.
        self._dirty = False

    async def run(
        self,
        text: str,
        target: BlockTarget,
        block_name: str | None = None,
        test: dict[str, Any] | None = None,
    ) -> Outcome:
        """Read the block, ask the model for the edit, check it and correct up to the limit.

        ``block_name`` names the block when the request does not (the benchmark); ``test`` adds
        the simulation of the edited block as a stage.
        """
        outcome = Outcome(status="not_editable", project_path=target.project_path)
        platform = target.platform
        where = {"platform": platform, "project_path": target.project_path}
        if platform == "tia" and target.existing and target.project_path not in self._compiled:
            # TIA Portal only exports blocks that compile (measured in C2).
            self._say_state("compiling", messages.READ_COMPILING_COPY)
            await self._tools.call(
                platform, "compile_project", {"project_path": where["project_path"]}
            )
            self._compiled.add(target.project_path)

        listed = await self._tools.call(platform, "list_blocks", where)
        if listed.get("errors"):
            self._say_errors(listed["errors"])
            return outcome
        blocks = listed.get("blocks", [])
        chosen = self._choose(text, blocks, block_name, platform)
        if chosen is None:
            return outcome

        self._say_state(
            "connecting", messages.EDIT_READING.format(platform=theme.PLATFORM_NAMES[platform])
        )
        exported = await self._tools.call(
            platform, "export_block", {**where, "block_name": chosen["name"]}
        )
        if exported.get("errors"):
            self._say_errors(exported["errors"])
            return outcome
        original = exported.get("block")
        if not original and any(
            network["status"] == "converted" for network in exported.get("networks", [])
        ):
            # The block cannot be rebuilt whole, but some of its networks are in the model:
            # one of them is edited and the rest is left alone.
            from plc_agent.c4_network import NetworkEditFlow

            return await NetworkEditFlow(self._model, self._tools, self._ui, self._settings).run(
                text, target, exported, [item["name"] for item in blocks]
            )
        if not original:
            self._say_not_convertible(platform, chosen["name"], exported)
            return outcome

        return await self._loop(text, target, original, [item["name"] for item in blocks], test)

    def _choose(
        self, text: str, blocks: list[dict[str, Any]], block_name: str | None, platform: str
    ) -> dict[str, Any] | None:
        """The block the request names, when it is one this flow can edit."""
        if block_name is not None:
            chosen = next(
                (item for item in blocks if item["name"].lower() == block_name.lower()), None
            )
        else:
            chosen = named_block(text, blocks) or main_block(text, blocks, platform)
        editable = [item["name"] for item in blocks if item["kind"] in EDITABLE_KINDS]
        if chosen is None:
            self._ui.say(
                messages.EDIT_BLOCK_NOT_NAMED.format(
                    names=", ".join(editable) or messages.NOTHING, main=MAIN_TARGET[platform]
                )
            )
            return None
        if chosen["kind"] not in EDITABLE_KINDS and chosen["kind"] not in ("program", "routine"):
            self._ui.say(messages.EDIT_KIND_NOT_EDITABLE.format(name=chosen["name"]))
            return None
        return chosen

    async def _loop(
        self,
        text: str,
        target: BlockTarget,
        original: dict[str, Any],
        names_before: list[str],
        test: dict[str, Any] | None,
    ) -> Outcome:
        limit = self._settings.max_iterations
        platform = target.platform
        outcome = Outcome(status="not_compiled", project_path=target.project_path)
        previous: dict[str, Any] | None = None
        errors: list[dict[str, Any]] = []
        exhausted = True
        for iteration in range(1, limit + 1):
            outcome.iterations = iteration
            proposal = self._model.edit_block(
                {
                    "platform": platform,
                    "request": text,
                    "block": original,
                    "first_network_number": FIRST_NUMBER[platform],
                    "previous_edit": previous,
                    "errors": errors,
                }
            )
            if isinstance(proposal, dict) and proposal.get("possible") is False:
                self._ui.say(
                    messages.MODEL_NO_EDIT.format(explanation=proposal.get("explanation", ""))
                )
                exhausted = False
                break
            if previous is not None and proposal == previous:
                self._ui.say(messages.SAME_PROPOSAL)
                self._say_errors(outcome.errors)
                exhausted = False
                break
            previous = proposal
            if isinstance(proposal, dict) and isinstance(proposal.get("block"), dict):
                outcome.block = proposal["block"]

            try:
                source, found = await self._check(proposal, original, target, test, outcome)
            except _Cancelled:
                await self._restore(target, original, outcome)
                self._ui.say(messages.EDIT_CANCELLED)
                outcome.status = "cancelled"
                return outcome

            if source is None:
                self._say_cycle(outcome, passed=iteration)
                return await self._finish(target, original, names_before, outcome, iteration)

            outcome.errors = found
            if source in (ENGINEER, READ_BACK):
                outcome.status = "needs_engineer" if source == ENGINEER else "not_verified"
                self._ui.say(
                    messages.NEEDS_ENGINEER if source == ENGINEER else messages.EDIT_NOT_VERIFIED
                )
                self._say_errors(found)
                await self._restore(target, original, outcome)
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
                self._say_errors(found)
            errors = [{**error, "source": source} for error in found]

        if exhausted:
            # The limit is never hidden: say it ran out and show the last errors.
            self._say_cycle(outcome)
            noun = _plural(limit, messages.ITERATION_NOUN_ONE, messages.ITERATION_NOUN_MANY)
            text_out = (
                messages.EDIT_NOT_CORRECT if outcome.block_compiled else messages.NOT_COMPILED
            )
            self._ui.say(text_out.format(limit=limit, noun=noun))
            self._say_errors(outcome.errors)
        if outcome.block_compiled:
            outcome.status = "not_correct"
        await self._restore(target, original, outcome)
        return outcome

    async def _check(
        self,
        proposal: Any,
        original: dict[str, Any],
        target: BlockTarget,
        test: dict[str, Any] | None,
        outcome: Outcome,
    ) -> tuple[str | None, list[dict[str, Any]]]:
        """Run the stages in order; the first one with errors rejects the proposal."""
        platform = target.platform
        name = original["name"]
        outcome.block_compiled = False
        outcome.functional_passed = None

        problems = plc_contract.validate("ladder_edit", proposal)
        if problems:
            first = problems[0]
            detail = messages.EDIT_CONTRACT.format(path=first.path, detail=first.message)
            return CONTRACT, [_error(platform, name, detail)]
        block = proposal["block"]

        diff = await self._tools.call(
            DOMAIN, "diff_ladder_blocks", {"before": original, "after": block}
        )
        collateral = self._collateral(platform, name, proposal, diff)
        if collateral:
            return COLLATERAL, collateral
        statics = _statics_changes(diff)
        if not (diff["changed"] or diff["added"] or diff["removed"] or statics):
            return CONTRACT, [_error(platform, name, messages.EDIT_NOTHING_CHANGED)]
        outcome.edit = {
            "changed": [pair["index"] for pair in diff["changed"]],
            "added": list(diff["added"]),
            "removed": list(diff["removed"]),
            "statics": [item["name"] for item in statics],
        }

        verified = await self._tools.call(
            DOMAIN, "verify_ladder_block", {"platform": platform, "block": block}
        )
        if not verified.get("valid"):
            return VERIFIER, verified.get("errors", [])

        for item in differences_views(
            platform, original, block, diff, proposal.get("explanation", "")
        ):
            if isinstance(item, str):
                self._ui.say(item)
            else:
                self._ui.show(item)
        if not self._ui.confirm(messages.EDIT_CONFIRM.format(name=name)):
            raise _Cancelled

        self._say_state(
            "connecting", messages.IMPORTING.format(platform=theme.PLATFORM_NAMES[platform])
        )
        imported = await self._import(target, block)
        if not imported.get("imported"):
            return C5Flow._blame(IMPORT, imported.get("errors", []))
        self._dirty = True

        errors = await self._compile(target)
        if errors:
            return C5Flow._blame(COMPILER, errors)
        outcome.block_compiled = True

        if test is not None:
            self._say_state("simulating", messages.SIMULATING)
            simulated = await self._tools.call(
                DOMAIN, "simulate_ladder_block", {"block": block, "test": test}
            )
            outcome.functional_passed = bool(simulated.get("passed"))
            if not outcome.functional_passed:
                return SIMULATION, C5Flow._differences(platform, name, simulated)

        # Read back: what the platform holds must be what was proposed.
        read = await self._tools.call(
            platform,
            "export_block",
            {"platform": platform, "project_path": target.project_path, "block_name": name},
        )
        kept = (read.get("block") or {}).get("networks")
        if read.get("errors") or kept != block["networks"]:
            return READ_BACK, read.get("errors") or [
                _error(platform, name, messages.EDIT_READ_BACK_DIFFERS.format(name=name))
            ]
        return None, []

    @staticmethod
    def _collateral(
        platform: str, name: str, proposal: dict[str, Any], diff: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Every difference the model did not declare, and every change that is never allowed."""

        def at(network: int, text: str) -> dict[str, Any]:
            error = _error(platform, name, text.format(number=network))
            error["location"]["network"] = network
            return error

        errors = [_error(platform, name, detail["message"]) for detail in diff.get("errors", [])]
        if diff.get("name_changed"):
            errors.append(_error(platform, name, messages.COLLATERAL_NAME.format(name=name)))
        for change in diff["interface_changes"]:
            if change["section"] != "statics":
                errors.append(
                    _error(
                        platform,
                        name,
                        messages.COLLATERAL_INTERFACE[change["change"]].format(name=change["name"]),
                    )
                )
        declared = set(proposal["changed_networks"])
        errors += [
            at(pair["index"], messages.COLLATERAL_CHANGED)
            for pair in diff["changed"]
            if pair["index"] not in declared and pair["index"] not in proposal["removed_networks"]
        ]
        errors += [
            at(index, messages.COLLATERAL_REMOVED)
            for index in diff["removed"]
            if index not in proposal["removed_networks"] and index not in declared
        ]
        errors += [
            at(index, messages.COLLATERAL_ADDED)
            for index in diff["added"]
            if index not in proposal["added_networks"]
        ]
        return errors

    async def _finish(
        self,
        target: BlockTarget,
        original: dict[str, Any],
        names_before: list[str],
        outcome: Outcome,
        iteration: int,
    ) -> Outcome:
        """The edit is in the project and compiles: check that the list of blocks is the same."""
        platform = target.platform
        listed = await self._tools.call(
            platform, "list_blocks", {"platform": platform, "project_path": target.project_path}
        )
        names_after = [item["name"] for item in listed.get("blocks", [])]
        outcome.errors = []
        # The same blocks, in any order: TIA Portal lists a reimported block after the others.
        if listed.get("errors") or sorted(names_after) != sorted(names_before):
            outcome.status = "not_verified"
            self._ui.say(messages.EDIT_BLOCK_LIST_CHANGED)
            return outcome
        self._dirty = False
        outcome.status = "compiled"
        self._ui.say(
            messages.EDIT_APPLIED.format(
                iterations=iteration,
                noun=_plural(iteration, messages.ITERATION_NOUN_ONE, messages.ITERATION_NOUN_MANY),
                name=original["name"],
                summary=_summary(platform, outcome.edit or {}),
                path=target.project_path,
            )
        )
        return outcome

    async def _restore(
        self, target: BlockTarget, original: dict[str, Any], outcome: Outcome
    ) -> None:
        """Put back the block that was read when the project holds a proposal that failed."""
        if not self._dirty:
            return
        imported = await self._import(target, original)
        errors = imported.get("errors", []) if not imported.get("imported") else []
        if not errors:
            errors = await self._compile(target)
        if errors:
            self._ui.say(messages.EDIT_NOT_RESTORED.format(name=original["name"]))
            self._say_errors(errors)
            return
        self._dirty = False
        outcome.restored = True
        self._ui.say(messages.EDIT_RESTORED.format(name=original["name"]))

    async def _import(self, target: BlockTarget, block: dict[str, Any]) -> dict[str, Any]:
        return await self._tools.call(
            target.platform,
            "import_block",
            {
                "platform": target.platform,
                "project_path": target.project_path,
                "block": block,
                "overwrite": True,
            },
        )

    async def _compile(self, target: BlockTarget) -> list[dict[str, Any]]:
        self._say_state("compiling", messages.COMPILING)
        compiled = await self._tools.call(
            target.platform, "compile_project", {"project_path": target.project_path}
        )
        return [] if compiled.get("success") else compiled.get("errors", [])

    def _say_not_convertible(self, platform: str, name: str, exported: dict[str, Any]) -> None:
        self._ui.say(messages.EDIT_NOT_CONVERTIBLE.format(name=name))
        term = theme.NETWORK_TERMS[platform]
        for network in exported.get("networks", []):
            if network["status"] == "unsupported":
                self._ui.say(
                    messages.READ_NETWORK_UNSUPPORTED.format(
                        term=term, number=network["index"], reason=network["reason"]
                    )
                )

    def _say_state(self, state: str, text: str) -> None:
        self._ui.say(theme.status_line(state, text, color=self._settings.color))

    def _say_errors(self, errors: list[dict[str, Any]]) -> None:
        if errors:
            self._ui.show(tables.error_table(errors, self._settings.color))

    def _say_cycle(self, outcome: Outcome, passed: int | None = None) -> None:
        """What each iteration of the loop ended with, when there was more than one."""
        entries = tables.cycle_entries(outcome.rejections, passed)
        if tables.needs_summary(entries):
            self._ui.show(tables.cycle_table(entries))
