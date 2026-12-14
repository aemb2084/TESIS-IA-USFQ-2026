"""Console of the agent: one conversation with the engineer about one project.

Everything the engineer reads comes from the message catalog and the style module, except the
answer to a general question, which the model writes. The core is the same one the evaluation
harness drives; this file reads lines, asks the model what each one asks for and runs the flow.

A session works on a single project: the one it creates, or the first one it opens. What was
agreed and done is kept in the memory of the project (``plc_agent.memory``), a file next to it,
and the console builds from it what the model needs to understand a short message.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol, cast

from plc_agent import __version__, calls, memory, messages, projects, router, tag_notes
from plc_agent import config as agent_config
from plc_agent.c2 import ReadFlow
from plc_agent.c4 import EditFlow
from plc_agent.c5 import MAIN_TARGET, BlockTarget, C5Flow
from plc_agent.console import tables, theme
from plc_agent.console.views import Choice, Markdown, Panel, View
from plc_agent.core import DOMAIN, C1Flow, Model, ModelError, Settings, ToolError, Tools
from plc_agent.model import API_KEY, OPEN_API_KEY, AnthropicModel
from plc_agent.tools import TIA_PASSWORD, McpToolBox, default_servers

EXIT_WORDS = ("salir", "exit", "quit")
# Secrets by the name of their environment variable: none of them may reach the memory file.
SECRET_NAMES = (API_KEY, "ANTHROPIC_AUTH_TOKEN", OPEN_API_KEY, TIA_PASSWORD)

# A project file named in the request: a drive (or a leading "/" on POSIX, never one inside a
# word), a path and the extension of a project.
_PROJECT_PATH = re.compile(
    r'((?:[A-Za-z]:[\\/]|(?<![^\s"\'(])/)[^"<>|?*\r\n]*?\.(?:ap\d{2}|acd))(?![A-Za-z0-9])',
    re.IGNORECASE,
)
_PROJECT_FILE = re.compile(r"\.(?:ap\d{2}|acd)$", re.IGNORECASE)

# How a request that ran no flow ended, as the memory keeps it.
ANSWERED = "answered"
CANCELLED = "cancelled"
REJECTED = "rejected"
NOT_OPENED = "not_opened"
SHOWN = "shown"
NOT_READ = "not_read"
FAILED = "error"


def _platform_of(path: str) -> str:
    return "logix" if path.lower().endswith(".acd") else "tia"


def existing_project(text: str) -> tuple[str, str] | None:
    """The platform and the path of an existing project named in the request, or None."""
    found = _PROJECT_PATH.search(text)
    if found is None:
        return None
    path = found.group(1)
    return _platform_of(path), path


class ConsoleModel(Model, router.Router, Protocol):
    """The model of the console: the one of the core, which also routes the requests."""


class ConsoleUi:
    """``Ui`` of the core over two functions: read a line and write a line.

    With a painter (an interactive terminal) the views are drawn with rich; without one they
    are written as their plain text, which is what a redirected output and ``NO_COLOR`` get.
    """

    def __init__(
        self,
        read: Callable[[str], str],
        write: Callable[[str], None],
        painter: theme.Painter | None = None,
        clock: Callable[[], float] = time.monotonic,
        color: bool | None = None,
    ) -> None:
        self._read = read
        self._write = write
        self._painter = painter
        self._clock = clock
        self._color = color

    def say(self, text: str) -> None:
        self._write(text)

    def confirm(self, question: str) -> bool:
        answer = self._read(question + messages.YES_NO_SUFFIX).strip().lower()
        return answer in messages.YES_ANSWERS

    def ask(self, prompt: str) -> str:
        return self._read(prompt + theme.PROMPT_SEPARATOR + theme.PROMPT)

    def show(self, view: View) -> None:
        if self._painter is not None:
            self._painter.show(view)
            return
        for line in view.as_lines():
            self._write(line)

    def show_choice(self, choice: Choice) -> None:
        if self._painter is not None:
            self._painter.show_choice(choice)
            return
        for line in choice.as_lines():
            self._write(line)

    def choose(self, choice: Choice) -> int | str | None:
        self.show_choice(choice)
        return choice.parse(self.ask(choice.question))

    @contextmanager
    def activity(self, state: str | None, done: str, running: str = "") -> Iterator[None]:
        """The progress of an operation; at its end, its duration on the line of its state.

        In a terminal an indicator shows the elapsed seconds while it runs. Without a state
        (the model) only the indicator is shown. An operation that fails says nothing here.
        """
        start = self._clock()
        if self._painter is None:
            yield
        else:
            with self._painter.activity(state, running or done, self._clock):
                yield
        if state is not None:
            seconds = self._clock() - start
            text = messages.ACTIVITY_DONE.format(text=done, seconds=seconds)
            self.say(theme.status_line(state, text, color=self._color))


class _TimedModel:
    """The model of the console, with the progress indicator while it answers.

    Only the indicator: what is asked and what is answered do not change.
    """

    def __init__(self, model: ConsoleModel, ui: ConsoleUi) -> None:
        self._model = model
        self._ui = ui

    def __getattr__(self, name: str) -> Any:
        attribute = getattr(self._model, name)
        if not callable(attribute):
            return attribute

        def timed(*args: Any, **kwargs: Any) -> Any:
            with self._ui.activity(None, messages.ACTIVITY_MODEL):
                return attribute(*args, **kwargs)

        return timed


@dataclass
class _Session:
    """What the console remembers between the requests of one session."""

    # The memory of the project; in RAM until the session has a project.
    memory: memory.ProjectMemory
    # The one project of the session: the one it created and compiled, or the first it opened.
    project: BlockTarget | None = None
    # Copies of TIA Portal already compiled: a second request does not compile again.
    compiled_copies: set[str] = field(default_factory=set)
    # The exchanges of the session, for the model to understand a short message.
    history: list[dict[str, str]] = field(default_factory=list)
    # A new project that was understood and not created (the engineer cancelled): the next
    # request for a project is a correction of it. With it, the blocks its text described.
    draft: dict[str, Any] | None = None
    draft_blocks: list[str] = field(default_factory=list)
    # The request being attended: what it asks for and how it ended, for the memory.
    intent: str = ""
    result: str = FAILED

    def project_facts(self) -> dict[str, str] | None:
        """What the model is told about the project: that there is one and where it is."""
        if self.project is None:
            return None
        return {"platform": self.project.platform, "path": self.project.project_path}

    def remember(self, text: str, answer: str) -> None:
        self.history.append({"engineer": text, "agent": answer})
        del self.history[: -router.HISTORY_LIMIT]


@dataclass(frozen=True)
class _Console:
    """What every request of a session shares."""

    model: ConsoleModel
    ui: ConsoleUi
    session: _Session
    # The work folder of the console; each request gets a folder of its own inside it.
    work_dir: Path
    secrets: tuple[str, ...]
    color: bool | None
    # The model the console was configured with, for the header; never a key.
    model_name: str = ""

    def error(self, text: str) -> None:
        self.ui.say(theme.status_line("error", text, color=self.color))

    def errors(self, errors: list[dict[str, Any]]) -> None:
        if errors:
            self.ui.show(tables.error_table(errors, self.color))

    def header(self) -> None:
        """The header of the session: version, model, project and work folder; no secret."""
        project = self.session.project
        bound = (
            messages.SESSION_PROJECT_VALUE.format(
                name=Path(project.project_path).stem,
                platform=theme.PLATFORM_NAMES[project.platform],
            )
            if project is not None
            else messages.SESSION_NO_PROJECT
        )
        self.ui.show(
            Panel(
                title=messages.SESSION_TITLE,
                fields=(
                    (messages.SESSION_VERSION, __version__),
                    (messages.SESSION_MODEL, self.model_name or messages.SESSION_NO_MODEL),
                    (messages.SESSION_PROJECT, bound),
                    (messages.SESSION_WORK_DIR, str(self.work_dir)),
                ),
            )
        )

    def menu(self) -> Choice:
        """The numbered actions; the pending blocks only when the memory has some."""
        project = self.session.project
        title = messages.MENU_TITLE
        if project is not None:
            title = messages.MENU_TITLE_PROJECT.format(
                name=Path(project.project_path).stem,
                platform=theme.PLATFORM_NAMES[project.platform],
            )
        options = [(number, label) for number, (_, label) in MENU_ACTIONS.items()]
        pending = self.session.memory.pending
        if pending:
            options.append((PENDING_OPTION, messages.MENU_PENDING.format(count=len(pending))))
        options.append((EXIT_OPTION, messages.MENU_EXIT))
        return Choice(
            title=title,
            options=tuple(options),
            question=messages.ASK_REQUEST,
            allow_free_text=True,
        )


class _UsedPlatforms:
    """The ``Tools`` of one request: remembers which platform servers it called.

    A long operation (open, create, import, compile, simulate) shows its progress and, at its
    end, its duration.
    """

    def __init__(self, tools: Tools, ui: ConsoleUi | None = None) -> None:
        self._tools = tools
        self._ui = ui
        self.used: list[str] = []

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if server != DOMAIN and server not in self.used:
            self.used.append(server)
        activity = messages.ACTIVITIES.get(tool)
        if self._ui is None or activity is None:
            return await self._tools.call(server, tool, arguments)
        state, running, done = activity
        with self._ui.activity(state, done, running):
            return await self._tools.call(server, tool, arguments)


async def _release(platforms: list[str], tools: Tools, ui: ConsoleUi, settings: Settings) -> None:
    """Have every server a request used save and close its project.

    The engineering software does not open a project another session holds: without this the
    engineer could not open the result until the console ended. The next request opens the
    project again. A release that fails is said and never ends the session.
    """
    for platform in platforms:
        try:
            released = await tools.call(platform, "close_project", {"platform": platform})
        except ToolError as error:
            ui.say(theme.status_line("error", str(error), color=settings.color))
            continue
        if released.get("errors"):
            ui.show(tables.error_table(released["errors"], settings.color))
        if released.get("closed"):
            ui.say(
                messages.PROJECT_RELEASED.format(
                    platform=theme.PLATFORM_NAMES[platform], path=released.get("project_path")
                )
            )


# ---------------------------------------------------------------------- the memory


def _save_memory(console: _Console) -> None:
    """Write the memory next to the project; a failure is said and the session goes on."""
    kept = console.session.memory
    if kept.path is None:
        return
    existed = kept.path.is_file()
    try:
        kept.save(console.secrets)
    except OSError as error:
        detail = error.strerror or type(error).__name__
        console.error(messages.MEMORY_NOT_SAVED.format(path=kept.path, detail=detail))
        return
    if not existed:
        console.ui.say(messages.MEMORY_CREATED.format(path=kept.path))


def _close_request(console: _Console, text: str) -> None:
    """Record the request that just ended, with its real result, and save the memory."""
    session = console.session
    if not session.intent:
        return  # the model did not even say what the message asks for
    session.memory.record_exchange(text, session.intent, session.result)
    _save_memory(console)


def _block_context(session: _Session, target: BlockTarget, requested: str) -> dict[str, Any] | None:
    """What the model is told about the project when it writes a block; None when nothing is known.

    Without a context the request for the block is the one of the core alone, as in the
    evaluation harness.
    """
    known = session.memory.summary()
    if known is None:
        return None
    return {
        "project_description": known["description"],
        "tags": {"inputs": list(target.input_tags), "outputs": list(target.output_tags)},
        "blocks": known["blocks"],
        "pending": known["pending"],
        "requested": requested,
    }


# ---------------------------------------------------------------------- the project


def _normal(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _inside(path: str, folder: Path) -> bool:
    try:
        return Path(path).resolve().is_relative_to(folder.resolve())
    except OSError, ValueError:
        return False


def _is_own(path: str, work_dir: Path) -> bool:
    """A project the agent left in its work folder with its memory: it is opened in place."""
    return _inside(path, work_dir) and memory.memory_file(path).is_file()


def _named_folder(text: str) -> Path | None:
    """The folder a request is, when its whole text is the full path of one; None otherwise."""
    candidate = text.strip().strip('"').strip()
    if not candidate or not os.path.isabs(candidate):
        return None
    try:
        return Path(candidate) if Path(candidate).is_dir() else None
    except OSError:
        return None


def _refuse_second_project(console: _Console) -> None:
    session = console.session
    assert session.project is not None
    console.ui.say(
        messages.SESSION_BOUND.format(
            name=Path(session.project.project_path).stem, path=session.project.project_path
        )
    )
    session.result = REJECTED


def _project_in(console: _Console, folder: Path) -> tuple[str, str] | None:
    """The project of a folder the engineer named: platform and path; None after saying why.

    The only project of the folder is used and said. Among several the engineer chooses one by
    its number; no answer, or a number that is not in the list, chooses none.
    """
    ui = console.ui
    found = projects.find_projects(folder)
    if not found:
        ui.say(messages.FOLDER_WITHOUT_PROJECT.format(path=folder))
        return None
    if len(found) == 1:
        platform, path = found[0]
        ui.say(
            messages.PROJECT_FOUND_IN_FOLDER.format(
                path=path, platform=theme.PLATFORM_NAMES[platform]
            )
        )
        return platform, path
    labels = (
        messages.PROJECT_OPTION.format(
            name=Path(path).name, platform=theme.PLATFORM_NAMES[platform]
        )
        for platform, path in found
    )
    answer = ui.choose(
        Choice(
            title=messages.PROJECTS_IN_FOLDER.format(count=len(found), path=folder),
            options=tuple(enumerate(labels, start=1)),
            question=messages.ASK_PROJECT_CHOICE,
        )
    )
    if not isinstance(answer, int):
        ui.say(messages.PROJECT_NOT_CHOSEN)
        return None
    return found[answer - 1]


def _ask_location(console: _Console) -> tuple[str, str, bool] | None:
    """Ask the engineer where the project is: platform, path and whether it opens in place.

    The answer is the file of the project or the folder that holds it. An empty first answer
    offers the last project of the work folder. A path that cannot be used is said and asked
    again; an empty answer then cancels. None after saying why.
    """
    ui = console.ui
    prompt = messages.ASK_PROJECT_PATH
    while True:
        answer = ui.ask(prompt).strip().strip('"').strip()
        if not answer:
            if prompt is messages.ASK_PROJECT_PATH:
                found = router.latest_project(console.work_dir)
                if found is None:
                    ui.say(messages.NO_PROJECT_IN_WORK_FOLDER)
                    return None
                platform, path = found
                question = messages.USE_LAST_PROJECT.format(
                    path=path, platform=theme.PLATFORM_NAMES[platform]
                )
                if ui.confirm(question):
                    return platform, path, True
            ui.say(messages.NO_PROJECT_GIVEN)
            return None
        located: tuple[str, str] | None = None
        if Path(answer).is_dir():
            located = _project_in(console, Path(answer))
        elif not Path(answer).exists():
            ui.say(messages.PATH_NOT_FOUND.format(path=answer))
        elif not _PROJECT_FILE.search(answer):
            ui.say(messages.PATH_NOT_A_PROJECT.format(path=answer))
        else:
            located = _platform_of(answer), answer
        if located is not None:
            platform, path = located
            return platform, path, _is_own(path, console.work_dir)
        prompt = messages.ASK_PROJECT_PATH_AGAIN


async def _bind(
    console: _Console,
    tools: Tools,
    settings: Settings,
    platform: str,
    source: str,
    in_place: bool,
) -> BlockTarget | None:
    """Tie the session to a project and load its memory; None when it could not be opened.

    A project of the engineer is opened through a copy, in the folder of the request, and the
    original is never modified. A project the agent left in its work folder is opened where it
    is, so that its memory stays in one file.
    """
    session, ui = console.session, console.ui
    if in_place:
        path, origin = source, None
        ui.say(messages.OPENED_IN_PLACE.format(path=path))
    else:
        opened = await tools.call(
            platform,
            "open_project_copy",
            {"platform": platform, "source_path": source, "work_dir": str(settings.work_dir)},
        )
        if not opened.get("opened"):
            console.errors(opened.get("errors", []))
            session.result = NOT_OPENED
            return None
        path, origin = opened["project_path"], source
        ui.say(messages.EXISTING_COPY.format(path=path))
    try:
        if origin is not None:
            memory.carry(origin, path)
        loaded, damaged = memory.load(path, session.memory.exchange_limit)
    except OSError:
        loaded, damaged = None, None
    if damaged is not None:
        ui.say(messages.MEMORY_DAMAGED.format(kept=damaged.name))
    if loaded is not None:
        session.memory = loaded
        ui.say(messages.MEMORY_LOADED.format(path=loaded.path))
        # A copy opened again in place still knows which project it came from.
        origin = origin or loaded.origin_path
    session.memory.bind(platform, path, origin)
    tags = session.memory.tags
    # Only a project the agent created has tags it knows; any other is like a project of the
    # engineer: the agent never guesses which signal goes to which parameter.
    known = in_place and bool(tags["inputs"] or tags["outputs"])
    session.project = BlockTarget(
        platform=platform,
        project_path=path,
        input_tags=list(tags["inputs"]) if known else [],
        output_tags=list(tags["outputs"]) if known else [],
        existing=not known,
    )
    console.header()
    return session.project


async def _project_for(
    console: _Console, text: str, tools: Tools, settings: Settings
) -> BlockTarget | None:
    """The project a request is about; None when there is none, after saying why.

    The project of the session, once it has one: a request that names another is refused.
    Before that, the project the request names by the path of its file or of its folder or,
    without a path, the one the engineer gives when asked.
    """
    session = console.session
    named = existing_project(text)
    if session.project is not None:
        if named is None or _normal(named[1]) in {
            _normal(session.project.project_path),
            _normal(session.memory.origin_path or session.project.project_path),
        }:
            return session.project
        _refuse_second_project(console)
        return None
    if named is not None:
        platform, source = named
        return await _bind(
            console, tools, settings, platform, source, _is_own(source, console.work_dir)
        )
    folder = _named_folder(text)
    if folder is not None:
        # The engineer already wrote where the project is: it is not asked again.
        found = _project_in(console, folder)
        if found is None:
            session.result = CANCELLED
            return None
        platform, source = found
        return await _bind(
            console, tools, settings, platform, source, _is_own(source, console.work_dir)
        )
    located = _ask_location(console)
    if located is None:
        session.result = CANCELLED
        return None
    return await _bind(console, tools, settings, *located)


# ---------------------------------------------------------------------- the requests


async def run_console(
    model: ConsoleModel,
    tools: Tools,
    settings: Settings,
    read: Callable[[str], str] = input,
    write: Callable[[str], None] = print,
    secrets: Iterable[str] = (),
    memory_exchanges: int = memory.DEFAULT_EXCHANGES,
    painter: theme.Painter | None = None,
    model_name: str = "",
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Read requests until the engineer leaves.

    A numbered menu says what the agent can do. A number fixes what the request asks for and
    the console asks for its text; any other text goes to the model, which says what it asks
    for. A conversation is answered with what the model wrote. A new project runs the C1 flow;
    a new block, the C5 flow; a call to a block that exists, the call flow; the names and
    comments of the tags of a block, the walk of ``plc_agent.tag_notes``; a request to look at a
    project, the C2 flow; a request to change a block that exists, the C4 flow. The session
    works on one project: the one it creates or the first one it opens. ``secrets`` are values
    that must never be written to the memory of the project. ``painter`` draws the views in an
    interactive terminal.
    """
    ui = ConsoleUi(read, write, painter=painter, clock=clock, color=settings.color)
    session = _Session(memory=memory.ProjectMemory(exchange_limit=memory_exchanges))
    console = _Console(
        model=cast(ConsoleModel, _TimedModel(model, ui)),
        ui=ui,
        session=session,
        work_dir=settings.work_dir,
        secrets=tuple(secret for secret in secrets if secret),
        color=settings.color,
        model_name=model_name,
    )
    write(messages.WELCOME.format(version=__version__))
    console.header()
    request_number = 0
    while True:
        try:
            asked = _next_request(console)
        except EOFError:
            break
        if asked is None:
            break
        text, route = asked
        if not text:
            continue
        request_number += 1
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        run_settings = replace(
            settings, work_dir=settings.work_dir / f"{stamp}-{request_number:02d}"
        )
        request_tools = _UsedPlatforms(tools, ui)
        session.intent, session.result = "", FAILED
        ended = False
        try:
            await _attend(console, text, request_tools, run_settings, route)
        except (ToolError, ModelError) as error:
            console.error(str(error))
        except EOFError:
            ended = True
        _close_request(console, text)
        await _release(request_tools.used, tools, ui, settings)
        if ended:
            break
    write(messages.GOODBYE)


