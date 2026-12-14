"""C5: name and comment the tags wired to the calls of a block, from the use of each signal.

The agent walks the tags the calls of a block are wired to. For each one it says which pin of
which instance it goes to, proposes a name built from that use (``Bomba_Acido_Marcha``) and asks
for the name and the comment the engineer wants. What was agreed is kept in the memory of the
project (``tag_notes``) and, when the engineer confirms, written to the project with
``update_tags``: the name and the comment in TIA Portal; in Studio 5000 the description, and the
name as a manual instruction, because its SDK cannot rename a tag.

Everything here is code: the memory already knows the calls, so the model is not asked for
anything. When the engineer applies a name by hand, ``reconcile`` makes the memory follow it the
next time the project is read.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from plc_agent import messages
from plc_agent.c5 import FALSE_LITERAL, MAIN_TARGET, BlockTarget
from plc_agent.console import tables, theme
from plc_agent.console.views import Choice, Table
from plc_agent.core import Settings, Tools, Ui
from plc_agent.memory import ProjectMemory

__all__ = [
    "Connection",
    "Reconciled",
    "TagNotesFlow",
    "TagNotesOutcome",
    "connections",
    "reconcile",
    "suggest_name",
]

# A tag name both platforms accept: the pattern of update_tags.input.schema.json.
NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
NAME_LENGTH = 40
# How many times the engineer is asked whether the project is written.
WRITE_ATTEMPTS = 3
_LITERALS = {literal.lower() for literal in FALSE_LITERAL.values()}

AGREED = "agreed"
CANCELLED = "cancelled"
NOTHING_TO_LABEL = "nothing_to_label"
WRITTEN = "written"
NOT_WRITTEN = "not_written"
NOT_COMPILED = "not_compiled"

RENAMED = "renamed"
NOT_APPLIED = "not_applied"
AMBIGUOUS = "ambiguous"
MISSING = "missing"


@dataclass(frozen=True)
class Connection:
    """A tag and the pin of the call it is wired to; a deduced call only knows the tag."""

    tag: str
    block: str
    instance: str
    parameter: str
    target_block: str
    deduced: bool = False


@dataclass
class TagNotesOutcome:
    """How the walk ended and the notes that stand for the tags it went through."""

    status: str
    block: str = ""
    notes: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Reconciled:
    """What reading the project found about an agreed name."""

    tag: str
    name: str
    # renamed | not_applied | ambiguous | missing
    status: str


class _Cancelled(Exception):
    """The engineer ended the walk."""


class _Skipped(Exception):
    """The engineer left this tag as it is."""


def _same(left: str, right: str) -> bool:
    return left.lower() == right.lower()


def _identifier(text: str) -> str:
    """A text with only the characters of a tag name: no accents, no spaces."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return re.sub(r"[^A-Za-z0-9_]+", "_", plain).strip("_")


def suggest_name(instance: str, parameter: str, taken: set[str]) -> str:
    """The name the use of a signal gives it: the instance of the call and the pin.

    ``Bomba_Acido_Marcha`` for the pin ``Marcha`` of the instance ``Bomba_Acido``. It fits the
    pattern of the contract: when it is too long the pin is kept whole and the instance is cut.
    It never repeats a name of ``taken`` (in lower case). Empty when the pin is not known.
    """
    owner, pin = _identifier(instance), _identifier(parameter)
    if not owner or not pin:
        return ""
    pin = pin[: NAME_LENGTH - 2]
    owner = owner[: NAME_LENGTH - len(pin) - 1].rstrip("_") or "_"
    base = f"{owner}_{pin}"
    if base[0].isdigit():
        base = ("_" + base)[:NAME_LENGTH]
    name, number = base, 1
    while name.lower() in taken:
        number += 1
        suffix = f"_{number}"
        name = base[: NAME_LENGTH - len(suffix)].rstrip("_") + suffix
    return name


