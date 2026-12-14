"""Independent verifier of a project model.

The Rockwell compiler does not notice an I/O tag without a physical channel (measured
by the author), so "it compiles" does not prove the assignment. This module checks it with
code that shares nothing with the builder: every module in a valid, unique slot, and every tag
on an existing, unique channel of a module of its type.
"""

from __future__ import annotations

from typing import Any

from mcp_dominio import messages
from mcp_dominio.hardware import HardwareRow, load_hardware


def _issue(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "path": path, "message": message}


def verify_project_model(
    model: dict[str, Any], table: list[HardwareRow] | None = None
) -> list[dict[str, str]]:
    """Return the problems of ``model``; an empty list means the assignment is right."""
    rows = [
        row
        for row in (table if table is not None else load_hardware())
        if row.platform == model["platform"]
    ]
    by_ref = {(row.kind, row.catalog_ref): row for row in rows}
    issues: list[dict[str, str]] = []

    def known(kind: str, ref: str, path: str) -> HardwareRow | None:
        """The row of a reference; an issue when it is unknown or of another family."""
        row = by_ref.get((kind, ref))
        if row is None:
            issues.append(
                _issue("unknown_hardware", path, messages.ISSUE_UNKNOWN_HARDWARE.format(ref=ref))
            )
        elif family is not None and row.family != family:
            issues.append(
                _issue(
                    "family_mismatch",
                    path,
                    messages.ISSUE_FAMILY_MISMATCH.format(
                        ref=ref, family=messages.FAMILY_NAMES.get(family, family)
                    ),
                )
            )
            return None
        return row

    # The family of the model is the one of its controller: rack and modules must share it.
    family: str | None = None
    cpu = known("cpu", model["controller"]["catalog_ref"], "/controller/catalog_ref")
    family = cpu.family if cpu else None
    rack = known("rack", model["rack"]["catalog_ref"], "/rack/catalog_ref")
    first = rack.first_io_slot if rack else 0
    last = (rack.slots if rack else int(model["rack"]["slots"])) - 1

    by_slot: dict[int, dict[str, Any]] = {}
    for index, module in enumerate(model["modules"]):
        path = f"/modules/{index}"
        slot = module["slot"]
        row = known(module["kind"], module["catalog_ref"], f"{path}/catalog_ref")
        if row is not None and row.channels != module["channels"]:
            issues.append(
                _issue(
                    "channels_mismatch",
                    f"{path}/channels",
                    messages.ISSUE_CHANNELS_MISMATCH.format(
                        ref=module["catalog_ref"], expected=row.channels, found=module["channels"]
                    ),
                )
            )
        if not first <= slot <= last:
            issues.append(
                _issue(
                    "slot_out_of_range",
                    f"{path}/slot",
                    messages.ISSUE_SLOT_OUT_OF_RANGE.format(slot=slot, first=first, last=last),
                )
            )
        if slot in by_slot:
            issues.append(
                _issue(
                    "duplicate_slot",
                    f"{path}/slot",
                    messages.ISSUE_DUPLICATE_SLOT.format(slot=slot),
                )
            )
        else:
            by_slot[slot] = module

    names: set[str] = set()
    used: set[tuple[int, int]] = set()
    for index, tag in enumerate(model["tags"]):
        path = f"/tags/{index}"
        name, slot, channel = tag["name"], tag["slot"], tag["channel"]
        if name in names:
            issues.append(
                _issue(
                    "duplicate_tag", f"{path}/name", messages.ISSUE_DUPLICATE_TAG.format(tag=name)
                )
            )
        names.add(name)
        module = by_slot.get(slot)
        if module is None:
            issues.append(
                _issue(
                    "no_module_in_slot",
                    f"{path}/slot",
                    messages.ISSUE_NO_MODULE.format(tag=name, slot=slot),
                )
            )
            continue
        if module["kind"] != tag["kind"]:
            issues.append(
                _issue(
                    "kind_mismatch",
                    f"{path}/slot",
                    messages.ISSUE_KIND_MISMATCH.format(
                        tag=name, tag_kind=tag["kind"], slot=slot, module_kind=module["kind"]
                    ),
                )
            )
        if channel >= module["channels"]:
            issues.append(
                _issue(
                    "channel_out_of_range",
                    f"{path}/channel",
                    messages.ISSUE_CHANNEL_OUT_OF_RANGE.format(
                        tag=name, channel=channel, slot=slot, channels=module["channels"]
                    ),
                )
            )
        elif (slot, channel) in used:
            issues.append(
                _issue(
                    "duplicate_channel",
                    f"{path}/channel",
                    messages.ISSUE_DUPLICATE_CHANNEL.format(tag=name, channel=channel, slot=slot),
                )
            )
        used.add((slot, channel))
    return issues