# The actions of the menu by number: what the request asks for and its label.
MENU_ACTIONS = {
    1: ("create_project", messages.MENU_CREATE_PROJECT),
    2: ("read", messages.MENU_READ),
    3: ("create_block", messages.MENU_CREATE_BLOCK),
    4: ("edit", messages.MENU_EDIT),
}
PENDING_OPTION = 5
EXIT_OPTION = 0


def _next_request(console: _Console) -> tuple[str, router.Route | None] | None:
    """Show the menu and read the next request; None when the engineer leaves.

    Free text comes back without a route (the model classifies it). A number comes back with
    the route it fixes and the text the console asked for; an empty text means nothing to do.
    A number that is not in the menu is said and nothing is asked of the model.
    """
    ui = console.ui
    menu = console.menu()
    ui.show_choice(menu)
    text = ui.ask(menu.question).strip()
    if text.lower() in EXIT_WORDS:
        return None
    chosen = menu.parse(text)
    if chosen is None:
        ui.say(messages.MENU_NO_OPTION.format(option=text))
        return "", None
    if isinstance(chosen, str):
        return chosen, None
    if chosen == EXIT_OPTION:
        return None
    if chosen == PENDING_OPTION:
        name = _pending_block(console, router.Route("create_block", block=router.UNSPECIFIED_BLOCK))
        if not name:
            return "", None
        return messages.MENU_PENDING_REQUEST.format(name=name), router.Route(
            "create_block", block=name
        )
    intent = MENU_ACTIONS[chosen][0]
    described = ui.ask(messages.MENU_ASK[intent]).strip()
    if not described:
        # Reading needs no text: without one, the structure of the project is shown.
        return (messages.MENU_READ, router.Route(intent)) if intent == "read" else ("", None)
    return described, router.Route(intent)


