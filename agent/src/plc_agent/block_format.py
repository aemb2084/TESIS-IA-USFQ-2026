"""The flat block format the language model writes, and its translation to the contract.

Measured with the real API (TESIS-BUGFIX-C5-ESQUEMA-MODELO): the contract schema of
``ladder_block`` is rejected as a structured output, "The compiled grammar is too large". It has
one alternative per kind of instruction, repeated at every level of parallel branches.

The model therefore gets a smaller schema with the same content: one object per condition and
one per output, with **every field required** and no alternatives. A field an instruction does
not use is written empty ("" or 0) and code drops it. The result is the ``ladder_block`` of the
contract, validated against the full schema as before: the model proposes, code verifies.
"""

from __future__ import annotations

from typing import Any

CONTACTS = ("NO", "NC")
EDGES = ("P", "N")
COMPARISONS = ("EQ", "NE", "GT", "GE", "LT", "LE")
PARALLEL = "OR"
BITS = ("COIL", "SET", "RESET")
TIMERS = ("TON", "TOF")
COUNTERS = ("CTU", "CTD")
MATH = ("ADD", "SUB", "MUL", "DIV")
MOVE = "MOVE"

PLAIN_TYPES = ["BOOL", "INT", "DINT", "REAL", "TIME"]
_LEAVES = [*CONTACTS, *EDGES, *COMPARISONS]
_OUTPUTS = [*BITS, *TIMERS, *COUNTERS, *MATH, MOVE]
_TEXT = {"type": "string"}


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


def _condition(instructions: list[str], inner: dict[str, Any] | None) -> dict[str, Any]:
    properties: dict[str, Any] = {
        "instruction": {"enum": instructions},
        "operand": {**_TEXT, "description": "NO, NC, P, N: the BOOL operand. Otherwise empty."},
        "memory": {**_TEXT, "description": "P, N: its own static BOOL. Otherwise empty."},
        "left": {**_TEXT, "description": "Comparisons: left operand. Otherwise empty."},
        "right": {**_TEXT, "description": "Comparisons: right operand. Otherwise empty."},
    }
    if inner is not None:
        properties["branches"] = {
            "type": "array",
            "items": {"type": "array", "items": inner},
            "description": "OR: two or more parallel branches, each a series. Otherwise empty.",
        }
    return _object(properties)


def _variables(types: list[str]) -> dict[str, Any]:
    return {
        "type": "array",
        "items": _object(
            {
                "name": _TEXT,
                "type": {"enum": types},
                "initial": {
                    **_TEXT,
                    "description": 'Initial value as text ("true", "100", "1.5"); empty for none.',
                },
            }
        ),
    }


def generation_schema() -> dict[str, Any]:
    """The schema of a block for the structured output of the model: flat and without options."""
    level2 = _condition(_LEAVES, None)
    level1 = _condition([*_LEAVES, PARALLEL], level2)
    level0 = _condition([*_LEAVES, PARALLEL], level1)
    output = _object(
        {
            "instruction": {"enum": _OUTPUTS},
            "operand": {**_TEXT, "description": "COIL, SET, RESET: the BOOL written. Else empty."},
            "instance": {**_TEXT, "description": "Timers and counters: their static. Else empty."},
            "preset_ms": {"type": "integer", "description": "TON, TOF: milliseconds. Else 0."},
            "preset": {"type": "integer", "description": "CTU, CTD: the preset count. Else 0."},
            "reset": {**_TEXT, "description": "CTU, CTD: the BOOL reset operand. Else empty."},
            "in1": {**_TEXT, "description": "ADD, SUB, MUL, DIV: first operand. Else empty."},
            "in2": {**_TEXT, "description": "ADD, SUB, MUL, DIV: second operand. Else empty."},
            "in": {**_TEXT, "description": "MOVE: the source. Else empty."},
            "out": {**_TEXT, "description": "ADD, SUB, MUL, DIV, MOVE: the result. Else empty."},
        }
    )
    return _object(
        {
            "name": _TEXT,
            "description": _TEXT,
            "interface": _object(
                {
                    "inputs": _variables(PLAIN_TYPES),
                    "outputs": _variables(PLAIN_TYPES),
                    "statics": _variables([*PLAIN_TYPES, "TIMER", "COUNTER"]),
                }
            ),
            "networks": {
                "type": "array",
                "items": _object(
                    {
                        "title": _TEXT,
                        "conditions": {"type": "array", "items": level0},
                        "outputs": {"type": "array", "items": output},
                    }
                ),
            },
        }
    )


