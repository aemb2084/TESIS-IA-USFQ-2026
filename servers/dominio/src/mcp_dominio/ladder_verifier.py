"""Verifier of a neutral Ladder block: what the JSON Schema cannot check.

"The model proposes; code verifies": before a block reaches the engineering software, this
module checks that every operand is declared, that each instruction gets operands of its
types, that names are valid for the target platform, that each timer and counter has an
instance of its own, that outputs are written and that inputs are not. Errors use the common
format (``plc_error``) with the block and the 1-based network, kind ``syntax``.

The reserved words are this project's own lists; they were not measured against the software,
so a name they miss is still caught later by the importer or the compiler.
"""

from __future__ import annotations

from typing import Any

import plc_contract
from mcp_dominio import ladder, messages
from mcp_dominio.ladder import Operand, Symbols

SOURCE = "verifier"
PLATFORMS = ("tia", "logix")

_COMMON_RESERVED = {
    "BOOL", "INT", "DINT", "REAL", "TIME", "TIMER", "COUNTER", "TRUE", "FALSE",
    "TON", "TOF", "CTU", "CTD", "AND", "OR", "NOT", "XOR", "MOD",
    "IF", "THEN", "ELSE", "ELSIF", "END_IF", "FOR", "TO", "DO", "END_FOR",
    "WHILE", "END_WHILE", "REPEAT", "UNTIL", "END_REPEAT", "CASE", "OF", "END_CASE",
    "RETURN", "EXIT",
}  # fmt: skip
RESERVED = {
    "tia": _COMMON_RESERVED
    | {
        "EN", "ENO", "VAR", "END_VAR", "VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT", "VAR_TEMP",
        "FUNCTION", "FUNCTION_BLOCK", "END_FUNCTION", "END_FUNCTION_BLOCK", "ORGANIZATION_BLOCK",
        "DATA_BLOCK", "BEGIN", "STRUCT", "END_STRUCT", "ARRAY", "BYTE", "WORD", "DWORD",
        "SINT", "USINT", "UINT", "UDINT", "LINT", "ULINT", "LREAL", "CHAR", "STRING", "DATE",
        "TON_TIME", "TOF_TIME", "TP_TIME", "CTU_INT", "CTD_INT", "MOVE", "ADD", "SUB", "MUL",
        "DIV", "GOTO", "CONTINUE", "VOID", "AT", "BY", "CONSTANT", "RETAIN",
    },
    "logix": _COMMON_RESERVED
    | {
        "ENABLEIN", "ENABLEOUT", "XIC", "XIO", "OTE", "OTL", "OTU", "ONS", "OSR", "OSF",
        "RES", "RTO", "CTUD", "MOV", "ADD", "SUB", "MUL", "DIV", "EQU", "NEQ", "GRT", "GEQ",
        "LES", "LEQ", "LIM", "CPT", "CMP", "JSR", "RET", "SBR", "JMP", "LBL", "NOP", "AFI",
        "MCR", "TND", "COP", "CPS", "FLL", "CLR", "NEG", "ABS", "SQR", "SINT", "LINT", "LREAL",
        "STRING", "CONTROL", "MESSAGE", "PID", "ALARM", "AXIS", "GSV", "SSV", "S", "THIS",
    },
}  # fmt: skip


class _Report:
    """Collects errors and warnings in the common error format."""

    def __init__(self, platform: str, block_name: str) -> None:
        self._platform = platform
        self._block = block_name
        self.errors: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []

    def _entry(self, message: str, network: int | None) -> dict[str, Any]:
        location: dict[str, Any] = {"block": self._block}
        if network is not None:
            location["network"] = network
        return {
            "platform": self._platform,
            "location": location,
            "kind": "syntax",
            "message": message,
            "original_message": "",
        }

    def error(self, message: str, network: int | None = None) -> None:
        self.errors.append(self._entry(message, network))

    def warning(self, message: str, network: int | None = None) -> None:
        self.warnings.append(self._entry(message, network))


def verify_ladder_block(platform: str, block: Any) -> dict[str, Any]:
    """Check ``block`` for ``platform``: ``valid``, ``errors``, ``warnings`` and ``source``."""
    if platform not in PLATFORMS:
        return _result(
            [
                {
                    "platform": "tia",
                    "location": {},
                    "kind": "other",
                    "message": messages.LADDER_UNKNOWN_PLATFORM.format(platform=platform),
                    "original_message": "",
                }
            ],
            [],
        )
    name = block.get("name", "") if isinstance(block, dict) else ""
    report = _Report(platform, name if isinstance(name, str) else "")
    contract = plc_contract.validate("ladder_block", block)
    if contract:
        # A block with the wrong shape cannot be read by the rules below.
        for issue in contract:
            report.error(messages.LADDER_CONTRACT.format(path=issue.path, detail=issue.message))
        return _result(report.errors, report.warnings)

    _check_block(platform, block, report)
    return _result(report.errors, report.warnings)