async def _attend(
    console: _Console,
    text: str,
    tools: Tools,
    settings: Settings,
    route: router.Route | None = None,
) -> None:
    """One request: what it asks for (the menu or the model) and its flow (``settings`` of it)."""
    session, ui, model = console.session, console.ui, console.model
    if route is None:
        route = router.route_request(
            model,
            text,
            session.project_facts(),
            session.history,
            session.memory.summary(draft=session.draft),
        )
    session.intent = route.intent
    if route.intent == router.CHAT:
        answer = route.answer or messages.CHAT_EMPTY
        # Drawn as Markdown in a terminal; the session keeps the text the model wrote.
        ui.show(Markdown(answer))
        session.remember(text, answer)
        session.result = ANSWERED
        return
    session.remember(text, messages.HISTORY_FLOWS[route.intent])
    if route.intent == "create_project":
        await _new_project(console, text, tools, settings)
        return
    target = await _project_for(console, text, tools, settings)
    if target is None:
        return
    if route.intent == "read":
        reading = ReadFlow(tools, ui, settings, session.compiled_copies)
        # A text that is only the folder of the project names no block: its structure is read.
        shown = await reading.run("" if _named_folder(text) else text, target)
        session.result = SHOWN if shown else NOT_READ
        if reading.structure is not None:
            _reconcile_tags(console, target, reading.structure)
    elif route.intent == router.LABEL_TAGS:
        await _resolve_calls(console, target, tools)
        flow = tag_notes.TagNotesFlow(tools, ui, settings)
        labelled = await flow.run(target, route.block, session.memory)
        session.result = labelled.status
    elif route.intent == router.CALL_BLOCK:
        await _call_block(console, text, route, target, tools, settings)
    elif route.intent == "edit":
        known = [block["name"] for block in session.memory.blocks]
        if calls.asks_for_call(text, target.platform, known) and ui.confirm(
            messages.EDIT_IS_A_CALL.format(target=MAIN_TARGET[target.platform])
        ):
            # Using a block is not changing its logic: the request goes on as a call.
            session.intent = router.CALL_BLOCK
            await _call_block(
                console, text, router.Route(router.CALL_BLOCK), target, tools, settings
            )
            return
        flow = EditFlow(model, tools, ui, settings, session.compiled_copies)
        outcome = await flow.run(text, target)
        session.result = outcome.status
        if outcome.status == "compiled" and outcome.block:
            session.memory.record_block(
                outcome.block["name"], outcome.block.get("description", ""), "edited"
            )
    else:
        await _new_block(console, text, route, target, tools, settings)