# ---------------------------------------------------------------------- flat -> contract


def _initial(kind: str, text: Any) -> Any:
    """The initial value of a variable from its text; unreadable text is kept for the contract."""
    if not isinstance(text, str):
        return text
    value = text.strip()
    try:
        if kind == "BOOL":
            return {"true": True, "false": False}[value.lower()]
        if kind == "REAL":
            return float(value)
        return int(value)
    except KeyError, ValueError:
        return text


def _variable(item: dict[str, Any]) -> dict[str, Any]:
    variable = {"name": item.get("name"), "type": item.get("type")}
    initial = item.get("initial", "")
    if initial not in ("", None):
        variable["initial"] = _initial(str(item.get("type")), initial)
    return variable


def _contract_condition(item: dict[str, Any]) -> dict[str, Any]:
    instruction = item.get("instruction")
    if instruction == PARALLEL:
        return {
            "instruction": instruction,
            "branches": [
                [_contract_condition(condition) for condition in branch]
                for branch in item.get("branches", [])
            ],
        }
    if instruction in COMPARISONS:
        return {"instruction": instruction, "left": item.get("left"), "right": item.get("right")}
    if instruction in EDGES:
        return {
            "instruction": instruction,
            "operand": item.get("operand"),
            "memory": item.get("memory"),
        }
    return {"instruction": instruction, "operand": item.get("operand")}


def _contract_output(item: dict[str, Any]) -> dict[str, Any]:
    instruction = item.get("instruction")
    if instruction in TIMERS:
        return {
            "instruction": instruction,
            "instance": item.get("instance"),
            "preset_ms": item.get("preset_ms"),
        }
    if instruction in COUNTERS:
        return {
            "instruction": instruction,
            "instance": item.get("instance"),
            "preset": item.get("preset"),
            "reset": item.get("reset"),
        }
    if instruction in MATH:
        return {
            "instruction": instruction,
            "in1": item.get("in1"),
            "in2": item.get("in2"),
            "out": item.get("out"),
        }
    if instruction == MOVE:
        return {"instruction": instruction, "in": item.get("in"), "out": item.get("out")}
    # COIL, SET, RESET; an unknown instruction is kept so that the contract rejects it.
    return {"instruction": instruction, "operand": item.get("operand")}


def to_ladder_block(flat: Any) -> Any:
    """The ``ladder_block`` of the contract for a block in the flat format.

    Only the fields each instruction uses are kept. Something that does not have the shape of a
    block comes back unchanged: the contract validation that follows says what is wrong with it.
    """
    try:
        interface = flat["interface"]
        return {
            "name": flat["name"],
            "description": flat["description"],
            "interface": {
                section: [_variable(item) for item in interface[section]]
                for section in ("inputs", "outputs", "statics")
            },
            "networks": [_contract_network(network) for network in flat["networks"]],
        }
    except KeyError, TypeError, AttributeError:
        return flat


def _contract_network(network: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": network["title"],
        "conditions": [_contract_condition(item) for item in network["conditions"]],
        "outputs": [_contract_output(item) for item in network["outputs"]],
    }


# ---------------------------------------------------------------------- contract -> flat


def _flat_condition(item: dict[str, Any], with_branches: bool) -> dict[str, Any]:
    flat: dict[str, Any] = {
        "instruction": item["instruction"],
        "operand": item.get("operand", ""),
        "memory": item.get("memory", ""),
        "left": item.get("left", ""),
        "right": item.get("right", ""),
    }
    if with_branches:
        flat["branches"] = [
            [_flat_condition(condition, with_branches=_has_inner(branch)) for condition in branch]
            for branch in item.get("branches", [])
        ]
    return flat


