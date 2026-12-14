"""What a request of the console asks for, and the project it is about.

The model reads the sentence of the engineer and says which of seven things it is: a new project,
a new block, a call to a block that exists, the names and comments of the tags of a block, a
read, an edit or a conversation; only for a
conversation it also writes the answer. Code checks that classification, and keeps deciding
everything with a single right answer: which project the request is about and what is shown of
it.

The evaluation harness does not come through here: it drives the flows of the core directly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from plc_agent import messages
from plc_agent.core import ModelError

INTENTS = (
    "create_project",
    "create_block",
    "call_block",
    "label_tags",
    "read",
    "edit",
    "chat",
)
CHAT = "chat"
CALL_BLOCK = "call_block"
LABEL_TAGS = "label_tags"
# The intents whose ``block`` is kept.
BLOCK_INTENTS = ("create_block", CALL_BLOCK, LABEL_TAGS)
# Exchanges of the session the model gets with each request, the oldest first.
HISTORY_LIMIT = 6
# What the model answers in ``block`` when the message asks for the pending blocks without
# saying which one.
UNSPECIFIED_BLOCK = "unspecified"
# The folder the console gives to each request: date, time and number of the request.
_REQUEST_FOLDER = re.compile(r"^\d{8}-\d{6}-\d{2}$")
_PROJECT_SUFFIXES = {".ap20": "tia", ".acd": "logix"}


class Router(Protocol):
    """What the console needs from the language model besides the ``Model`` of the core."""

    def route(self, request: dict[str, Any]) -> dict[str, Any]:
        """Classify one message: intent (one of INTENTS), answer, block and equipment.

        ``request`` carries ``message`` (the engineer's text), ``project`` (the platform and
        the path of the project of the session, or None), ``history`` (the last exchanges) and,
        when something is known about the project, ``memory`` (its summary).
        """
        ...

    def interpret_detailed(
        self, text: str, previous: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """``Model.interpret`` with what the engineer checks before accepting.

        Besides ``io_request`` and ``missing``: ``signal_list`` (kind and name of each signal
        that was understood), ``blocks`` (the logic the text describes) and ``confirm``.
        """
        ...


@dataclass(frozen=True)
class Route:
    """A classification code has checked; ``answer`` is only kept for a conversation."""

    intent: str
    answer: str = ""
    # For a new block: the pending block the message asks for, UNSPECIFIED_BLOCK or nothing.
    # Code checks it against the pending blocks of the memory before using it.
    # For a call to a block that exists: the name of that block, checked against the project.
    # For the names and comments of tags: the block whose calls they are wired to.
    block: str = ""
    # For a call to a block that exists: the pieces of equipment, one call each, in the order
    # of the message. Empty means one piece of equipment without a name.
    equipment: tuple[str, ...] = ()


def route_request(
    model: Router,
    text: str,
    project: dict[str, str] | None,
    history: list[dict[str, str]],
    memory: dict[str, Any] | None = None,
) -> Route:
    """Ask the model what the message asks for; an intent outside the list is an error."""
    request: dict[str, Any] = {
        "message": text,
        "project": project,
        "history": history[-HISTORY_LIMIT:],
    }
    if memory is not None:
        request["memory"] = memory
    answer = model.route(request)
    intent = answer.get("intent")
    if intent not in INTENTS:
        detail = messages.ROUTE_UNKNOWN_INTENT.format(intent=intent)
        raise ModelError(messages.MODEL_FAILED.format(detail=detail))
    # What the model may have written about a project is never shown: reading is done by code.
    said = str(answer.get("answer") or "").strip() if intent == CHAT else ""
    block = str(answer.get("block") or "").strip() if intent in BLOCK_INTENTS else ""
    equipment: tuple[str, ...] = ()
    listed = answer.get("equipment")
    if intent == CALL_BLOCK and isinstance(listed, list):
        equipment = tuple(str(item).strip() for item in listed if str(item).strip())
    return Route(intent=intent, answer=said, block=block, equipment=equipment)


def latest_project(work_dir: Path) -> tuple[str, str] | None:
    """The platform and the path of the last project the console left in its work folder.

    The newest request folder that holds a project wins; inside it, the project written last
    (the last iteration of a correction loop).
    """
    if not work_dir.is_dir():
        return None
    folders = sorted(
        (
            folder
            for folder in work_dir.iterdir()
            if folder.is_dir() and _REQUEST_FOLDER.match(folder.name)
        ),
        key=lambda folder: folder.name,
        reverse=True,
    )
    for folder in folders:
        projects = [
            path
            for path in folder.rglob("*")
            if path.suffix.lower() in _PROJECT_SUFFIXES and path.is_file()
        ]
        if projects:
            newest = max(projects, key=lambda path: path.stat().st_mtime)
            return _PROJECT_SUFFIXES[newest.suffix.lower()], str(newest)
    return None