def _numbers(answer: str, count: int) -> list[int]:
    """The numbers of «1, 3-5», in order and once each; empty when any part is not in 1..count."""
    found: list[int] = []
    for part in re.split(r"[,\s]+", answer.strip()):
        single = re.fullmatch(r"(\d+)", part)
        span = re.fullmatch(r"(\d+)-(\d+)", part)
        if single:
            first = last = int(single.group(1))
        elif span:
            first, last = int(span.group(1)), int(span.group(2))
        else:
            return []
        if not 1 <= first <= last <= count:
            return []
        found += [number for number in range(first, last + 1) if number not in found]
    return found


def connections(calls: list[dict[str, Any]], block: str) -> list[Connection]:
    """The tags the calls of a block are wired to: oldest call first, each tag once."""
    found: list[Connection] = []
    seen: set[str] = set()
    for call in calls:
        if not _same(call.get("block", ""), block):
            continue
        for argument in call.get("arguments", []):
            tag = str(argument.get("operand", ""))
            if not tag or tag.lower() in _LITERALS or tag.lower() in seen:
                continue
            seen.add(tag.lower())
            found.append(
                Connection(
                    tag=tag,
                    block=call.get("block", ""),
                    instance=call.get("instance", ""),
                    parameter=argument.get("parameter", ""),
                    target_block=call.get("target_block", ""),
                    deduced=bool(call.get("deduced")),
                )
            )
    return found


def _renamed(names: list[str], tag: str, name: str) -> list[str]:
    return [name if _same(known, tag) else known for known in names]


def rename_in_memory(data: dict[str, Any], tag: str, name: str) -> None:
    """A tag has another name in the project: the tags, the calls and its note follow it."""
    kept = data.get("tags") or {}
    for section in ("inputs", "outputs"):
        kept[section] = _renamed(kept.get(section, []), tag, name)
    for call in data.get("calls") or []:
        for argument in call.get("arguments", []):
            if _same(argument.get("operand", ""), tag):
                argument["operand"] = name
    for note in data.get("tag_notes") or []:
        if _same(note["tag"], tag):
            note["tag"] = name


def reconcile(data: dict[str, Any], structure: dict[str, Any]) -> list[Reconciled]:
    """Make the memory follow the agreed names the engineer applied in the project.

    ``data`` is the content of the memory and ``structure`` what ``read_project`` returned. For
    each note whose name is not its tag: when the project no longer has the tag and has the
    name, the name replaces the tag in the tags, in the operands of the calls and in the note.
    In any other case nothing changes and the case is reported; nothing is ever guessed.
    """
    present = {str(tag.get("name", "")).lower() for tag in structure.get("tags") or []}
    found: list[Reconciled] = []
    for note in list(data.get("tag_notes") or []):
        tag, name = note["tag"], note["name"]
        if _same(tag, name):
            continue
        has_tag, has_name = tag.lower() in present, name.lower() in present
        if has_tag and has_name:
            status = AMBIGUOUS
        elif has_tag:
            status = NOT_APPLIED
        elif not has_name:
            status = MISSING
        else:
            status = RENAMED
            rename_in_memory(data, tag, name)
        found.append(Reconciled(tag, name, status))
    return found


