"""MCP server of mcp-dominio (stdio): thin wrappers over the deterministic functions.

Every tool returns data, also when the input is wrong: an invalid request comes back as
``{"status": "invalid", "errors": [...]}`` so that the agent can show it and ask again.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import MCPServer

import plc_contract
from mcp_dominio import (
    hardware,
    ladder_diff,
    ladder_simulator,
    ladder_verifier,
    model,
    sizing,
    verifier,
)

server = MCPServer(
    name="mcp-dominio",
    instructions=(
        "Deterministic rules for PLC projects: I/O sizing with reserve, hardware selection from "
        "a curated table of measured references, the neutral project model and its verifier."
    ),
)


def _invalid(schema: str, instance: object) -> dict[str, Any] | None:
    errors = plc_contract.validate(schema, instance)
    if not errors:
        return None
    return {
        "status": "invalid",
        "errors": [{"path": error.path, "message": error.message} for error in errors],
    }


def _on_request(io_request: dict[str, Any], rule: Callable[[dict[str, Any]], dict[str, Any]]):
    return _invalid("io_request", io_request) or rule(io_request)


@server.tool(
    description=(
        "Compute the required number of signals per type (DI, DO, AI, AO): the requested count "
        "plus the reserve percentage, rounded up per type. Returns signals, reserve and required. "
        "Do not compute the reserve yourself."
    )
)
def compute_io_requirement(io_request: dict[str, Any]) -> dict[str, Any]:
    return _on_request(io_request, sizing.compute_io_requirement)


@server.tool(
    description=(
        "Choose the CPU, the rack and the I/O modules for an io_request from the curated table. "
        "Returns status 'fits' with the hardware and a short reason, 'does_not_fit' with the "
        "required and available I/O slots, or 'unsupported' when a signal type has no measured "
        "module. Do not pick hardware yourself."
    )
)
def recommend_hardware(io_request: dict[str, Any]) -> dict[str, Any]:
    return _on_request(io_request, hardware.recommend_hardware)


@server.tool(
    description=(
        "Build the neutral project_model for an io_request: modules in slots and one generic "
        "tag per required signal, reserve last. Returns status 'ok' with project_model, or the "
        "same result as recommend_hardware when the hardware does not fit. Use it only after the "
        "engineer accepted the recommended hardware."
    )
)
def build_project_model(io_request: dict[str, Any]) -> dict[str, Any]:
    return _on_request(io_request, model.build_project_model)


@server.tool(
    description=(
        "Check a project_model independently of the compiler: contract, slots, and that every "
        "tag sits on an existing, unique channel of a module of its type. Returns valid and the "
        "list of issues (code, path, message). Call it before create_project on any model that "
        "was changed after build_project_model."
    )
)
def verify_project_model(project_model: dict[str, Any]) -> dict[str, Any]:
    invalid = _invalid("project_model", project_model)
    if invalid:
        issues = [
            {"code": "contract", "path": error["path"], "message": error["message"]}
            for error in invalid["errors"]
        ]
        return {"valid": False, "issues": issues}
    issues = verifier.verify_project_model(project_model)
    return {"valid": not issues, "issues": issues}


@server.tool(
    description=(
        "Check a neutral Ladder block (ladder_block) for a platform (tia or logix) before it is "
        "imported: contract, declared operands, operand types per instruction, valid and "
        "reserved names, one instance per timer and counter, outputs written and inputs not "
        "written. Returns valid, errors and warnings in the common error format (block, 1-based "
        "network) and source 'verifier'. It does not check that the logic does what was asked."
    )
)
def verify_ladder_block(platform: str, block: dict[str, Any]) -> dict[str, Any]:
    return ladder_verifier.verify_ladder_block(platform, block)


@server.tool(
    description=(
        "Run a neutral Ladder block (ladder_block) against a functional test (ladder_test) with "
        "a scan-cycle interpreter on virtual time: no engineering software and no real clock. "
        "Returns passed, and per step whether it matches and the differences (variable, expected, "
        "actual); error is set for an invalid block or test or for a division by zero (with the "
        "network); source is 'simulation'. It checks what the block does, not that it compiles."
    )
)
def simulate_ladder_block(block: dict[str, Any], test: dict[str, Any]) -> dict[str, Any]:
    return ladder_simulator.simulate_ladder_block(block, test)


@server.tool(
    description=(
        "Compare two neutral Ladder blocks (ladder_block), the one that was read and an edited "
        "one, network by network. Returns changed (index in before, new_index in after), added "
        "(numbers in after), removed (numbers in before), interface_changes (section, name, "
        "change added, removed, changed or moved) and name_changed; numbers start at 1. A block "
        "outside the contract comes back in errors and is not compared. Use it to decide what an "
        "edit changed; never trust the networks the model says it changed."
    )
)
def diff_ladder_blocks(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    return ladder_diff.diff_ladder_blocks(before, after)


def main() -> None:
    """Entry point of the ``mcp-dominio`` command: serve over stdio."""
    server.run("stdio")