async def _new_project(console: _Console, text: str, tools: Tools, settings: Settings) -> None:
    """Create the one project of the session, with what the engineer described."""
    session, ui = console.session, console.ui
    if session.project is not None:
        _refuse_second_project(console)
        return
    kept = session.memory
    if session.draft is None:
        # A first description; after a cancelled creation the text is a correction of it.
        kept.description = text
    flow = C1Flow(console.model, tools, ui, settings, interpreter=console.model.interpret_detailed)
    try:
        outcome = await flow.run(text, previous=session.draft)
    finally:
        session.draft = flow.understood or session.draft
        session.draft_blocks = flow.described_blocks or session.draft_blocks
    session.result = outcome.status
    if outcome.status != "compiled" or not outcome.project_path:
        return
    session.project = BlockTarget.from_outcome(outcome)
    session.draft = None
    kept.bind(session.project.platform, outcome.project_path)
    console.header()
    kept.io_request = outcome.io_request
    kept.tags = {
        "inputs": session.project.input_tags,
        "outputs": session.project.output_tags,
    }
    kept.pending = session.draft_blocks
    if kept.pending:
        # The project has hardware and tags only: what was described and not created is said.
        ui.say(messages.LOGIC_NOT_CREATED)
        for name in kept.pending:
            ui.say(messages.LOGIC_NOT_CREATED_ITEM.format(name=name))
        ui.say(messages.LOGIC_HOW_TO_ASK.format(name=kept.pending[0]))