class TagNotesFlow:
    """One walk through the tags of a block: name and comment, tag by tag, then written."""

    def __init__(self, tools: Tools, ui: Ui, settings: Settings) -> None:
        self._tools = tools
        self._ui = ui
        self._settings = settings

    async def run(
        self, target: BlockTarget, block_name: str, kept: ProjectMemory
    ) -> TagNotesOutcome:
        """Ask for each tag, keep what was agreed in ``kept`` and offer to write it.

        ``block_name`` is what the model read in the message; an empty or unknown one means the
        only block the memory has calls of, or the one the engineer chooses. Nothing is written
        to the project before the engineer confirms.
        """
        ui, platform = self._ui, target.platform
        main = MAIN_TARGET[platform]
        block = self._block(block_name, kept, main)
        if block is None:
            return TagNotesOutcome(CANCELLED)
        walked = connections(kept.calls, block) if block else []
        if not walked:
            if block:
                ui.say(messages.TAG_NOTES_NO_CALLS.format(block=block, target=main))
            else:
                ui.say(messages.TAG_NOTES_NO_CALLS_ANY.format(target=main))
            return TagNotesOutcome(NOTHING_TO_LABEL, block)

        outcome = TagNotesOutcome(AGREED, block)
        project_tags = [*kept.tags.get("inputs", []), *kept.tags.get("outputs", [])]
        chosen = self._select(walked, block, kept, project_tags)
        if chosen is None:
            ui.say(messages.TAG_NOTES_CANCELLED)
            return TagNotesOutcome(CANCELLED, block)
        for connection in chosen:
            ui.say(self._help(connection, kept, main))
            try:
                note = self._agree(connection, kept, project_tags)
            except _Skipped:
                continue
            except _Cancelled:
                outcome.status = CANCELLED
                ui.say(messages.TAG_NOTES_CANCELLED)
                break
            if note is not None:
                outcome.notes.append(note)

        if not outcome.notes:
            ui.say(messages.TAG_NOTES_NONE)
            return outcome
        ui.show(
            Table(
                title=messages.TAG_NOTES_TITLE.format(block=block),
                columns=messages.TAG_NOTES_COLUMNS,
                rows=tuple(
                    (
                        note["tag"],
                        "" if _same(note["name"], note["tag"]) else note["name"],
                        note["comment"],
                        self._connected(note),
                    )
                    for note in outcome.notes
                ),
            )
        )
        changes = self._changes(outcome.notes)
        if not changes:
            return outcome
        if not self._wants_written():
            ui.say(messages.TAG_NOTES_MANUAL[platform])
            return outcome
        outcome.status = await self._write(target, changes, kept)
        return outcome

    # ------------------------------------------------------------------ the signals

    def _select(
        self,
        walked: list[Connection],
        block: str,
        kept: ProjectMemory,
        project_tags: list[str],
    ) -> list[Connection] | None:
        """The signals the engineer wants to name: all of them, some, or None to cancel.

        They are listed with their number, their pin and the name their use gives them; the
        answer is empty for all, or numbers and ranges («1, 3-5»).
        """
        ui = self._ui
        taken = {tag.lower() for tag in project_tags}
        taken |= {note["name"].lower() for note in kept.tag_notes}
        rows = []
        for number, connection in enumerate(walked, start=1):
            earlier = next(
                (note for note in kept.tag_notes if _same(note["tag"], connection.tag)), None
            )
            proposed = (
                earlier["name"]
                if earlier
                else suggest_name(connection.instance, connection.parameter, taken)
            )
            if proposed:
                taken.add(proposed.lower())
            rows.append(
                (
                    str(number),
                    connection.tag,
                    self._connected(
                        {
                            "instance": "" if connection.deduced else connection.instance,
                            "parameter": connection.parameter,
                            "block": connection.block,
                        }
                    ),
                    "" if _same(proposed, connection.tag) else proposed,
                )
            )
        ui.show(
            Table(
                title=messages.TAG_SELECT_TITLE.format(block=block),
                columns=messages.TAG_SELECT_COLUMNS,
                rows=tuple(rows),
            )
        )
        while True:
            answer = " ".join(ui.ask(messages.ASK_TAG_SELECTION).split())
            if answer.lower() == messages.TAG_CANCEL_WORD:
                return None
            if not answer:
                return walked
            numbers = _numbers(answer, len(walked))
            if numbers:
                return [walked[number - 1] for number in numbers]
            ui.say(messages.TAG_SELECTION_INVALID.format(answer=answer, count=len(walked)))

    def _wants_written(self) -> bool:
        """Whether the engineer wants the project written: only an explicit answer counts.

        An empty answer is asked again, so that an Enter left over from the walk never decides.
        """
        choice = Choice(
            title=messages.TAG_WRITE_TITLE,
            options=((1, messages.TAG_WRITE_YES), (2, messages.TAG_WRITE_NO)),
            question=messages.TAG_CONFIRM_WRITE,
        )
        for _ in range(WRITE_ATTEMPTS):
            answer = self._ui.choose(choice)
            if isinstance(answer, int):
                return answer == 1
        self._ui.say(messages.TAG_WRITE_NOT_ANSWERED)
        return False

    # ------------------------------------------------------------------ the project

    @staticmethod
    def _changes(notes: list[dict[str, Any]]) -> list[dict[str, str]]:
        """What ``update_tags`` is asked for: only the tags whose name or comment changes."""
        changes = []
        for note in notes:
            change = {"name": note["tag"]}
            if not _same(note["name"], note["tag"]):
                change["new_name"] = note["name"]
            if note["comment"]:
                change["comment"] = note["comment"]
            if len(change) > 1:
                changes.append(change)
        return changes

    async def _write(
        self, target: BlockTarget, changes: list[dict[str, str]], kept: ProjectMemory
    ) -> str:
        """Write the names and comments; the memory follows what the platform really did."""
        ui, platform = self._ui, target.platform
        written = await self._tools.call(
            platform,
            "update_tags",
            {"platform": platform, "project_path": target.project_path, "tags": changes},
        )
        self._say_errors(written.get("errors", []))
        updated = written.get("updated", [])
        for tag in updated:
            if tag.get("renamed"):
                rename_in_memory(kept.data, tag["name"], tag["new_name"])
                target.input_tags = _renamed(target.input_tags, tag["name"], tag["new_name"])
                target.output_tags = _renamed(target.output_tags, tag["name"], tag["new_name"])
        target.used_tags = kept.used_operands()
        manual = written.get("not_updated", [])
        if manual:
            # What the platform cannot write is given to the engineer, never left out.
            ui.show(
                Table(
                    title=messages.TAG_NOT_WRITTEN_TITLE,
                    columns=messages.NOT_CREATED_COLUMNS,
                    rows=tuple((item["name"], item["manual_instruction"]) for item in manual),
                )
            )
        if not updated:
            ui.say(messages.TAG_NOTES_NOT_WRITTEN)
            return NOT_WRITTEN
        ui.say(
            messages.TAG_NOTES_WRITTEN.format(
                renamed=sum(1 for tag in updated if tag.get("renamed")),
                commented=sum(1 for tag in updated if tag.get("commented")),
            )
        )
        # A renamed tag leaves the blocks that use it to be compiled again.
        ui.say(theme.status_line("compiling", messages.COMPILING, color=self._settings.color))
        compiled = await self._tools.call(
            platform, "compile_project", {"project_path": target.project_path}
        )
        if not compiled.get("success"):
            ui.say(messages.TAG_NOTES_NOT_COMPILED)
            self._say_errors(compiled.get("errors", []))
            return NOT_COMPILED
        ui.say(messages.TAG_NOTES_COMPILED.format(path=target.project_path))
        return WRITTEN

    def _say_errors(self, errors: list[dict[str, Any]]) -> None:
        if errors:
            self._ui.show(tables.error_table(errors, self._settings.color))

    # ------------------------------------------------------------------ the block

    def _block(self, requested: str, kept: ProjectMemory, main: str) -> str | None:
        """The block whose tags are walked; "" when no block has calls; None when cancelled."""
        called: list[str] = []
        for call in kept.calls:
            name = call.get("block", "")
            if name and not any(_same(name, known) for known in called):
                called.append(name)
        if requested:
            match = next((name for name in called if _same(name, requested)), None)
            if match is not None:
                return match
            known = next(
                (item["name"] for item in kept.blocks if _same(item["name"], requested)), None
            )
            if known is not None:
                # A block of the project that is not called: there is nothing to walk.
                return known
        if len(called) <= 1:
            return called[0] if called else ""
        answer = self._ui.choose(
            Choice(
                title=messages.TAG_NOTES_CHOOSE_BLOCK.format(count=len(called), target=main),
                options=tuple(enumerate(called, start=1)),
                question=messages.ASK_TAG_NOTES_BLOCK,
            )
        )
        if not isinstance(answer, int):
            self._ui.say(messages.TAG_NOTES_CANCELLED)
            return None
        return called[answer - 1]

    # ------------------------------------------------------------------ one tag

    @staticmethod
    def _help(connection: Connection, kept: ProjectMemory, main: str) -> str:
        if connection.deduced or not connection.parameter:
            return messages.TAG_HELP_DEDUCED.format(
                tag=connection.tag,
                block=connection.block,
                target=connection.target_block or main,
            )
        lowered = connection.tag.lower()
        if lowered in {tag.lower() for tag in kept.tags.get("inputs", [])}:
            direction = messages.TAG_DIRECTION_INPUT
        elif lowered in {tag.lower() for tag in kept.tags.get("outputs", [])}:
            direction = messages.TAG_DIRECTION_OUTPUT
        else:
            direction = messages.TAG_DIRECTION_UNKNOWN
        return messages.TAG_HELP.format(
            tag=connection.tag,
            instance=connection.instance,
            parameter=connection.parameter,
            direction=direction,
            block=connection.block,
        )

    def _agree(
        self, connection: Connection, kept: ProjectMemory, project_tags: list[str]
    ) -> dict[str, Any] | None:
        """The note of one tag: the new one, the earlier one that stands, or None for no note."""
        ui, tag = self._ui, connection.tag
        earlier = next((note for note in kept.tag_notes if _same(note["tag"], tag)), None)
        taken = {known.lower() for known in project_tags if not _same(known, tag)}
        taken |= {note["name"].lower() for note in kept.tag_notes if not _same(note["tag"], tag)}
        if earlier:
            ui.say(self._values(messages.TAG_NOTE_EARLIER, earlier["name"], earlier["comment"]))
            current = earlier["name"]
        else:
            # The name the use of the signal gives it; the tag keeps its own when there is none.
            current = suggest_name(connection.instance, connection.parameter, taken) or tag

        if _same(current, tag):
            prompt = messages.ASK_TAG_NAME.format(tag=tag)
        else:
            prompt = messages.ASK_TAG_NAME_SUGGESTED.format(name=current, tag=tag)
        while True:
            name = self._answer(prompt) or current
            if not NAME_PATTERN.match(name):
                ui.say(messages.TAG_NAME_INVALID.format(name=name))
            elif name.lower() in taken:
                ui.say(messages.TAG_NAME_IN_USE.format(name=name))
            else:
                break
        comment = self._answer(messages.ASK_TAG_COMMENT)

        if earlier is None:
            if _same(name, tag) and not comment:
                return None  # nothing was agreed for this tag
        elif (name, comment) == (earlier["name"], earlier["comment"]):
            return earlier
        else:
            ui.say(self._values(messages.TAG_NOTE_NEW, name, comment))
            if not ui.confirm(messages.TAG_CONFIRM_REPLACE):
                ui.say(messages.TAG_NOTE_KEPT.format(tag=tag))
                return earlier
        return kept.record_tag_note(
            tag, name, comment, connection.block, connection.instance, connection.parameter
        )

    def _answer(self, prompt: str) -> str:
        """One answer of the engineer on one line; the words that skip or cancel are raised."""
        text = " ".join(self._ui.ask(prompt).split())
        if text.lower() == messages.TAG_SKIP_WORD:
            raise _Skipped
        if text.lower() == messages.TAG_CANCEL_WORD:
            raise _Cancelled
        return text

    @staticmethod
    def _values(template: str, name: str, comment: str) -> str:
        return template.format(name=name, comment=comment or messages.TAG_NO_COMMENT)

    @staticmethod
    def _connected(note: dict[str, Any]) -> str:
        if note.get("instance") and note.get("parameter"):
            return messages.TAG_CONNECTED.format(
                instance=note["instance"], parameter=note["parameter"]
            )
        return messages.TAG_CONNECTED_DEDUCED.format(block=note.get("block", ""))