def structural_errors(block: dict[str, Any]) -> list[dict[str, Any]]:
    """The errors of a block that do not depend on the platform (no reserved words).

    For callers that already validated the contract, such as the simulator.
    """
    report = _Report("tia", block["name"])
    _check_block(None, block, report)
    return report.errors


def _check_block(platform: str | None, block: dict[str, Any], report: _Report) -> None:
    symbols = Symbols(block)
    _check_names(platform, block, symbols, report)
    _check_initial_values(symbols, report)
    used: set[str] = set()
    written: dict[str, list[tuple[int, str]]] = {}
    instances: dict[str, int] = {}
    memories: dict[str, int] = {}
    for number, network in enumerate(block["networks"], start=1):
        for condition in ladder.walk_conditions(network["conditions"]):
            _check_condition(condition, number, symbols, report, used, memories)
        for output in network["outputs"]:
            _check_output(output, number, symbols, report, used, written, instances)
    _check_interface_use(symbols, report, used, written)


def _result(errors: list[dict[str, Any]], warnings: list[dict[str, Any]]) -> dict[str, Any]:
    return {"valid": not errors, "errors": errors, "warnings": warnings, "source": SOURCE}


def _check_names(
    platform: str | None, block: dict[str, Any], symbols: Symbols, report: _Report
) -> None:
    reserved = RESERVED[platform] if platform else set()
    if block["name"].upper() in reserved:
        report.error(
            messages.LADDER_RESERVED.format(name=block["name"], platform_name=_name(platform or ""))
        )
    seen: set[str] = set()
    for variable in symbols.variables:
        key = variable.name.lower()
        if key in seen:
            report.error(messages.LADDER_DUPLICATE_NAME.format(name=variable.name))
        seen.add(key)
        if key == block["name"].lower():
            report.error(messages.LADDER_NAME_OF_BLOCK.format(name=variable.name))
        if variable.name.upper() in reserved:
            report.error(
                messages.LADDER_RESERVED.format(
                    name=variable.name, platform_name=_name(platform or "")
                )
            )
        if variable.type in (ladder.TIMER, ladder.COUNTER) and variable.section != "statics":
            report.error(messages.LADDER_INSTANCE_SECTION.format(name=variable.name))


def _check_initial_values(symbols: Symbols, report: _Report) -> None:
    for variable in symbols.variables:
        initial = variable.initial
        if initial is None:
            continue
        if variable.type == ladder.BOOL:
            right = isinstance(initial, bool)
        elif variable.type in (ladder.TIMER, ladder.COUNTER):
            right = False
        elif ladder.FAMILY[variable.type] == ladder.REAL:
            right = not isinstance(initial, bool)
        else:
            right = not isinstance(initial, bool) and float(initial).is_integer()
        if not right:
            report.error(
                messages.LADDER_INITIAL.format(
                    name=variable.name, type=variable.type, value=initial
                )
            )


def _declared(
    text: str, number: int, symbols: Symbols, report: _Report, used: set[str]
) -> Operand | None:
    """Resolve an operand; reports and returns None when it is not declared."""
    operand = symbols.resolve(text)
    if operand.is_literal:
        return operand
    if operand.variable is None:
        report.error(messages.LADDER_UNDECLARED.format(operand=text), number)
        return None
    used.add(operand.variable.name.lower())
    if operand.type is None:
        report.error(
            messages.LADDER_NO_MEMBER.format(
                operand=text, name=operand.variable.name, type=operand.variable.type
            ),
            number,
        )
        return None
    return operand


def _expect_bool(
    instruction: str, text: str, number: int, symbols: Symbols, report: _Report, used: set[str]
) -> Operand | None:
    operand = _declared(text, number, symbols, report, used)
    if operand is None:
        return None
    if operand.is_literal or operand.type != ladder.BOOL:
        report.error(
            messages.LADDER_TYPE.format(
                instruction=instruction,
                operand=text,
                expected=ladder.BOOL,
                found=_found(operand),
            ),
            number,
        )
        return None
    return operand


def _check_numeric(
    instruction: str,
    texts: list[str],
    number: int,
    symbols: Symbols,
    report: _Report,
    used: set[str],
) -> None:
    """All the operands of a comparison or a calculation are numbers of one family."""
    operands = [_declared(text, number, symbols, report, used) for text in texts]
    if any(operand is None for operand in operands):
        return
    resolved = [operand for operand in operands if operand is not None]
    variables = [operand for operand in resolved if not operand.is_literal]
    for operand in variables:
        if operand.family is None:
            report.error(
                messages.LADDER_TYPE.format(
                    instruction=instruction,
                    operand=operand.text,
                    expected=messages.LADDER_NUMERIC,
                    found=_found(operand),
                ),
                number,
            )
            return
    if not variables:
        report.error(messages.LADDER_ONLY_LITERALS.format(instruction=instruction), number)
        return
    family = variables[0].family
    reference = variables[0]
    for operand in resolved[:]:
        if operand.is_literal:
            if isinstance(operand.literal, float) and family != ladder.REAL:
                report.error(
                    messages.LADDER_DECIMAL_LITERAL.format(
                        instruction=instruction,
                        operand=operand.text,
                        other=reference.text,
                        type=reference.type,
                    ),
                    number,
                )
                return
        elif operand.family != family:
            report.error(
                messages.LADDER_MIXED.format(
                    instruction=instruction,
                    operand=operand.text,
                    found=operand.type,
                    other=reference.text,
                    type=reference.type,
                ),
                number,
            )
            return


