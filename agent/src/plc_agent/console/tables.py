"""The tables every flow shares: compiler errors, the correction loop and the simulation.

Each table keeps as its plain text the lines the engineer read before, so the harness
and a redirected console see the same words.
"""

from __future__ import annotations

from typing import Any

from plc_agent import messages
from plc_agent.console import theme
from plc_agent.console.views import EMPTY_CELL, Table

# One entry of the correction loop: iteration, who rejected the proposal ("" when it passed)
# and how many errors it had.
CycleEntry = tuple[int, str, int]


def error_table(errors: list[dict[str, Any]], color: bool | None = None) -> Table:
    """The structured errors, one row each, in the order of the common format."""
    return Table(
        title=messages.ERRORS_TITLE.format(count=len(errors)),
        columns=messages.ERROR_COLUMNS,
        rows=tuple(
            tuple(cell or EMPTY_CELL for cell in theme.error_cells(error)) for error in errors
        ),
        plain=tuple(theme.error_line(error, color=color) for error in errors),
    )


def cycle_table(entries: list[CycleEntry]) -> Table:
    """What happened in each iteration of the correction loop."""
    rows = []
    plain = [messages.CYCLE_TITLE]
    for iteration, source, count in entries:
        origin = messages.SOURCE_NAMES.get(source, source) if source else EMPTY_CELL
        rows.append((str(iteration), origin, str(count)))
        noun = messages.ERROR_NOUN_ONE if count == 1 else messages.ERROR_NOUN_MANY
        plain.append(
            messages.CYCLE_ROW.format(
                iteration=iteration,
                source=origin if source else messages.CYCLE_PASSED,
                count=count,
                noun=noun,
            )
        )
    return Table(
        title=messages.CYCLE_TITLE,
        columns=messages.CYCLE_COLUMNS,
        rows=tuple(rows),
        plain=tuple(plain),
    )


def cycle_entries(rejections: list[dict[str, Any]], passed: int | None = None) -> list[CycleEntry]:
    """The entries of a loop from its rejections and, when one passed, its iteration."""
    entries: list[CycleEntry] = [
        (item["iteration"], item["source"], len(item["errors"])) for item in rejections
    ]
    if passed is not None:
        entries.append((passed, "", 0))
    return entries


def needs_summary(entries: list[CycleEntry]) -> bool:
    """A loop that passed at the first attempt needs no summary."""
    return len(entries) > 1 or (bool(entries) and bool(entries[-1][1]))


def simulation_table(simulated: dict[str, Any], plain: list[str]) -> Table | None:
    """The differences the simulation found, step by step; None when it found none."""
    rows = tuple(
        (
            str(step["index"] + 1),
            difference["variable"],
            messages.value_text(difference["expected"]),
            messages.value_text(difference["actual"]),
        )
        for step in simulated.get("steps", [])
        for difference in step.get("differences", [])
    )
    if not rows:
        return None
    return Table(
        title=messages.SIM_TITLE,
        columns=messages.SIM_COLUMNS,
        rows=rows,
        plain=tuple(plain),
    )