def _pending_block(console: _Console, route: router.Route) -> str | None:
    """The pending block a request asks for: its name, "" for none, None when cancelled.

    The model says which pending block the message names; code only takes a name that is in
    the list. When the message asks for the pending blocks without saying which and there are
    several, the engineer chooses: a block is never created from a guess.
    """
    ui, pending = console.ui, console.session.memory.pending
    if route.block in pending:
        return route.block
    if route.block != router.UNSPECIFIED_BLOCK or not pending:
        return ""
    if len(pending) == 1:
        return pending[0]
    answer = ui.choose(
        Choice(
            title=messages.PENDING_HEADER.format(count=len(pending)),
            options=tuple(enumerate(pending, start=1)),
            question=messages.ASK_PENDING,
        )
    )
    if not isinstance(answer, int):
        ui.say(messages.BLOCK_CANCELLED)
        return None
    return pending[answer - 1]


async def _new_block(
    console: _Console,
    text: str,
    route: router.Route,
    target: BlockTarget,
    tools: Tools,
    settings: Settings,
) -> None:
    """Create one block in the project of the session, with what the memory knows of it."""
    session = console.session
    requested = _pending_block(console, route)
    if requested is None:
        session.result = CANCELLED
        return
    context = _block_context(session, target, requested)
    kept = session.memory
    await _occupied(console, target, tools)
    flow = C5Flow(console.model, tools, console.ui, settings)
    try:
        outcome = await flow.run(text, target, context=context)
    finally:
        if flow.call is not None:
            # The call is in the project whatever happened after it: its signals are in use.
            kept.record_call(**flow.call)
            target.used_tags = kept.used_operands()
    session.result = outcome.status
    if outcome.status != "compiled" or not outcome.block:
        return
    kept.record_block(outcome.block["name"], outcome.block.get("description", ""), "created")
    if requested:
        kept.pending = [name for name in kept.pending if name != requested]


