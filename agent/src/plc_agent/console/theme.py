"""The one style module of the console.

Prefixes, labels and colours live here and nowhere else. The colour values are the design
tokens of the design system, so the future graphical interface shows the same states with
the same colours. Colour is never the only signal: every state has its text label, and with
``NO_COLOR`` or a redirected output the console prints text only.

The views of ``plc_agent.console.views`` are drawn here with rich (tables, panels, Markdown,
progress); this is the only module of the package that imports rich or writes a style.
"""

from __future__ import annotations

import io
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TextIO

from rich import box
from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.markdown import Markdown as RichMarkdown
from rich.panel import Panel as RichPanel
from rich.spinner import Spinner
from rich.style import Style
from rich.table import Table as RichTable
from rich.text import Text

from plc_agent.console import views

# state -> (console label, background token, foreground token)
STATES: dict[str, tuple[str, str, str]] = {
    "disconnected": ("[desconectado]", "#475569", "#f8fafc"),
    "connecting": ("[conectando…]", "#d97706", "#fffbeb"),
    "connected": ("[conectado]", "#16a34a", "#f0fdf4"),
    "compiling": ("[compilando…]", "#7c3aed", "#f5f3ff"),
    "simulating": ("[simulando…]", "#0284c7", "#f0f9ff"),
    "error": ("[error]", "#dc2626", "#fef2f2"),
}

PROMPT = "> "
PROMPT_SEPARATOR = " "
SEPARATOR = views.SEPARATOR

# Design tokens that the views use.
PRIMARY = "#2563eb"
TEXT_MUTED = "#94a3b8"
BORDER = "#334155"

PLATFORM_NAMES = {"tia": "TIA Portal", "logix": "Studio 5000"}
# Domain terms per platform.
BLOCK_TERMS = {"tia": "Bloque", "logix": "Rutina"}
NETWORK_TERMS = {"tia": "Red", "logix": "Escalón"}
KIND_NAMES = {
    "hardware": "Hardware",
    "syntax": "Sintaxis",
    "protection": "Protección",
    "other": "Otro",
}


def use_color(stream: TextIO | None = None) -> bool:
    """Colour only on an interactive terminal and when ``NO_COLOR`` is not set."""
    stream = stream if stream is not None else sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def _state_style(state: str) -> Style:
    _, background, foreground = STATES[state]
    return Style(color=foreground, bgcolor=background)


def label(state: str, *, color: bool | None = None) -> str:
    """The label of a session state, coloured when the terminal allows it."""
    text = STATES[state][0]
    if not (use_color() if color is None else color):
        return text
    painter = Console(
        file=io.StringIO(),
        force_terminal=True,
        color_system="truecolor",
        width=len(text) + 1,
        highlight=False,
        markup=False,
        emoji=False,
    )
    with painter.capture() as captured:
        painter.print(Text(text, style=_state_style(state)), end="")
    return captured.get()


def status_line(state: str, text: str, *, color: bool | None = None) -> str:
    """A message prefixed with the label of its state."""
    return f"{label(state, color=color)} {text}"


def error_cells(error: dict) -> tuple[str, str, str, str, str]:
    """The fields of a structured error in the order of the common format (§2.4).

    ``plataforma · bloque/rutina · red/escalón · tipo · mensaje``; a field the error does not
    have is an empty string, and the manufacturer's original text goes in quotes when it adds
    information.
    """
    platform = error.get("platform", "")
    location = error.get("location") or {}
    network = location.get("network")
    message = error.get("message", "")
    original = error.get("original_message", "")
    if original and original != message:
        message = f'{message} "{original}"'
    return (
        PLATFORM_NAMES.get(platform, platform),
        location.get("block") or "",
        "" if network is None else str(network),
        KIND_NAMES.get(error.get("kind", "other"), "Otro"),
        message,
    )


def error_line(error: dict, *, color: bool | None = None) -> str:
    """One structured compiler error on one line."""
    platform_name, block, network, kind, message = error_cells(error)
    platform = error.get("platform", "")
    parts = [platform_name]
    if block:
        parts.append(f"{BLOCK_TERMS.get(platform, 'Bloque')} {block}")
    if network:
        parts.append(f"{NETWORK_TERMS.get(platform, 'Red')} {network}")
    parts += [kind, message]
    return status_line("error", SEPARATOR.join(parts), color=color)


