"""Shared reading of a neutral Ladder block (``ladder_block``): symbols, operands and walks.

The verifier and the simulator both use it, so that "what an operand is" has one definition.
Network numbers are 1-based, in the order of the block, on both platforms.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

BOOL = "BOOL"
TIMER = "TIMER"
COUNTER = "COUNTER"

# Families of numeric types: the operands of one instruction must share one.
INTEGER = "integer"
REAL = "real"
TIME = "time"
FAMILY = {"INT": INTEGER, "DINT": INTEGER, "REAL": REAL, "TIME": TIME}

CONTACTS = ("NO", "NC")
EDGES = ("P", "N")
COMPARISONS = ("EQ", "NE", "GT", "GE", "LT", "LE")
PARALLEL = "OR"
BITS = ("COIL", "SET", "RESET")
TIMERS = ("TON", "TOF")
COUNTERS = ("CTU", "CTD")
MATH = ("ADD", "SUB", "MUL", "DIV")
MOVE = "MOVE"

# Members of an instance that other instructions may read, and their type.
MEMBERS = {
    TIMER: {"Q": BOOL, "ET": "TIME"},
    COUNTER: {"Q": BOOL, "CV": "INT"},
}

_LITERAL = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")

SECTIONS = ("inputs", "outputs", "statics")


@dataclass(frozen=True)
class Variable:
    """One declared variable and the section of the interface it belongs to."""

    name: str
    type: str
    section: str
    initial: bool | int | float | None = None


@dataclass(frozen=True)
class Operand:
    """An operand as written in the block, resolved against the interface.

    ``type`` is None when the operand is not declared (or its member does not exist);
    ``literal`` holds the number of a literal operand.
    """

    text: str
    type: str | None = None
    variable: Variable | None = None
    member: str | None = None
    literal: int | float | None = None

    @property
    def is_literal(self) -> bool:
        return self.literal is not None

    @property
    def family(self) -> str | None:
        """Numeric family of a declared numeric operand; None for BOOL, instances and unknowns."""
        return FAMILY.get(self.type or "")


class Symbols:
    """The variables of a block, looked up without regard to case."""

    def __init__(self, block: dict[str, Any]) -> None:
        self.variables: list[Variable] = [
            Variable(item["name"], item["type"], section, item.get("initial"))
            for section in SECTIONS
            for item in block["interface"][section]
        ]
        self._by_name: dict[str, Variable] = {}
        for variable in self.variables:
            self._by_name.setdefault(variable.name.lower(), variable)

    def get(self, name: str) -> Variable | None:
        return self._by_name.get(name.lower())

    def resolve(self, text: str) -> Operand:
        """Resolve a variable, a member of an instance (``Retardo.Q``) or a numeric literal."""
        if _LITERAL.match(text):
            return Operand(text, literal=float(text) if "." in text else int(text))
        name, _, member = text.partition(".")
        variable = self.get(name)
        if variable is None:
            return Operand(text)
        if not member:
            return Operand(text, type=variable.type, variable=variable)
        member_type = MEMBERS.get(variable.type, {}).get(member.upper())
        return Operand(text, type=member_type, variable=variable, member=member.upper())


def walk_conditions(conditions: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Every contact, edge and comparison of a series, descending into parallel branches."""
    for condition in conditions:
        if condition["instruction"] == PARALLEL:
            for branch in condition["branches"]:
                yield from walk_conditions(branch)
        else:
            yield condition


def read_operands(condition: dict[str, Any]) -> list[str]:
    """The operands a condition reads."""
    instruction = condition["instruction"]
    if instruction in COMPARISONS:
        return [condition["left"], condition["right"]]
    return [condition["operand"]]


def output_reads(output: dict[str, Any]) -> list[str]:
    """The operands an output instruction reads."""
    instruction = output["instruction"]
    if instruction in COUNTERS:
        return [output["reset"]]
    if instruction in MATH:
        return [output["in1"], output["in2"]]
    if instruction == MOVE:
        return [output["in"]]
    return []


def output_target(output: dict[str, Any]) -> str:
    """The variable an output instruction writes: its operand, its instance or its result."""
    instruction = output["instruction"]
    if instruction in BITS:
        return output["operand"]
    if instruction in TIMERS or instruction in COUNTERS:
        return output["instance"]
    return output["out"]