def _has_inner(branch: list[dict[str, Any]]) -> bool:
    return any(condition["instruction"] == PARALLEL for condition in branch)


def _flat_initial(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return repr(value)


def to_flat(block: dict[str, Any]) -> dict[str, Any]:
    """A contract block in the flat format: what the model would write for it."""
    return {
        "name": block["name"],
        "description": block["description"],
        "interface": {
            section: [
                {
                    "name": variable["name"],
                    "type": variable["type"],
                    "initial": _flat_initial(variable["initial"]) if "initial" in variable else "",
                }
                for variable in block["interface"][section]
            ]
            for section in ("inputs", "outputs", "statics")
        },
        "networks": [
            {
                "title": network["title"],
                "conditions": [
                    _flat_condition(item, with_branches=True) for item in network["conditions"]
                ],
                "outputs": [
                    {
                        "instruction": item["instruction"],
                        "operand": item.get("operand", ""),
                        "instance": item.get("instance", ""),
                        "preset_ms": item.get("preset_ms", 0),
                        "preset": item.get("preset", 0),
                        "reset": item.get("reset", ""),
                        "in1": item.get("in1", ""),
                        "in2": item.get("in2", ""),
                        "in": item.get("in", ""),
                        "out": item.get("out", ""),
                    }
                    for item in network["outputs"]
                ],
            }
            for network in block["networks"]
        ],
    }


# ---------------------------------------------------------------------- edit proposal (C4)

_NETWORK_LISTS = ("changed_networks", "added_networks", "removed_networks")


def edit_schema() -> dict[str, Any]:
    """The schema of an edit proposal for the structured output of the model.

    The same flat block as ``generation_schema`` plus the networks the model declares it changed.
    When the edit is not possible the model still writes a block (every field is required) and
    code drops it.
    """
    numbers = {"type": "array", "items": {"type": "integer"}}
    return _object(
        {
            "possible": {"type": "boolean"},
            "explanation": _TEXT,
            "changed_networks": {
                **numbers,
                "description": "Numbers (from 1) of the networks of the given block you changed.",
            },
            "added_networks": {
                **numbers,
                "description": "Numbers (from 1) of the new networks, as numbered in your block.",
            },
            "removed_networks": {
                **numbers,
                "description": "Numbers (from 1) of the networks of the given block you removed.",
            },
            "block": generation_schema(),
        }
    )


def to_ladder_edit(flat: Any) -> Any:
    """The ``ladder_edit`` of the contract for an edit in the flat format.

    Something that does not have the shape of an edit comes back unchanged, for the contract
    validation to say what is wrong with it.
    """
    try:
        possible = flat["possible"]
        return {
            "possible": possible,
            "explanation": flat["explanation"],
            **{name: list(flat[name]) for name in _NETWORK_LISTS},
            "block": to_ladder_block(flat["block"]) if possible else None,
        }
    except KeyError, TypeError:
        return flat


def _empty_block() -> dict[str, Any]:
    return {
        "name": "",
        "description": "",
        "interface": {"inputs": [], "outputs": [], "statics": []},
        "networks": [],
    }


def to_flat_edit(edit: dict[str, Any]) -> dict[str, Any]:
    """A contract edit in the flat format: what the model would write for it."""
    block = edit.get("block")
    return {
        "possible": edit["possible"],
        "explanation": edit["explanation"],
        **{name: list(edit[name]) for name in _NETWORK_LISTS},
        "block": to_flat(block) if block else _empty_block(),
    }


# ---------------------------------------------------------------------- one network (C4)


def network_schema() -> dict[str, Any]:
    """The schema of one network for the structured output of the model: the flat network."""
    return generation_schema()["properties"]["networks"]["items"]


def to_ladder_network(flat: Any) -> Any:
    """The network of the contract for a network in the flat format.

    Something that does not have the shape of a network comes back unchanged, for the contract
    validation to say what is wrong with it.
    """
    try:
        return _contract_network(flat)
    except KeyError, TypeError, AttributeError:
        return flat