def _check_condition(
    condition: dict[str, Any],
    number: int,
    symbols: Symbols,
    report: _Report,
    used: set[str],
    memories: dict[str, int],
) -> None:
    instruction = condition["instruction"]
    if instruction in ladder.COMPARISONS:
        _check_numeric(instruction, ladder.read_operands(condition), number, symbols, report, used)
        return
    _expect_bool(instruction, condition["operand"], number, symbols, report, used)
    if instruction in ladder.EDGES:
        memory = symbols.resolve(condition["memory"])
        variable = memory.variable
        if variable is None:
            report.error(messages.LADDER_UNDECLARED.format(operand=condition["memory"]), number)
            return
        used.add(variable.name.lower())
        if memory.member or variable.type != ladder.BOOL or variable.section != "statics":
            report.error(
                messages.LADDER_EDGE_MEMORY.format(
                    instruction=instruction, name=condition["memory"]
                ),
                number,
            )
            return
        key = variable.name.lower()
        if key in memories:
            report.error(
                messages.LADDER_SHARED_MEMORY.format(name=variable.name, network=memories[key]),
                number,
            )
        memories.setdefault(key, number)


def _check_output(
    output: dict[str, Any],
    number: int,
    symbols: Symbols,
    report: _Report,
    used: set[str],
    written: dict[str, list[tuple[int, str]]],
    instances: dict[str, int],
) -> None:
    instruction = output["instruction"]
    target_text = ladder.output_target(output)
    target = symbols.get(target_text)
    if target is None:
        report.error(messages.LADDER_UNDECLARED.format(operand=target_text), number)
    else:
        used.add(target.name.lower())

    if instruction in ladder.BITS:
        if target is not None:
            if target.type != ladder.BOOL:
                report.error(
                    messages.LADDER_TYPE.format(
                        instruction=instruction,
                        operand=target.name,
                        expected=ladder.BOOL,
                        found=target.type,
                    ),
                    number,
                )
            else:
                _record_write(target, instruction, number, report, written)
        return

    if instruction in ladder.TIMERS or instruction in ladder.COUNTERS:
        expected = ladder.TIMER if instruction in ladder.TIMERS else ladder.COUNTER
        if target is not None:
            if target.type != expected or target.section != "statics":
                report.error(
                    messages.LADDER_INSTANCE_TYPE.format(
                        instruction=instruction, name=target.name, expected=expected
                    ),
                    number,
                )
            else:
                key = target.name.lower()
                if key in instances:
                    report.error(
                        messages.LADDER_SHARED_INSTANCE.format(
                            name=target.name, network=instances[key]
                        ),
                        number,
                    )
                instances.setdefault(key, number)
        if instruction in ladder.COUNTERS:
            _expect_bool(instruction, output["reset"], number, symbols, report, used)
        return

    # ADD, SUB, MUL, DIV and MOVE: numbers of one family, into a variable that is not an input.
    texts = ladder.output_reads(output)
    if target is None:
        for text in texts:
            _declared(text, number, symbols, report, used)
        return
    _check_numeric(instruction, [*texts, target.name], number, symbols, report, used)
    if ladder.FAMILY.get(target.type) is not None:
        _record_write(target, instruction, number, report, written)


def _record_write(
    target: ladder.Variable,
    instruction: str,
    number: int,
    report: _Report,
    written: dict[str, list[tuple[int, str]]],
) -> None:
    if target.section == "inputs":
        report.error(
            messages.LADDER_INPUT_WRITTEN.format(name=target.name, instruction=instruction), number
        )
        return
    writes = written.setdefault(target.name.lower(), [])
    if instruction == "COIL" and any(
        before == "COIL" and network != number for network, before in writes
    ):
        report.warning(
            messages.LADDER_COIL_TWICE.format(
                name=target.name, network=next(n for n, b in writes if b == "COIL")
            ),
            number,
        )
    writes.append((number, instruction))


def _check_interface_use(
    symbols: Symbols,
    report: _Report,
    used: set[str],
    written: dict[str, list[tuple[int, str]]],
) -> None:
    for variable in symbols.variables:
        key = variable.name.lower()
        if variable.section == "outputs" and key not in written:
            report.error(messages.LADDER_OUTPUT_NOT_WRITTEN.format(name=variable.name))
        elif key not in used:
            report.warning(messages.LADDER_UNUSED.format(name=variable.name))


def _found(operand: Operand) -> str:
    if operand.is_literal:
        return messages.LADDER_LITERAL
    return operand.type or ""


def _name(platform: str) -> str:
    return messages.PLATFORM_NAMES[platform]
