"""Scan-cycle interpreter of the neutral Ladder block: functional correctness in code.

"It compiles" does not mean "it does what was asked". This module runs a block against a test
(``ladder_test``): steps on virtual time that set inputs and state the values expected afterwards.

It executes the semantics of the neutral model, written once in ``eval/README.md``, not the
firmware of a CPU: it is a simulation of the intermediate model, and a difference between that
semantics and TIA Portal or Studio 5000 is not detected here.

Semantics in short:

- one scan evaluates the networks in order, once; a write is seen at once by what follows;
- the inputs only change at the start of a step and keep their value otherwise;
- a step sets its inputs, runs one scan with no time elapsed and then one scan per ``scan_ms``
  until ``advance_ms`` has passed; the expected values are compared after the last scan;
- timers count virtual milliseconds; counters and edges react to the change of their rung
  between two scans.
"""

from __future__ import annotations

import math
from typing import Any

import plc_contract
from mcp_dominio import ladder, ladder_verifier, messages
from mcp_dominio.ladder import Symbols

SOURCE = "simulation"
DEFAULT_SCAN_MS = 10
INT_MIN, INT_MAX = -32768, 32767
REAL_TOLERANCE = 1e-6


class _ExecutionError(Exception):
    """Something a controller would fault on, with the 1-based network where it happened."""

    def __init__(self, network: int, message: str) -> None:
        super().__init__(message)
        self.network = network
        self.message = message


def _wrap(value: int, bits: int) -> int:
    """Two's-complement wrap-around of an integer result, as both controllers do."""
    half = 1 << (bits - 1)
    return (value + half) % (1 << bits) - half


class _Machine:
    """The state of one block instance and the execution of its scans."""

    def __init__(self, block: dict[str, Any]) -> None:
        self.block = block
        self.symbols = Symbols(block)
        self.values: dict[str, Any] = {}
        self.timers: dict[str, dict[str, Any]] = {}
        self.counters: dict[str, dict[str, Any]] = {}
        for variable in self.symbols.variables:
            key = variable.name.lower()
            if variable.type == ladder.TIMER:
                self.timers[key] = {"in": False, "et": 0, "q": False}
            elif variable.type == ladder.COUNTER:
                self.counters[key] = {"edge": False, "cv": 0, "q": False}
            elif variable.type == ladder.BOOL:
                self.values[key] = bool(variable.initial) if variable.initial is not None else False
            elif ladder.FAMILY[variable.type] == ladder.REAL:
                self.values[key] = float(variable.initial or 0.0)
            else:
                self.values[key] = int(variable.initial or 0)

    # -- reading and writing ------------------------------------------------------------------

    def read(self, text: str) -> Any:
        operand = self.symbols.resolve(text)
        if operand.is_literal:
            return operand.literal
        assert operand.variable is not None
        key = operand.variable.name.lower()
        if operand.member is None:
            return self.values[key]
        if operand.variable.type == ladder.TIMER:
            return self.timers[key]["q" if operand.member == "Q" else "et"]
        return self.counters[key]["q" if operand.member == "Q" else "cv"]

    def write(self, name: str, value: Any) -> None:
        variable = self.symbols.get(name)
        assert variable is not None
        if variable.type == ladder.BOOL:
            stored: Any = bool(value)
        elif variable.type == "INT":
            stored = _wrap(int(value), 16)
        elif ladder.FAMILY[variable.type] == ladder.REAL:
            stored = float(value)
        else:
            stored = _wrap(int(value), 32)
        self.values[variable.name.lower()] = stored

    # -- one scan -----------------------------------------------------------------------------

    def scan(self, elapsed_ms: int) -> None:
        for number, network in enumerate(self.block["networks"], start=1):
            power = self._series(network["conditions"])
            for output in network["outputs"]:
                self._output(output, power, elapsed_ms, number)

    def _series(self, conditions: list[dict[str, Any]]) -> bool:
        power = True
        for condition in conditions:
            # Every condition is evaluated, also without power: an edge memory is always updated.
            power = self._condition(condition) and power
        return power

    def _condition(self, condition: dict[str, Any]) -> bool:
        instruction = condition["instruction"]
        if instruction == ladder.PARALLEL:
            return any([self._series(branch) for branch in condition["branches"]])
        if instruction in ladder.COMPARISONS:
            left, right = self.read(condition["left"]), self.read(condition["right"])
            return {
                "EQ": left == right,
                "NE": left != right,
                "GT": left > right,
                "GE": left >= right,
                "LT": left < right,
                "LE": left <= right,
            }[instruction]
        value = bool(self.read(condition["operand"]))
        if instruction == "NO":
            return value
        if instruction == "NC":
            return not value
        memory = condition["memory"].lower()
        before = bool(self.values[memory])
        self.values[memory] = value
        return value and not before if instruction == "P" else before and not value

    def _output(self, output: dict[str, Any], power: bool, elapsed_ms: int, number: int) -> None:
        instruction = output["instruction"]
        if instruction == "COIL":
            self.write(output["operand"], power)
        elif instruction == "SET":
            if power:
                self.write(output["operand"], True)
        elif instruction == "RESET":
            if power:
                self.write(output["operand"], False)
        elif instruction in ladder.TIMERS:
            self._timer(
                instruction,
                self.timers[output["instance"].lower()],
                power,
                elapsed_ms,
                output["preset_ms"],
            )
        elif instruction in ladder.COUNTERS:
            self._counter(instruction, self.counters[output["instance"].lower()], power, output)
        elif power and instruction == ladder.MOVE:
            self.write(output["out"], self.read(output["in"]))
        elif power:
            self.write(output["out"], self._calculate(instruction, output, number))

    @staticmethod
    def _timer(
        instruction: str, timer: dict[str, Any], power: bool, elapsed_ms: int, preset: int
    ) -> None:
        if instruction == "TON":
            if not power:
                timer["et"] = 0
            elif timer["in"]:
                timer["et"] = min(timer["et"] + elapsed_ms, preset)
            else:
                timer["et"] = 0  # the scan of the rising edge starts the count
            timer["q"] = power and timer["et"] >= preset
        elif power:
            timer["et"], timer["q"] = 0, True
        elif timer["q"]:
            # Off delay: the output holds until the preset has passed since the rung went false.
            timer["et"] = 0 if timer["in"] else min(timer["et"] + elapsed_ms, preset)
            timer["q"] = timer["et"] < preset
        timer["in"] = power

    def _counter(
        self, instruction: str, counter: dict[str, Any], power: bool, output: dict[str, Any]
    ) -> None:
        rising = power and not counter["edge"]
        counter["edge"] = power
        reset = bool(self.read(output["reset"]))
        if instruction == "CTU":
            if rising and counter["cv"] < INT_MAX:
                counter["cv"] += 1
            if reset:
                counter["cv"] = 0  # the reset wins over the count
            counter["q"] = counter["cv"] >= output["preset"]
        else:
            if rising and counter["cv"] > INT_MIN:
                counter["cv"] -= 1
            if reset:
                counter["cv"] = output["preset"]  # "reset" loads the preset of a count-down
            counter["q"] = counter["cv"] <= 0

    def _calculate(self, instruction: str, output: dict[str, Any], number: int) -> Any:
        left, right = self.read(output["in1"]), self.read(output["in2"])
        target = self.symbols.get(output["out"])
        assert target is not None
        real = ladder.FAMILY[target.type] == ladder.REAL
        if instruction == "ADD":
            return left + right
        if instruction == "SUB":
            return left - right
        if instruction == "MUL":
            return left * right
        if right == 0:
            raise _ExecutionError(number, messages.SIM_DIVISION_BY_ZERO.format(network=number))
        if real:
            return left / right
        quotient = abs(int(left)) // abs(int(right))  # integer division truncates toward zero
        return quotient if (left >= 0) == (right >= 0) else -quotient