async def _occupied(console: _Console, target: BlockTarget, tools: Tools) -> None:
    """Tell the target which signals the calls of the project already use.

    They are the operands of the calls the memory keeps. A memory written before the calls were
    kept has none: once, they are read from the text of the main block. When that cannot be
    read it is said, and the engineer checks the wiring.
    """
    kept = console.session.memory
    if not target.existing and not kept.calls_recorded:
        platform, main = target.platform, MAIN_TARGET[target.platform]
        try:
            exported: dict[str, Any] | None = await tools.call(
                platform,
                "export_block",
                {"platform": platform, "project_path": target.project_path, "block_name": main},
            )
        except ToolError:
            exported = None
        if exported is None or exported.get("errors"):
            console.ui.say(messages.CALLS_NOT_READ.format(target=main))
        else:
            found = calls.deduce_calls(
                exported,
                main,
                [block["name"] for block in kept.blocks],
                [*target.input_tags, *target.output_tags],
            )
            kept.mark_calls_recorded()
            for call in found:
                kept.record_call(
                    call["block"], call["instance"], call["target_block"], call["arguments"], True
                )
            if kept.used_operands():
                console.ui.say(
                    messages.CALLS_DEDUCED.format(target=main, tags=", ".join(kept.used_operands()))
                )
    target.used_tags = kept.used_operands()


