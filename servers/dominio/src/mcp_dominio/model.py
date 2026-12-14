"""Build the neutral project model: modules in slots and one generic tag per required signal."""

from __future__ import annotations

from typing import Any

from mcp_dominio.hardware import HardwareRow, recommend_hardware, select

DEFAULT_IP = "192.168.1.10"


def build_project_model(
    io_request: dict[str, Any],
    table: list[HardwareRow] | None = None,
    ip: str = DEFAULT_IP,
) -> dict[str, Any]:
    """Return ``{"status": "ok", "project_model": …}`` or the recommendation that explains why not.

    Modules go in consecutive slots by signal type (DI, DO, AI, AO). Tags are named
    ``<KIND>_<NNN>`` in channel order; the reserve ones come last in each type.
    """
    recommendation = recommend_hardware(io_request, table)
    if recommendation["status"] != "fits":
        return recommendation

    chosen = select(io_request, table)
    assert chosen is not None and chosen.rack is not None
    requirement = chosen.requirement
    modules: list[dict[str, Any]] = []
    tags: list[dict[str, Any]] = []
    slot = chosen.rack.first_io_slot
    for row, count in chosen.modules:
        signals = requirement["signals"][row.kind]
        for index in range(requirement["required"][row.kind]):
            tags.append(
                {
                    "name": f"{row.kind}_{index:03d}",
                    "kind": row.kind,
                    "slot": slot + index // row.channels,
                    "channel": index % row.channels,
                    "reserve": index >= signals,
                }
            )
        for _ in range(count):
            module: dict[str, Any] = {
                "slot": slot,
                "catalog_ref": row.catalog_ref,
                "kind": row.kind,
                "channels": row.channels,
            }
            if row.firmware:
                module["firmware"] = row.firmware
            modules.append(module)
            slot += 1

    return {
        "status": "ok",
        "reason": recommendation["reason"],
        "project_model": {
            "platform": io_request["platform"],
            "project_name": io_request["project_name"],
            "controller": {
                "catalog_ref": chosen.cpu.catalog_ref,
                "firmware": chosen.cpu.firmware,
                "ip": ip,
            },
            "rack": {"catalog_ref": chosen.rack.catalog_ref, "slots": chosen.rack.slots},
            "modules": modules,
            "tags": tags,
        },
    }