# ---------------------------------------------------------------------- progress


def activity_text(state: str | None, text: str, seconds: float) -> str:
    """What the progress indicator says: the state label, the text and the elapsed seconds."""
    prefix = f"{STATES[state][0]} " if state is not None else ""
    return f"{prefix}{text}{SEPARATOR}{seconds:.0f} s"


class _Elapsed:
    """A spinner with the label of the state and the seconds that have passed."""

    def __init__(self, state: str | None, text: str, clock: Callable[[], float]) -> None:
        self._state, self._text, self._clock = state, text, clock
        self._start = clock()
        self._spinner = Spinner("dots", style=Style(color=PRIMARY))

    def __rich__(self) -> RenderableType:
        seconds = self._clock() - self._start
        line = Text()
        if self._state is not None:
            line.append(STATES[self._state][0], style=_state_style(self._state))
            line.append(" ")
        line.append(f"{self._text}{SEPARATOR}{seconds:.0f} s")
        self._spinner.update(text=line)
        return self._spinner


# ---------------------------------------------------------------------- the views


class Painter:
    """Draws the views with rich on an interactive terminal (``painter_for`` decides)."""

    def __init__(
        self,
        stream: TextIO | None = None,
        *,
        width: int | None = None,
        force_terminal: bool | None = None,
    ) -> None:
        self._console = Console(
            file=stream,
            width=width,
            force_terminal=force_terminal,
            highlight=False,
            markup=False,
            emoji=False,
        )

    def show(self, view: views.View) -> None:
        self._console.print(_renderable(view))

    def show_choice(self, choice: views.Choice) -> None:
        lines: list[RenderableType] = []
        if choice.title:
            lines.append(Text(choice.title, style=Style(bold=True, color=PRIMARY)))
        for number, text in choice.options:
            line = Text(views.INDENT)
            line.append(str(number), style=Style(bold=True, color=PRIMARY))
            line.append(f". {text}")
            lines.append(line)
        self._console.print(Group(*lines))

    @contextmanager
    def activity(self, state: str | None, text: str, clock: Callable[[], float]) -> Iterator[None]:
        """An animated indicator with the elapsed time while the block runs."""
        with Live(
            _Elapsed(state, text, clock),
            console=self._console,
            refresh_per_second=4,
            transient=True,
        ):
            yield


def painter_for(stream: TextIO | None = None) -> Painter | None:
    """A painter for an interactive terminal; None for ``NO_COLOR`` or a redirected output."""
    return Painter(stream) if use_color(stream) else None


def _cell(text: str) -> Text:
    if not text or text == views.EMPTY_CELL:
        return Text(views.EMPTY_CELL, style=Style(color=TEXT_MUTED))
    return Text(text)


def _renderable(view: views.View) -> RenderableType:
    if isinstance(view, views.Table):
        return _table(view)
    if isinstance(view, views.Panel):
        body = Text("\n").join(
            Text.assemble((f"{name}: ", Style(bold=True)), value) for name, value in view.fields
        )
        return RichPanel(
            body,
            title=Text(view.title, style=Style(bold=True)),
            title_align="left",
            border_style=Style(color=PRIMARY),
            box=box.ROUNDED,
            expand=False,
        )
    if isinstance(view, views.BulletList):
        lines: list[RenderableType] = []
        if view.title:
            lines.append(Text(view.title, style=Style(bold=True)))
        for number, item in enumerate(view.items, start=1):
            mark = f"{number}." if view.numbered else "•"
            lines.append(Text.assemble(views.INDENT, (mark, Style(color=PRIMARY)), " ", item))
        return Group(*lines)
    return RichMarkdown(view.text)


def _table(view: views.Table) -> RenderableType:
    title = Text(view.title, style=Style(bold=True)) if view.title else None
    if not view.rows:
        return title or Text("")
    # The title goes above the table, as wide as the terminal: a table title would wrap at the
    # width of its columns.
    table = RichTable(
        box=box.ROUNDED,
        border_style=Style(color=BORDER),
        header_style=Style(bold=True, color=PRIMARY),
        show_lines=any("\n" in cell for row in view.rows for cell in row),
    )
    for column in view.columns:
        table.add_column(column, overflow="fold")
    for row in view.rows:
        table.add_row(*(_cell(cell) for cell in row))
    return Group(title, table) if title is not None else table