async def _call_block(
    console: _Console,
    text: str,
    route: router.Route,
    target: BlockTarget,
    tools: Tools,
    settings: Settings,
) -> None:
    """Call a block of the project from its main block, once per piece of equipment."""
    session = console.session
    kept = session.memory
    await _occupied(console, target, tools)
    flow = calls.CallFlow(tools, console.ui, settings, session.compiled_copies)
    outcome = await flow.run(text, target, route.block, route.equipment, list(kept.calls))
    session.result = outcome.status
    for call in outcome.calls:
        kept.record_call(**call)
    target.used_tags = kept.used_operands()


async def _resolve_calls(console: _Console, target: BlockTarget, tools: Tools) -> None:
    """Give the calls that were only read from the main block their instance and their pins.

    A memory written before the calls were kept only knows which tags a call uses. The text of
    the main block says the instance and the pin of each one: it is read once and the memory
    keeps it. A call that cannot be read stays as it was, with its parameter not known.
    """
    kept = console.session.memory
    if target.existing:
        return  # a project of the engineer: the agent does not know its tags
    if not kept.calls_recorded:
        await _occupied(console, target, tools)
    pending = [call for call in kept.calls if call.get("deduced")]
    if not pending:
        return
    platform, main = target.platform, MAIN_TARGET[target.platform]
    where = {"platform": platform, "project_path": target.project_path}
    interfaces: dict[str, dict[str, Any]] = {}
    try:
        exported = await tools.call(platform, "export_block", {**where, "block_name": main})
        if exported.get("errors"):
            return
        if platform == "logix":
            # A rung lists the operands in the order of the interface of its AOI.
            for name in dict.fromkeys(call["block"] for call in pending if call.get("block")):
                block = await tools.call(platform, "export_block", {**where, "block_name": name})
                interface = calls.neutral_interface(block)
                if interface and not block.get("errors"):
                    interfaces[name] = interface
    except ToolError:
        return
    read = calls.read_calls(platform, exported, interfaces)
    for call in pending:
        operands = {argument["operand"].lower() for argument in call.get("arguments", [])}
        match = next(
            (
                found
                for found in read
                if operands
                and operands <= {argument["operand"].lower() for argument in found["arguments"]}
            ),
            None,
        )
        if match is None:
            continue
        read.remove(match)
        call.update(block=match["block"], instance=match["instance"], arguments=match["arguments"])
        del call["deduced"]
    target.used_tags = kept.used_operands()


