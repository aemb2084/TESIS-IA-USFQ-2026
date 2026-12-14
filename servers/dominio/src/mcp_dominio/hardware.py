"""Curated hardware table and the deterministic selection rule.

Rule (fixed by the tests): per signal type, the module that needs the fewest modules and, on a
tie, the one that leaves the fewest spare channels (then table order); the smallest rack with
enough I/O slots. The CPU of each controller family is fixed in the table.

A request may name the controller family (``controller_family``). Without it the platform uses
its default family, the one of its first CPU in the table. Hardware is only chosen among the rows
of that family; a family the platform does not have is ``unsupported``, never replaced.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from mcp_dominio import messages
from mcp_dominio.sizing import KINDS, compute_io_requirement

DATA_FILE = Path(__file__).resolve().parent / "data" / "hardware.json"


@dataclass(frozen=True)
class HardwareRow:
    """One measured reference of the installed catalog."""

    platform: str
    kind: str  # cpu | rack | DI | DO | AI | AO
    catalog_ref: str
    evidence: str
    channels: int = 0
    slots: int = 0
    first_io_slot: int = 1
    firmware: str = ""
    family: str = ""
    # A CPU with integrated I/O, which the project model does not use.
    onboard_io: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HardwareRow:
        return cls(
            platform=data["platform"],
            kind=data["kind"],
            catalog_ref=data["catalog_ref"],
            evidence=data["evidence"],
            channels=int(data.get("channels", 0)),
            slots=int(data.get("slots", 0)),
            first_io_slot=int(data.get("first_io_slot", 1)),
            firmware=str(data.get("firmware", "")),
            family=str(data.get("family", "")),
            onboard_io=bool(data.get("onboard_io", False)),
        )

    @property
    def io_slots(self) -> int:
        """Slots of a rack that can hold an I/O module."""
        return self.slots - self.first_io_slot


@cache
def _versioned_table() -> tuple[HardwareRow, ...]:
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return tuple(HardwareRow.from_dict(row) for row in data["hardware"])


def load_hardware() -> list[HardwareRow]:
    """The versioned table, ``data/hardware.json``."""
    return list(_versioned_table())


def platform_rows(platform: str, table: list[HardwareRow] | None = None) -> list[HardwareRow]:
    """The rows of a platform, in table order."""
    return [
        row for row in (table if table is not None else load_hardware()) if row.platform == platform
    ]


def families(rows: list[HardwareRow]) -> list[str]:
    """The controller families that have a CPU among ``rows``; the first one is the default."""
    return list(dict.fromkeys(row.family for row in rows if row.kind == "cpu"))


def _family_name(family: str) -> str:
    return messages.FAMILY_NAMES.get(family, family)


@dataclass(frozen=True)
class Selection:
    """Outcome of the selection rule, before it is turned into a tool result."""

    cpu: HardwareRow
    rack: HardwareRow | None
    largest_rack: HardwareRow
    modules: tuple[tuple[HardwareRow, int], ...]
    missing_kinds: tuple[str, ...]
    requirement: dict[str, Any]

    @property
    def slots_required(self) -> int:
        return sum(count for _, count in self.modules)


def _best_module(candidates: list[HardwareRow], required: int) -> tuple[HardwareRow, int]:
    def cost(row: HardwareRow) -> tuple[int, int]:
        count = -(-required // row.channels)
        return count, count * row.channels - required

    best = min(candidates, key=cost)  # min keeps the first on a full tie: table order
    return best, cost(best)[0]


def select(io_request: dict[str, Any], table: list[HardwareRow] | None = None) -> Selection | None:
    """Apply the selection rule to a valid request; None when the platform lacks its family."""
    requirement = compute_io_requirement(io_request)
    rows = platform_rows(io_request["platform"], table)
    known = families(rows)
    family = io_request.get("controller_family", known[0])
    if family not in known:
        return None
    rows = [row for row in rows if row.family == family]
    cpu = next(row for row in rows if row.kind == "cpu")
    racks = sorted((row for row in rows if row.kind == "rack"), key=lambda row: row.io_slots)

    modules: list[tuple[HardwareRow, int]] = []
    missing: list[str] = []
    for kind in KINDS:
        required = requirement["required"][kind]
        if required == 0:
            continue
        candidates = [row for row in rows if row.kind == kind and row.channels > 0]
        if not candidates:
            missing.append(kind)
            continue
        modules.append(_best_module(candidates, required))

    needed = sum(count for _, count in modules)
    rack = next((row for row in racks if row.io_slots >= needed), None)
    return Selection(
        cpu=cpu,
        rack=rack,
        largest_rack=racks[-1],
        modules=tuple(modules),
        missing_kinds=tuple(missing),
        requirement=requirement,
    )


def recommend_hardware(
    io_request: dict[str, Any], table: list[HardwareRow] | None = None
) -> dict[str, Any]:
    """Choose the CPU, the rack and the modules; ``does_not_fit`` when the rack is too small."""
    chosen = select(io_request, table)
    if chosen is None:
        platform = io_request["platform"]
        return {
            "status": "unsupported",
            "missing_kinds": [],
            "reason": messages.REASON_UNKNOWN_FAMILY.format(
                family=_family_name(io_request["controller_family"]),
                platform=messages.PLATFORM_NAMES[platform],
                families=", ".join(
                    _family_name(family) for family in families(platform_rows(platform, table))
                ),
            ),
        }
    requirement = chosen.requirement
    if chosen.missing_kinds:
        return {
            "status": "unsupported",
            "missing_kinds": list(chosen.missing_kinds),
            "reason": messages.REASON_UNSUPPORTED.format(
                kinds=", ".join(messages.KIND_NAMES[kind] for kind in chosen.missing_kinds)
            ),
        }
    if chosen.rack is None:
        largest = chosen.largest_rack
        return {
            "status": "does_not_fit",
            "slots_required": chosen.slots_required,
            "slots_available": largest.io_slots,
            "reason": messages.REASON_DOES_NOT_FIT.format(
                required=chosen.slots_required,
                rack=largest.catalog_ref,
                available=largest.io_slots,
            ),
        }
    parts = "; ".join(
        messages.REASON_KIND.format(
            required=requirement["required"][row.kind],
            kind_name=messages.KIND_NAMES[row.kind],
            signals=requirement["signals"][row.kind],
            reserve=requirement["reserve"][row.kind],
            count=count,
            ref=row.catalog_ref,
        )
        for row, count in chosen.modules
    )
    return {
        "status": "fits",
        "platform": io_request["platform"],
        "required": requirement["required"],
        "controller": {"catalog_ref": chosen.cpu.catalog_ref, "firmware": chosen.cpu.firmware},
        "rack": {
            "catalog_ref": chosen.rack.catalog_ref,
            "slots": chosen.rack.slots,
            "first_io_slot": chosen.rack.first_io_slot,
        },
        "modules": [
            {
                "kind": row.kind,
                "catalog_ref": row.catalog_ref,
                "channels": row.channels,
                "count": count,
            }
            for row, count in chosen.modules
        ],
        "slots_required": chosen.slots_required,
        "slots_available": chosen.rack.io_slots,
        "reason": (
            messages.REASON_FITS_COMPACT if chosen.cpu.onboard_io else messages.REASON_FITS
        ).format(
            parts=parts or "Sin señales",
            cpu=" ".join(filter(None, [_family_name(chosen.cpu.family), chosen.cpu.catalog_ref])),
            rack=chosen.rack.catalog_ref,
            used=chosen.slots_required,
            available=chosen.rack.io_slots,
        ),
    }
