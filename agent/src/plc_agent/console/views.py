"""Structured views of the console: tables, lists, panels, Markdown and numbered choices.

A view is data. The console draws it with rich in an interactive terminal (``theme.Painter``);
everywhere else (the evaluation harness, the tests, ``NO_COLOR``, a redirected output) it is
its plain text, ``as_lines()``. A view built from lines the engineer already read keeps them as
its ``plain`` text, so that the same words reach the harness and the tests as before.

Nothing here has a colour or a style: those live in ``plc_agent.console.theme`` only.
"""

from __future__ import annotations

from dataclasses import dataclass

# What a cell without a value shows.
EMPTY_CELL = "—"
SEPARATOR = " · "
INDENT = "  "
# A cell with several lines (the outputs of a network) on one plain line.
CELL_LINE_SEPARATOR = "; "


def cell_text(cell: str) -> str:
    """A cell as plain text: its lines joined, or the empty mark."""
    return CELL_LINE_SEPARATOR.join(cell.splitlines()) if cell else EMPTY_CELL


@dataclass(frozen=True)
class Table:
    """Rows under named columns; a cell may hold several lines."""

    title: str
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    # The plain text, when it is not one line per row in the order of the columns.
    plain: tuple[str, ...] | None = None

    def as_lines(self) -> list[str]:
        if self.plain is not None:
            return list(self.plain)
        lines = [self.title] if self.title else []
        return lines + [
            INDENT + SEPARATOR.join(cell_text(cell) for cell in row) for row in self.rows
        ]


@dataclass(frozen=True)
class BulletList:
    """Items one per line, numbered or with a dash."""

    title: str
    items: tuple[str, ...]
    numbered: bool = False

    def as_lines(self) -> list[str]:
        lines = [self.title] if self.title else []
        for number, item in enumerate(self.items, start=1):
            lines.append(f"{INDENT}{number}. {item}" if self.numbered else f"{INDENT}- {item}")
        return lines


@dataclass(frozen=True)
class Panel:
    """A titled box of labelled values."""

    title: str
    fields: tuple[tuple[str, str], ...]
    plain: tuple[str, ...] | None = None

    def as_lines(self) -> list[str]:
        if self.plain is not None:
            return list(self.plain)
        lines = [self.title] if self.title else []
        return lines + [f"{INDENT}{label}: {value}" for label, value in self.fields]


@dataclass(frozen=True)
class Markdown:
    """Text the model wrote; drawn as Markdown only in an interactive terminal."""

    text: str

    def as_lines(self) -> list[str]:
        return [self.text]


@dataclass(frozen=True)
class Choice:
    """Numbered options; the answer is a number, free text (when allowed) or nothing."""

    title: str
    options: tuple[tuple[int, str], ...]
    question: str
    allow_free_text: bool = False
    # What the evaluation harness answers: it never cancels what it can accept.
    default: int | None = None

    def as_lines(self) -> list[str]:
        lines = [self.title] if self.title else []
        return lines + [f"{INDENT}{number}. {label}" for number, label in self.options]

    def parse(self, answer: str) -> int | str | None:
        """The option chosen; the text itself when free text is allowed; None otherwise."""
        text = answer.strip()
        if text.isdigit():
            number = int(text)
            return number if any(number == option for option, _ in self.options) else None
        return text if self.allow_free_text else None


View = Table | BulletList | Panel | Markdown
