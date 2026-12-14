"""Memory of a project: a JSON file next to it with what was agreed and done.

The file is ``<project name>.plc-agent.json`` in the folder of the ``.ap20`` or the ``.ACD``.
Only the agent reads and writes it: the MCP servers do not know it and it is not part of the
contract of ``schemas/``. While there is no project the memory lives in RAM; it reaches the disk
when the project exists.

The memory informs the model (a short message is understood against it); it never decides
anything with a single right answer. The evaluation harness does not use it.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from plc_agent import __version__, messages

FORMAT_VERSION = 1
FILE_SUFFIX = ".plc-agent.json"
# Exchanges kept in the file, the oldest first ([memory] exchanges of plc-agent.toml).
DEFAULT_EXCHANGES = 20


def memory_file(project_path: str | Path) -> Path:
    """The memory file of a project: next to it and named after it."""
    path = Path(project_path)
    return path.with_name(path.stem + FILE_SUFFIX)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _empty() -> dict[str, Any]:
    now = _now()
    return {
        "format_version": FORMAT_VERSION,
        "agent_version": __version__,
        "project": {"platform": "", "name": "", "path": "", "origin_path": None},
        "created_at": now,
        "updated_at": now,
        "description": "",
        "io_request": {},
        "tags": {"inputs": [], "outputs": []},
        "blocks": [],
        "calls": [],
        "tag_notes": [],
        "pending": [],
        "exchanges": [],
    }


@dataclass
class ProjectMemory:
    """What the agent keeps about one project."""

    exchange_limit: int = DEFAULT_EXCHANGES
    data: dict[str, Any] = field(default_factory=_empty)
    # The file; None while the memory has no project (RAM only).
    path: Path | None = None

    # ------------------------------------------------------------------ content

    @property
    def description(self) -> str:
        """The request the engineer described the project with."""
        return self.data["description"]

    @description.setter
    def description(self, text: str) -> None:
        self.data["description"] = text

    @property
    def io_request(self) -> dict[str, Any]:
        return self.data["io_request"]

    @io_request.setter
    def io_request(self, request: dict[str, Any] | None) -> None:
        self.data["io_request"] = dict(request or {})

    @property
    def tags(self) -> dict[str, list[str]]:
        """The digital tags a call can be wired to: ``inputs`` and ``outputs``."""
        return self.data["tags"]

    @tags.setter
    def tags(self, tags: dict[str, list[str]]) -> None:
        self.data["tags"] = {
            "inputs": list(tags.get("inputs", [])),
            "outputs": list(tags.get("outputs", [])),
        }

    @property
    def pending(self) -> list[str]:
        """Blocks the engineer described that were not created yet."""
        return self.data["pending"]

    @pending.setter
    def pending(self, names: Iterable[str]) -> None:
        self.data["pending"] = list(names)

    @property
    def blocks(self) -> list[dict[str, Any]]:
        return self.data["blocks"]

    @property
    def calls(self) -> list[dict[str, Any]]:
        """The calls the agent added or found in the main block, the oldest first."""
        return self.data.get("calls", [])

    @property
    def calls_recorded(self) -> bool:
        """Whether the memory keeps the calls; one written before 0.32.0 does not."""
        return "calls" in self.data

    def mark_calls_recorded(self) -> None:
        """From now on the calls of the project are the ones this memory holds."""
        self.data.setdefault("calls", [])

    def used_operands(self) -> list[str]:
        """The operands the calls are wired to, in the order they were recorded."""
        return [
            argument["operand"] for call in self.calls for argument in call.get("arguments", [])
        ]

    @property
    def tag_notes(self) -> list[dict[str, Any]]:
        """The name and the comment agreed for a tag wired to a call, one note per tag."""
        return self.data.setdefault("tag_notes", [])

    @property
    def exchanges(self) -> list[dict[str, Any]]:
        return self.data["exchanges"]

    @property
    def project_path(self) -> str:
        return self.data["project"]["path"]

    @property
    def project_name(self) -> str:
        return self.data["project"]["name"]

    @property
    def origin_path(self) -> str | None:
        """The project of the engineer this one is a copy of, or None."""
        return self.data["project"]["origin_path"]

    # ------------------------------------------------------------------ changes

    def bind(self, platform: str, project_path: str, origin_path: str | None = None) -> None:
        """Tie the memory to a project: from now on it is saved next to it."""
        self.data["project"] = {
            "platform": platform,
            "name": Path(project_path).stem,
            "path": project_path,
            "origin_path": origin_path,
        }
        self.path = memory_file(project_path)

    def record_exchange(self, engineer: str, intent: str, result: str) -> None:
        """One request: what the engineer wrote, what it asked for and how it really ended."""
        self.exchanges.append(
            {"at": _now(), "engineer": engineer, "intent": intent, "result": result}
        )
        del self.exchanges[: -max(1, self.exchange_limit)]

    def record_block(self, name: str, description: str, action: str) -> None:
        """A block that was created or edited; a block is listed once, with its last action."""
        self.data["blocks"] = [block for block in self.blocks if block["name"] != name]
        self.blocks.append(
            {"name": name, "description": description, "action": action, "at": _now()}
        )

    def record_call(
        self,
        block: str,
        instance: str,
        target_block: str,
        arguments: list[dict[str, str]],
        deduced: bool = False,
    ) -> None:
        """A call in the main block: what was passed to ``add_block_call``.

        ``deduced`` marks a call the agent did not add: it was read from the text of the main
        block, so only its operands are known.
        """
        call: dict[str, Any] = {
            "block": block,
            "instance": instance,
            "target_block": target_block,
            "arguments": [dict(argument) for argument in arguments],
            "at": _now(),
        }
        if deduced:
            call["deduced"] = True
        self.data.setdefault("calls", []).append(call)

    def record_tag_note(
        self, tag: str, name: str, comment: str, block: str, instance: str, parameter: str
    ) -> dict[str, Any]:
        """What was agreed for a tag: its name and its comment; a tag has one note, the last.

        Nothing is written to the project: the engineer applies it by hand.
        """
        note = {
            "tag": tag,
            "name": name,
            "comment": comment,
            "block": block,
            "instance": instance,
            "parameter": parameter,
            "at": _now(),
        }
        notes = self.tag_notes
        for position, earlier in enumerate(notes):
            if earlier["tag"].lower() == tag.lower():
                notes[position] = note
                return note
        notes.append(note)
        return note

    def summary(self, draft: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """What the model is told to understand a short message; None when nothing is known.

        ``draft`` is the request of a new project that was understood and not created yet.
        """
        if not (self.description or self.blocks or self.pending or draft):
            return None
        told: dict[str, Any] = {
            "description": self.description,
            "blocks": [
                {"name": block["name"], "description": block["description"]}
                for block in self.blocks
            ],
            "pending": list(self.pending),
        }
        if draft:
            told["draft"] = draft
        return told

    # ------------------------------------------------------------------ file

    def save(self, secrets: Iterable[str] = ()) -> None:
        """Write the file, whole or not at all; ``OSError`` when the folder cannot be written.

        A value of ``secrets`` that the engineer typed never reaches the file. Without a project
        there is nothing to write to.
        """
        if self.path is None:
            return
        self.data["updated_at"] = _now()
        self.data["agent_version"] = __version__
        text = json.dumps(self.data, ensure_ascii=False, indent=2)
        for secret in secrets:
            if not secret:
                continue
            # As it is, and as JSON writes it (quotes and backslashes escaped).
            for form in {secret, json.dumps(secret, ensure_ascii=False)[1:-1]}:
                text = text.replace(form, messages.MEMORY_REDACTED)
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_text(text + "\n", encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise


def load(
    project_path: str, exchange_limit: int = DEFAULT_EXCHANGES
) -> tuple[ProjectMemory | None, Path | None]:
    """The memory of a project.

    Returns the memory and None; or None and None when the project has no file; or None and the
    name the file was kept under when it is not valid JSON, not a memory or of a format version
    this agent does not know.
    """
    file = memory_file(project_path)
    if not file.is_file():
        return None, None
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except OSError, ValueError:
        data = None
    if not isinstance(data, dict) or data.get("format_version") != FORMAT_VERSION:
        return None, _set_aside(file)
    merged = _empty()
    merged.update(data)
    if "calls" not in data:
        # Written before the calls were kept: they are read from the project when needed.
        del merged["calls"]
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    merged["project"] = {**_empty()["project"], **project}
    return ProjectMemory(exchange_limit=exchange_limit, data=merged, path=file), None


def _set_aside(file: Path) -> Path:
    """Keep a file that cannot be used under another name, never over an earlier one."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = file.name.removesuffix(".json")
    kept = file.with_name(f"{base}.invalido-{stamp}.json")
    number = 1
    while kept.exists():
        number += 1
        kept = file.with_name(f"{base}.invalido-{stamp}-{number}.json")
    os.replace(file, kept)
    return kept


def carry(origin_path: str, copy_path: str) -> None:
    """Take the memory of a project to its copy, unless the copy already has one.

    The copy of a TIA Portal project is its whole folder and may bring the file; the copy of a
    Studio 5000 project is the ``.ACD`` alone.
    """
    source, target = memory_file(origin_path), memory_file(copy_path)
    if source.is_file() and not target.exists() and target.parent.is_dir():
        shutil.copyfile(source, target)
