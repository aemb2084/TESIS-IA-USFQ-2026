"""C4 for a block that cannot be rebuilt whole: edit one network and leave the rest alone.

An OB, a routine or a block with a network outside the neutral Ladder comes back from
``export_block`` without a whole block. The model then edits **one** converted network and
returns one network; ``replace_network`` puts it in its place:

    network -> contract -> operands -> confirmation -> replace_network -> compile -> read back

A network outside the model is never given to the model as something to edit, and after the
change every other network must come back exactly as it was. The operands of the new network
are names the project really has: the tags ``read_project`` returns, or the variables of the
block. The agent never invents a tag.
"""

from __future__ import annotations

import re
from typing import Any

import plc_contract
from plc_agent import messages
from plc_agent.c4 import FIRST_NUMBER, READ_BACK, _Cancelled, _logic_text
from plc_agent.c5 import COMPILER, CONTRACT, ENGINEER, IMPORT, VERIFIER, BlockTarget, C5Flow, _error
from plc_agent.console import tables, theme
from plc_agent.core import Model, Outcome, Settings, Tools, Ui, _plural

_NUMBERED = re.compile(
    r"\b(?:red|escal[oó]n|network|rung)\s+(?:n[uú]mero\s+|n[ºo°]\.?\s*)?(\d+)\b", re.IGNORECASE
)
_LITERAL = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")
_CONDITION_FIELDS = ("operand", "memory", "left", "right")
_OUTPUT_FIELDS = ("operand", "instance", "reset", "in1", "in2", "in", "out")


def network_operands(network: dict[str, Any]) -> list[str]:
    """Every name a network uses, without literals and without the member of an instance."""
    found: list[str] = []

    def take(item: dict[str, Any], fields: tuple[str, ...]) -> None:
        for field in fields:
            value = item.get(field)
            if isinstance(value, str) and value and not _LITERAL.match(value):
                found.append(value.partition(".")[0])

    def walk(conditions: list[dict[str, Any]]) -> None:
        for condition in conditions:
            for branch in condition.get("branches") or []:
                walk(branch)
            take(condition, _CONDITION_FIELDS)

    walk(network.get("conditions", []))
    for output in network.get("outputs", []):
        take(output, _OUTPUT_FIELDS)
    return found


