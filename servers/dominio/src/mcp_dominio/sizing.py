"""Required I/O per signal type: the request plus the reserve, rounded up."""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal
from typing import Any

import plc_contract
from mcp_dominio import messages

KINDS = ("DI", "DO", "AI", "AO")


def check_request(io_request: dict[str, Any]) -> None:
    """Raise ``ValueError`` with the field path when the request breaks the contract."""
    errors = plc_contract.validate("io_request", io_request)
    if errors:
        first = errors[0]
        raise ValueError(messages.INVALID_REQUEST.format(path=first.path, detail=first.message))


def required_count(signals: int, reserve_percent: float) -> int:
    """Signals plus the reserve, rounded up. Decimal keeps 10 × 1.10 at 11, not 12."""
    reserve = Decimal(signals) * Decimal(str(reserve_percent)) / Decimal(100)
    return signals + int(reserve.to_integral_value(rounding=ROUND_CEILING))


def compute_io_requirement(io_request: dict[str, Any]) -> dict[str, Any]:
    """Return the requested, reserve and required counts per signal type."""
    check_request(io_request)
    signals = {kind: int(io_request["signals"][kind]) for kind in KINDS}
    percent = io_request["reserve_percent"]
    required = {kind: required_count(signals[kind], percent) for kind in KINDS}
    return {
        "signals": signals,
        "reserve_percent": percent,
        "reserve": {kind: required[kind] - signals[kind] for kind in KINDS},
        "required": required,
    }
