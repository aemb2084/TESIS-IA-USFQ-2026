"""Comparison of two neutral Ladder blocks, network by network (C4).

When a block is edited, code decides what changed, not the model: the block that was read is
compared with the proposed one. Two networks are equal when their title, conditions and outputs
are equal. The agent then rejects any difference outside the networks the model declared.

The networks are aligned by their longest common subsequence, so a network inserted or removed
in the middle does not turn every network after it into a change. Between two common networks,
the ones that differ pair up as changes, preferring the ones that look alike. Numbers start at 1:
``changed`` and ``removed`` number the networks of ``before`` and ``added`` those of ``after``.
"""

from __future__ import annotations

from typing import Any

import plc_contract
from mcp_dominio.ladder import output_target

SECTIONS = ("inputs", "outputs", "statics")
# Sections whose order matters: it is the order of the operands of a call.
ORDERED = ("inputs", "outputs")


def _matches(before: list[Any], after: list[Any]) -> list[tuple[int, int]]:
    """Positions (from 0) of the networks both blocks have in common, in order."""
    rows, columns = len(before), len(after)
    length = [[0] * (columns + 1) for _ in range(rows + 1)]
    for row in range(rows - 1, -1, -1):
        for column in range(columns - 1, -1, -1):
            if before[row] == after[column]:
                length[row][column] = length[row + 1][column + 1] + 1
            else:
                length[row][column] = max(length[row + 1][column], length[row][column + 1])
    pairs: list[tuple[int, int]] = []
    row = column = 0
    while row < rows and column < columns:
        if before[row] == after[column]:
            pairs.append((row, column))
            row += 1
            column += 1
        elif length[row + 1][column] >= length[row][column + 1]:
            row += 1
        else:
            column += 1
    return pairs


def _likeness(before: dict[str, Any], after: dict[str, Any]) -> int:
    """How much two different networks look like the same network, edited."""
    same_title = bool(before["title"]) and before["title"] == after["title"]
    same_targets = [output_target(output) for output in before["outputs"]] == [
        output_target(output) for output in after["outputs"]
    ]
    return 1 + 2 * same_title + same_targets


def _pairs(before: list[Any], after: list[Any]) -> list[tuple[int, int]]:
    """Which networks of a stretch without common networks are the same network, edited.

    With as many networks on both sides they pair up in order. Otherwise as many as possible
    pair up, in order, preferring the ones that look alike (same title, same written
    variables); the rest were removed or added.
    """
    if len(before) == len(after):
        return [(position, position) for position in range(len(before))]
    rows, columns = len(before), len(after)
    best = [[0] * (columns + 1) for _ in range(rows + 1)]
    for row in range(rows - 1, -1, -1):
        for column in range(columns - 1, -1, -1):
            best[row][column] = max(
                best[row + 1][column],
                best[row][column + 1],
                best[row + 1][column + 1] + _likeness(before[row], after[column]),
            )
    pairs: list[tuple[int, int]] = []
    row = column = 0
    while row < rows and column < columns:
        paired = best[row + 1][column + 1] + _likeness(before[row], after[column])
        if best[row][column] == paired:
            pairs.append((row, column))
            row += 1
            column += 1
        elif best[row][column] == best[row + 1][column]:
            row += 1
        else:
            column += 1
    return pairs


def _networks(before: list[Any], after: list[Any]) -> dict[str, list[Any]]:
    changed: list[dict[str, int]] = []
    added: list[int] = []
    removed: list[int] = []
    row = column = 0
    # Between two common networks, the ones in between are changes, removals and additions.
    for next_row, next_column in [*_matches(before, after), (len(before), len(after))]:
        pairs = _pairs(before[row:next_row], after[column:next_column])
        changed.extend(
            {"index": row + old + 1, "new_index": column + new + 1} for old, new in pairs
        )
        kept_old = {old for old, _ in pairs}
        kept_new = {new for _, new in pairs}
        removed.extend(row + old + 1 for old in range(next_row - row) if old not in kept_old)
        added.extend(column + new + 1 for new in range(next_column - column) if new not in kept_new)
        row, column = next_row + 1, next_column + 1
    return {"changed": changed, "added": added, "removed": removed}


def _interface(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for section in SECTIONS:
        old = {variable["name"].lower(): variable for variable in before[section]}
        new = {variable["name"].lower(): variable for variable in after[section]}
        different: set[str] = set()
        for key, variable in old.items():
            other = new.get(key)
            if other is None or other != variable:
                different.add(key)
                changes.append(
                    {
                        "section": section,
                        "name": variable["name"],
                        "change": "removed" if other is None else "changed",
                        "before": variable,
                        "after": other,
                    }
                )
        for key, variable in new.items():
            if key not in old:
                changes.append(
                    {
                        "section": section,
                        "name": variable["name"],
                        "change": "added",
                        "before": None,
                        "after": variable,
                    }
                )
        if section in ORDERED:
            kept_before = [key for key in old if key in new]
            kept_after = [key for key in new if key in old]
            if kept_before != kept_after:
                changes.extend(
                    {
                        "section": section,
                        "name": new[key]["name"],
                        "change": "moved",
                        "before": old[key],
                        "after": new[key],
                    }
                    for key in kept_after
                    if key not in different
                )
    return changes


def diff_ladder_blocks(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """What differs between two ``ladder_block``: networks, interface and name.

    A block outside the contract is never compared: it comes back in ``errors`` with the path
    of the invalid field, and every list is empty.
    """
    result: dict[str, Any] = {
        "changed": [],
        "added": [],
        "removed": [],
        "interface_changes": [],
        "name_changed": False,
        "errors": [
            {"block": label, "path": error.path, "message": error.message}
            for label, block in (("before", before), ("after", after))
            for error in plc_contract.validate("ladder_block", block)
        ],
    }
    if result["errors"]:
        return result
    result.update(_networks(before["networks"], after["networks"]))
    result["interface_changes"] = _interface(before["interface"], after["interface"])
    result["name_changed"] = before["name"] != after["name"]
    return result