class NetworkEditFlow:
    """One run of "change this network of that block"."""

    def __init__(self, model: Model, tools: Tools, ui: Ui, settings: Settings) -> None:
        self._model = model
        self._tools = tools
        self._ui = ui
        self._settings = settings
        self._dirty = False

    async def run(
        self,
        text: str,
        target: BlockTarget,
        exported: dict[str, Any],
        names_before: list[str],
    ) -> Outcome:
        outcome = Outcome(status="not_editable", project_path=target.project_path)
        platform = target.platform
        name = exported["name"]
        entry = self._pick(text, platform, name, exported["networks"], outcome)
        if entry is None:
            return outcome
        operands = await self._operands(target, exported)
        if operands is None:
            return outcome
        return await self._loop(text, target, exported, entry, operands, names_before)

    # ------------------------------------------------------------------ which network

    def _pick(
        self,
        text: str,
        platform: str,
        name: str,
        networks: list[dict[str, Any]],
        outcome: Outcome,
    ) -> dict[str, Any] | None:
        """The network the request names; asks when it names none and there are several."""
        term = theme.NETWORK_TERMS[platform]
        by_index = {network["index"]: network for network in networks}
        editable = [network for network in networks if network["status"] == "converted"]
        chosen: dict[str, Any] | None = None
        numbered = _NUMBERED.search(text)
        if numbered is not None:
            chosen = by_index.get(int(numbered.group(1)))
        if chosen is None:
            titled = [
                network
                for network in editable
                if len(network["network"]["title"]) >= 3
                and network["network"]["title"].lower() in text.lower()
            ]
            if len(titled) == 1:
                chosen = titled[0]
        if chosen is None and len(editable) == 1 and numbered is None:
            chosen = editable[0]
        if chosen is None:
            self._ui.say(messages.EDIT_NETWORKS_OF.format(name=name))
            for line in self._listing(platform, networks):
                self._ui.say(line)
            answer = self._ui.ask(messages.EDIT_WHICH_NETWORK.format(term_lower=term.lower()))
            chosen = by_index.get(int(answer)) if answer.strip().isdigit() else None
            if chosen is None:
                self._ui.say(messages.EDIT_CANCELLED)
                outcome.status = "cancelled"
                return None
        if chosen["status"] != "converted":
            reason = chosen.get("reason") or messages.EDIT_NETWORK_EMPTY_REASON
            self._ui.say(
                messages.EDIT_NETWORK_NOT_EDITABLE.format(
                    term=term, number=chosen["index"], name=name, reason=reason
                )
            )
            return None
        return chosen

    @staticmethod
    def _listing(platform: str, networks: list[dict[str, Any]]) -> list[str]:
        term = theme.NETWORK_TERMS[platform]
        lines = []
        for network in networks:
            number = network["index"]
            if network["status"] == "converted":
                lines.append(
                    messages.EDIT_BEFORE.format(
                        term=term, number=number, logic=_logic_text(network["network"])
                    ).replace(messages.EDIT_BEFORE_WORD, "")
                )
            elif network["status"] == "unsupported":
                lines.append(
                    messages.READ_NETWORK_UNSUPPORTED.format(
                        term=term, number=number, reason=network["reason"]
                    )
                )
            else:
                lines.append(messages.READ_NETWORK_EMPTY.format(term=term, number=number))
        return lines

    async def _operands(self, target: BlockTarget, exported: dict[str, Any]) -> list[str] | None:
        """The names the new network may use: the variables of the block, or the tags."""
        interface = exported.get("interface")
        # An OB also has an interface (Initial_Call, Remanence), but its logic works on tags.
        if interface and exported.get("kind") not in ("program", "routine"):
            return [
                variable["name"]
                for section in ("inputs", "outputs", "statics")
                for variable in interface.get(section) or []
            ]
        structure = await self._tools.call(
            target.platform,
            "read_project",
            {"platform": target.platform, "project_path": target.project_path},
        )
        if structure.get("errors"):
            self._say_errors(structure["errors"])
            return None
        return [tag["name"] for tag in structure.get("tags", [])]

    # ------------------------------------------------------------------ loop

    async def _loop(
        self,
        text: str,
        target: BlockTarget,
        exported: dict[str, Any],
        entry: dict[str, Any],
        operands: list[str],
        names_before: list[str],
    ) -> Outcome:
        limit = self._settings.max_iterations
        platform = target.platform
        name = exported["name"]
        current = entry["network"]
        outcome = Outcome(status="not_compiled", project_path=target.project_path)
        previous: dict[str, Any] | None = None
        errors: list[dict[str, Any]] = []
        exhausted = True
        for iteration in range(1, limit + 1):
            outcome.iterations = iteration
            proposal = self._model.edit_network(
                {
                    "platform": platform,
                    "request": text,
                    "block_name": name,
                    "network": current,
                    "network_number": entry["index"],
                    "operands": operands,
                    "previous_network": previous,
                    "errors": errors,
                }
            )
            if not proposal.get("possible"):
                self._ui.say(
                    messages.MODEL_NO_EDIT.format(explanation=proposal.get("explanation", ""))
                )
                exhausted = False
                break
            network = proposal.get("network")
            if previous is not None and network == previous:
                self._ui.say(messages.SAME_PROPOSAL)
                self._say_errors(outcome.errors)
                exhausted = False
                break
            previous = network

            try:
                source, found = await self._check(
                    target, exported, entry, network, operands, proposal, outcome
                )
            except _Cancelled:
                await self._restore(target, name, entry, outcome)
                self._ui.say(messages.EDIT_CANCELLED)
                outcome.status = "cancelled"
                return outcome

            if source is None:
                self._say_cycle(outcome, passed=iteration)
                return await self._finish(target, exported, entry, names_before, outcome, iteration)

            outcome.errors = found
            if source in (ENGINEER, READ_BACK):
                outcome.status = "needs_engineer" if source == ENGINEER else "not_verified"
                self._ui.say(
                    messages.NEEDS_ENGINEER if source == ENGINEER else messages.EDIT_NOT_VERIFIED
                )
                self._say_errors(found)
                await self._restore(target, name, entry, outcome)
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
            self._say_cycle(outcome)
            noun = _plural(limit, messages.ITERATION_NOUN_ONE, messages.ITERATION_NOUN_MANY)
            self._ui.say(messages.NOT_COMPILED.format(limit=limit, noun=noun))
            self._say_errors(outcome.errors)
        await self._restore(target, name, entry, outcome)
        return outcome

    async def _check(
        self,
        target: BlockTarget,
        exported: dict[str, Any],
        entry: dict[str, Any],
        network: Any,
        operands: list[str],
        proposal: dict[str, Any],
        outcome: Outcome,
    ) -> tuple[str | None, list[dict[str, Any]]]:
        """Run the stages in order; the first one with errors rejects the proposal."""
        platform = target.platform
        name = exported["name"]
        index = entry["index"]
        outcome.block_compiled = False

        def at(message: str) -> dict[str, Any]:
            error = _error(platform, name, message)
            error["location"]["network"] = index
            return error

        arguments = self._arguments(target, name, index, network)
        problems = plc_contract.validate("replace_network.input", arguments)
        if problems:
            first = problems[0]
            detail = messages.EDIT_NETWORK_CONTRACT.format(path=first.path, detail=first.message)
            return CONTRACT, [at(detail)]
        if network == entry["network"]:
            return CONTRACT, [at(messages.EDIT_NETWORK_SAME)]

        known = {operand.lower() for operand in operands}
        unknown = [operand for operand in network_operands(network) if operand.lower() not in known]
        if unknown:
            return VERIFIER, [
                at(
                    messages.EDIT_NETWORK_UNKNOWN_OPERAND.format(
                        operand=operand, names=", ".join(operands) or messages.NOTHING
                    )
                )
                for operand in dict.fromkeys(unknown)
            ]

        term = theme.NETWORK_TERMS[platform]
        self._ui.say(
            messages.EDIT_NETWORK_HEADER.format(
                term_lower=term.lower(),
                number=index,
                name=name,
                explanation=proposal.get("explanation", ""),
            )
        )
        self._ui.say(
            messages.EDIT_BEFORE.format(
                term=term, number=index, logic=_logic_text(entry["network"])
            )
        )
        self._ui.say(
            messages.EDIT_AFTER.format(term=term, number=index, logic=_logic_text(network))
        )
        self._ui.say(messages.EDIT_NETWORK_UNTOUCHED)
        if not self._ui.confirm(messages.EDIT_CONFIRM.format(name=name)):
            raise _Cancelled

        self._say_state(
            "connecting", messages.IMPORTING.format(platform=theme.PLATFORM_NAMES[platform])
        )
        replaced = await self._tools.call(platform, "replace_network", arguments)
        if not replaced.get("replaced"):
            return C5Flow._blame(IMPORT, replaced.get("errors", []))
        self._dirty = True
        outcome.edit = {
            "changed": [index - FIRST_NUMBER[platform] + 1],
            "added": [],
            "removed": [],
            "statics": [],
        }

        errors = await self._compile(target)
        if errors:
            return C5Flow._blame(COMPILER, errors)
        outcome.block_compiled = True

        # Read back: the new network is in its place and every other one is as it was.
        read = await self._tools.call(
            platform,
            "export_block",
            {"platform": platform, "project_path": target.project_path, "block_name": name},
        )
        expected = [
            {"index": index, "status": "converted", "network": network}
            if item["index"] == index
            else item
            for item in exported["networks"]
        ]
        if read.get("errors") or read.get("networks") != expected:
            return READ_BACK, read.get("errors") or [
                at(messages.EDIT_NETWORK_OTHERS_CHANGED.format(name=name))
            ]
        return None, []

    async def _finish(
        self,
        target: BlockTarget,
        exported: dict[str, Any],
        entry: dict[str, Any],
        names_before: list[str],
        outcome: Outcome,
        iteration: int,
    ) -> Outcome:
        platform = target.platform
        listed = await self._tools.call(
            platform, "list_blocks", {"platform": platform, "project_path": target.project_path}
        )
        names_after = [item["name"] for item in listed.get("blocks", [])]
        outcome.errors = []
        if listed.get("errors") or sorted(names_after) != sorted(names_before):
            outcome.status = "not_verified"
            self._ui.say(messages.EDIT_BLOCK_LIST_CHANGED)
            return outcome
        self._dirty = False
        outcome.status = "compiled"
        self._ui.say(
            messages.EDIT_NETWORK_APPLIED.format(
                iterations=iteration,
                noun=_plural(iteration, messages.ITERATION_NOUN_ONE, messages.ITERATION_NOUN_MANY),
                name=exported["name"],
                summary=messages.EDIT_NETWORK_SUMMARY.format(
                    term=theme.NETWORK_TERMS[platform], number=entry["index"]
                ),
                path=target.project_path,
            )
        )
        return outcome

    async def _restore(
        self, target: BlockTarget, name: str, entry: dict[str, Any], outcome: Outcome
    ) -> None:
        """Put the original network back when the project holds a proposal that failed."""
        if not self._dirty:
            return
        replaced = await self._tools.call(
            target.platform,
            "replace_network",
            self._arguments(target, name, entry["index"], entry["network"]),
        )
        errors = replaced.get("errors", []) if not replaced.get("replaced") else []
        if not errors:
            errors = await self._compile(target)
        if errors:
            self._ui.say(messages.EDIT_NETWORK_NOT_RESTORED.format(name=name))
            self._say_errors(errors)
            return
        self._dirty = False
        outcome.restored = True
        self._ui.say(messages.EDIT_NETWORK_RESTORED.format(name=name))

    @staticmethod
    def _arguments(target: BlockTarget, name: str, index: int, network: Any) -> dict[str, Any]:
        return {
            "platform": target.platform,
            "project_path": target.project_path,
            "block_name": name,
            "index": index,
            "network": network,
        }

    async def _compile(self, target: BlockTarget) -> list[dict[str, Any]]:
        self._say_state("compiling", messages.COMPILING)
        compiled = await self._tools.call(
            target.platform, "compile_project", {"project_path": target.project_path}
        )
        return [] if compiled.get("success") else compiled.get("errors", [])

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