_RECONCILED = {
    tag_notes.RENAMED: messages.TAG_RENAMED,
    tag_notes.NOT_APPLIED: messages.TAG_RENAME_NOT_APPLIED,
    tag_notes.AMBIGUOUS: messages.TAG_RENAME_AMBIGUOUS,
    tag_notes.MISSING: messages.TAG_RENAME_MISSING,
}


def _reconcile_tags(console: _Console, target: BlockTarget, structure: dict[str, Any]) -> None:
    """Make the memory follow the agreed names the engineer applied; one line per note."""
    kept = console.session.memory
    found = tag_notes.reconcile(kept.data, structure)
    for item in found:
        console.ui.say(_RECONCILED[item.status].format(tag=item.tag, name=item.name))
    if not any(item.status == tag_notes.RENAMED for item in found):
        return
    if not target.existing:
        target.input_tags = list(kept.tags["inputs"])
        target.output_tags = list(kept.tags["outputs"])
    target.used_tags = kept.used_operands()


def default_work_dir(config: dict) -> Path:
    """The folder of ``[paths] work``; by default ``Documents\\PLC-Agent``."""
    configured = config.get("paths", {}).get("work", "")
    return Path(configured) if configured else Path.home() / "Documents" / "PLC-Agent"


def configured_secrets(config: dict) -> list[str]:
    """Every secret of the environment and of ``[secrets]``: what the memory must not hold."""
    values = [agent_config.secret(config, name) for name in SECRET_NAMES]
    values += [str(value) for value in config.get("secrets", {}).values()]
    return sorted({value for value in values if value})


def main() -> int:
    """Entry point of the ``plc-agent`` command."""
    # A character the terminal cannot show must never end the session.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    root = agent_config.find_repo_root()
    config = agent_config.load_config(root)
    try:
        model = AnthropicModel.from_config(config)
    except ModelError as error:
        print(theme.status_line("error", str(error)))
        return 1
    settings = Settings(
        work_dir=default_work_dir(config),
        max_iterations=int(config.get("correction_loop", {}).get("max_iterations", 5)),
    )
    exchanges = int(config.get("memory", {}).get("exchanges", memory.DEFAULT_EXCHANGES))

    async def session() -> None:
        async with McpToolBox(default_servers(config, root)) as tools:
            await run_console(
                model,
                tools,
                settings,
                secrets=configured_secrets(config),
                memory_exchanges=exchanges,
                painter=theme.painter_for(sys.stdout),
                model_name=model.model_id,
            )

    try:
        asyncio.run(session())
    except KeyboardInterrupt:
        print(messages.GOODBYE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