def simulate_ladder_block(block: Any, test: Any) -> dict[str, Any]:
    """Run ``test`` against ``block``: per step, the differences between expected and obtained."""
    for schema, instance, text in (
        ("ladder_block", block, messages.LADDER_CONTRACT),
        ("ladder_test", test, messages.SIM_TEST_CONTRACT),
    ):
        issues = plc_contract.validate(schema, instance)
        if issues:
            return _failed(text.format(path=issues[0].path, detail=issues[0].message))
    structural = ladder_verifier.structural_errors(block)
    if structural:
        return _failed(messages.SIM_BLOCK_NOT_VALID.format(detail=structural[0]["message"]))

    machine = _Machine(block)
    problem = _check_test(machine.symbols, test)
    if problem:
        return _failed(problem)

    scan_ms = test.get("scan_ms", DEFAULT_SCAN_MS)
    steps: list[dict[str, Any]] = []
    for index, step in enumerate(test["steps"]):
        for name, value in step["inputs"].items():
            machine.write(name, value)
        try:
            machine.scan(0)
            remaining = step["advance_ms"]
            while remaining > 0:
                elapsed = min(scan_ms, remaining)
                machine.scan(elapsed)
                remaining -= elapsed
        except _ExecutionError as error:
            return {
                "passed": False,
                "steps": steps,
                "error": {"step": index, "network": error.network, "message": error.message},
                "source": SOURCE,
            }
        differences = [
            {"variable": name, "expected": expected, "actual": actual}
            for name, expected in step["expected"].items()
            if not _same(expected, actual := machine.read(name))
        ]
        steps.append({"index": index, "matches": not differences, "differences": differences})
    return {
        "passed": all(item["matches"] for item in steps),
        "steps": steps,
        "error": None,
        "source": SOURCE,
    }


def _failed(message: str) -> dict[str, Any]:
    return {"passed": False, "steps": [], "error": {"message": message}, "source": SOURCE}


def _same(expected: Any, actual: Any) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    return math.isclose(
        float(expected), float(actual), rel_tol=REAL_TOLERANCE, abs_tol=REAL_TOLERANCE
    )


def _check_test(symbols: Symbols, test: dict[str, Any]) -> str | None:
    """A test that names something the block does not have, or gives a value of another type."""
    for index, step in enumerate(test["steps"]):
        for name, value in step["inputs"].items():
            variable = symbols.get(name)
            if variable is None or variable.section != "inputs" or "." in name:
                return messages.SIM_NOT_AN_INPUT.format(step=index, name=name)
            if isinstance(value, bool) != (variable.type == ladder.BOOL):
                return messages.SIM_WRONG_VALUE.format(step=index, name=name, type=variable.type)
        for name, value in step["expected"].items():
            operand = symbols.resolve(name)
            if (
                operand.is_literal
                or operand.type is None
                or operand.type in (ladder.TIMER, ladder.COUNTER)
            ):
                return messages.SIM_UNKNOWN_VARIABLE.format(step=index, name=name)
            if isinstance(value, bool) != (operand.type == ladder.BOOL):
                return messages.SIM_WRONG_VALUE.format(step=index, name=name, type=operand.type)
    return None
