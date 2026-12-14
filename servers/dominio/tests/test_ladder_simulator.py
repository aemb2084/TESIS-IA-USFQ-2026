"""TESIS-TASK-C5-SIMULADOR: the scan-cycle interpreter of the neutral Ladder block.

One test per instruction, plus the four scenarios of the backlog: start-stop, a timer on virtual
time, a wrong block detected, and an execution error that comes back as data.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

import plc_contract
from mcp_dominio.ladder_simulator import simulate_ladder_block

FIXTURES = Path(plc_contract.SCHEMAS_DIR) / "fixtures"


def block_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / "ladder_block" / "valid" / f"{name}.json").read_text("utf-8"))


def case_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / "ladder_test" / "valid" / f"{name}.json").read_text("utf-8"))


def step(inputs: dict[str, Any], expected: dict[str, Any], advance_ms: int = 0) -> dict[str, Any]:
    return {"advance_ms": advance_ms, "inputs": inputs, "expected": expected}


def run(
    block: dict[str, Any], *steps: dict[str, Any], scan_ms: int | None = None
) -> dict[str, Any]:
    test: dict[str, Any] = {"steps": list(steps)}
    if scan_ms is not None:
        test["scan_ms"] = scan_ms
    return simulate_ladder_block(block, test)


def passes(block: dict[str, Any], *steps: dict[str, Any]) -> None:
    result = run(block, *steps)
    assert result["error"] is None, result["error"]
    assert result["passed"], [item for item in result["steps"] if not item["matches"]]


def var(name: str, kind: str, initial: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"name": name, "type": kind}
    if initial is not None:
        out["initial"] = initial
    return out


def net(conditions: list[dict[str, Any]], *outputs: dict[str, Any]) -> dict[str, Any]:
    return {"title": "Red", "conditions": conditions, "outputs": list(outputs)}


def no(operand: str) -> dict[str, Any]:
    return {"instruction": "NO", "operand": operand}


def nc(operand: str) -> dict[str, Any]:
    return {"instruction": "NC", "operand": operand}


def coil(operand: str) -> dict[str, Any]:
    return {"instruction": "COIL", "operand": operand}


def bench(*networks: dict[str, Any], statics: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """A block over a fixed interface: two BOOL inputs, two numbers, and a few outputs."""
    return {
        "name": "Banco",
        "description": "Bloque de prueba.",
        "interface": {
            "inputs": [var("A", "BOOL"), var("B", "BOOL"), var("N", "INT"), var("X", "REAL")],
            "outputs": [var("Y", "BOOL"), var("Z", "BOOL"), var("R", "INT"), var("F", "REAL")],
            "statics": statics or [],
        },
        "networks": list(networks),
    }


# Every output of the bench is written, so that the verifier accepts the block.
DEFAULTS = [
    net([], {"instruction": "MOVE", "in": "0", "out": "R"}),
    net([], {"instruction": "MOVE", "in": "0", "out": "F"}),
    net([nc("A"), no("A")], coil("Y")),
    net([nc("A"), no("A")], coil("Z")),
]


def with_defaults(*networks: dict[str, Any], statics: list[dict[str, Any]] | None = None):
    written = {
        output.get("operand") or output.get("out")
        for network in networks
        for output in network["outputs"]
    }
    defaults = [
        default
        for default in DEFAULTS
        if (default["outputs"][0].get("operand") or default["outputs"][0].get("out")) not in written
    ]
    return bench(*defaults, *networks, statics=statics)


# --- Scenarios of the backlog ---------------------------------------------------------------


def test_scenario1_start_stop_latches_and_releases() -> None:
    result = simulate_ladder_block(block_fixture("arranque_paro"), case_fixture("arranque_paro"))

    assert result["error"] is None
    assert result["passed"] is True
    assert [item["matches"] for item in result["steps"]] == [True, True, True, True]
    assert result["source"] == "simulation"


def test_scenario2_a_five_second_timer_on_virtual_time() -> None:
    block = block_fixture("temporizador")

    result = run(
        block,
        step({"Arranque": True}, {"Motor": False}, advance_ms=4900),
        step({}, {"Motor": True}, advance_ms=200),
    )

    assert result["passed"] is True, result


def test_scenario2_the_fixture_of_the_timer_passes() -> None:
    result = simulate_ladder_block(block_fixture("temporizador"), case_fixture("temporizador"))

    assert result["passed"] is True, result


def test_scenario3_a_start_stop_without_latch_is_detected_with_step_and_variable() -> None:
    block = block_fixture("arranque_paro")
    block["networks"][0]["conditions"][0] = no("Arranque")  # the parallel latch branch is gone

    result = simulate_ladder_block(block, case_fixture("arranque_paro"))

    assert result["passed"] is False
    assert result["error"] is None
    failed = [item for item in result["steps"] if not item["matches"]]
    assert [item["index"] for item in failed] == [1]
    assert failed[0]["differences"] == [{"variable": "Motor", "expected": True, "actual": False}]


def test_scenario4_a_division_by_zero_is_a_result_with_the_network_not_an_exception() -> None:
    block = with_defaults(
        net([no("A")], {"instruction": "DIV", "in1": "N", "in2": "N", "out": "R"})
    )

    result = run(block, step({"A": True, "N": 0}, {"R": 0}))

    assert result["passed"] is False
    assert result["error"]["step"] == 0
    assert result["error"]["network"] == len(block["networks"])
    assert "cero" in result["error"]["message"]


# --- Conditions -----------------------------------------------------------------------------


def test_normally_open_and_normally_closed_contacts() -> None:
    block = with_defaults(net([no("A"), nc("B")], coil("Y")))

    passes(
        block,
        step({"A": True, "B": False}, {"Y": True}),
        step({"B": True}, {"Y": False}),
        step({"A": False, "B": False}, {"Y": False}),
    )


def test_parallel_branches_are_an_or_and_nest() -> None:
    passes(
        block_fixture("ramas_anidadas"),
        step({"Auto": True}, {"Permiso": True}),
        step({"Auto": False, "Manual": True}, {"Permiso": False}),
        step({"Remoto": True}, {"Permiso": True}),
        step({"Falla": True}, {"Permiso": False}),
    )


def test_a_network_without_conditions_is_always_energized() -> None:
    passes(with_defaults(net([], coil("Y"))), step({}, {"Y": True}))


def test_a_rising_edge_is_true_for_one_scan() -> None:
    block = with_defaults(
        net(
            [{"instruction": "P", "operand": "A", "memory": "M"}],
            {"instruction": "ADD", "in1": "R", "in2": "1", "out": "R"},
        ),
        statics=[var("M", "BOOL")],
    )
    block["networks"] = [
        network
        for network in block["networks"]
        if network["outputs"][0].get("in") != "0" or network["outputs"][0]["out"] != "R"
    ]

    passes(
        block,
        step({"A": True}, {"R": 1}, advance_ms=100),  # many scans, one edge
        step({"A": False}, {"R": 1}, advance_ms=100),
        step({"A": True}, {"R": 2}),
    )


def test_a_falling_edge_is_true_for_one_scan_and_not_at_start() -> None:
    block = with_defaults(
        net(
            [{"instruction": "N", "operand": "A", "memory": "M"}],
            {"instruction": "ADD", "in1": "R", "in2": "1", "out": "R"},
        ),
        statics=[var("M", "BOOL")],
    )
    block["networks"] = [
        network
        for network in block["networks"]
        if network["outputs"][0].get("in") != "0" or network["outputs"][0]["out"] != "R"
    ]

    passes(
        block,
        step({}, {"R": 0}, advance_ms=50),  # A starts false: that is not a falling edge
        step({"A": True}, {"R": 0}, advance_ms=50),
        step({"A": False}, {"R": 1}, advance_ms=50),
    )


@pytest.mark.parametrize(
    ("instruction", "value", "expected"),
    [
        ("EQ", 5, True), ("EQ", 4, False),
        ("NE", 5, False), ("NE", 4, True),
        ("GT", 6, True), ("GT", 5, False),
        ("GE", 5, True), ("GE", 4, False),
        ("LT", 4, True), ("LT", 5, False),
        ("LE", 5, True), ("LE", 6, False),
    ],
)  # fmt: skip
def test_comparisons(instruction: str, value: int, expected: bool) -> None:
    block = with_defaults(net([{"instruction": instruction, "left": "N", "right": "5"}], coil("Y")))

    passes(block, step({"N": value}, {"Y": expected}))


def test_a_comparison_of_reals() -> None:
    block = block_fixture("comparacion")

    passes(
        block,
        step({"Habilitado": True, "Nivel": 50.0}, {"Bomba": False}),
        step({"Nivel": 19.5}, {"Bomba": True}),
        step({"Nivel": 50.0}, {"Bomba": True}),  # hysteresis: it keeps running
        step({"Nivel": 80.0}, {"Bomba": False}),
    )


# --- Outputs --------------------------------------------------------------------------------


def test_a_coil_follows_the_rung_and_set_and_reset_latch() -> None:
    block = with_defaults(
        net([no("A")], {"instruction": "SET", "operand": "Y"}),
        net([no("B")], {"instruction": "RESET", "operand": "Y"}),
        net([no("A")], coil("Z")),
    )

    passes(
        block,
        step({"A": True}, {"Y": True, "Z": True}),
        step({"A": False}, {"Y": True, "Z": False}),
        step({"B": True}, {"Y": False}),
    )


def test_an_on_delay_timer_counts_while_true_and_restarts_when_false() -> None:
    block = with_defaults(
        net([no("A")], {"instruction": "TON", "instance": "T", "preset_ms": 1000}),
        net([no("T.Q")], coil("Y")),
        statics=[var("T", "TIMER")],
    )

    passes(
        block,
        step({"A": True}, {"Y": False, "T.ET": 600}, advance_ms=600),
        step({"A": False}, {"Y": False, "T.ET": 0}, advance_ms=100),  # released early: it restarts
        step({"A": True}, {"Y": False, "T.ET": 990}, advance_ms=990),
        step({}, {"Y": True, "T.ET": 1000}, advance_ms=500),  # the elapsed time stops at the preset
        step({"A": False}, {"Y": False}, advance_ms=10),
    )


def test_an_off_delay_timer_holds_its_output_after_the_rung_goes_false() -> None:
    block = with_defaults(
        net([no("A")], {"instruction": "TOF", "instance": "T", "preset_ms": 1000}),
        net([no("T.Q")], coil("Y")),
        statics=[var("T", "TIMER")],
    )

    passes(
        block,
        step({}, {"Y": False}, advance_ms=100),
        step({"A": True}, {"Y": True}, advance_ms=100),
        step({"A": False}, {"Y": True}, advance_ms=990),
        step({}, {"Y": False}, advance_ms=20),
        step({"A": True}, {"Y": True}, advance_ms=10),
    )


def test_a_count_up_counts_rising_edges_and_its_reset_wins() -> None:
    block = block_fixture("contador")
    pulses: list[dict[str, Any]] = []
    for count in range(1, 11):
        pulses.append(
            step({"Sensor": True}, {"Piezas": count, "Lote_Completo": count >= 10}, advance_ms=50)
        )
        pulses.append(step({"Sensor": False}, {"Piezas": count}, advance_ms=50))

    passes(
        block,
        *pulses,
        step({"Reinicio": True}, {"Piezas": 0, "Lote_Completo": False}, advance_ms=20),
        step({"Sensor": True}, {"Piezas": 0}, advance_ms=20),  # no count while the reset is true
    )


def test_a_count_down_loads_its_preset_and_reaches_zero() -> None:
    block = with_defaults(
        net([no("A")], {"instruction": "CTD", "instance": "C", "preset": 2, "reset": "B"}),
        net([no("C.Q")], coil("Y")),
        net([], {"instruction": "MOVE", "in": "C.CV", "out": "R"}),
        statics=[var("C", "COUNTER")],
    )
    block["networks"] = [
        network
        for network in block["networks"]
        if network["outputs"][0].get("in") != "0" or network["outputs"][0]["out"] != "R"
    ]

    passes(
        block,
        step({}, {"Y": True, "R": 0}, advance_ms=20),  # the count starts at 0: already "empty"
        step({"B": True}, {"Y": False, "R": 2}, advance_ms=20),
        step({"B": False, "A": True}, {"R": 1, "Y": False}, advance_ms=20),
        step({"A": False}, {"R": 1}, advance_ms=20),
        step({"A": True}, {"R": 0, "Y": True}, advance_ms=20),
    )


@pytest.mark.parametrize(
    ("instruction", "left", "right", "expected"),
    [("ADD", 7, 5, 12), ("SUB", 7, 5, 2), ("MUL", 7, 5, 35), ("DIV", 7, 2, 3), ("DIV", -7, 2, -3)],
)
def test_integer_arithmetic(instruction: str, left: int, right: int, expected: int) -> None:
    block = with_defaults(
        net([no("A")], {"instruction": instruction, "in1": "N", "in2": str(right), "out": "R"})
    )

    passes(block, step({"A": True, "N": left}, {"R": expected}))


def test_an_int_wraps_around_like_in_the_controller() -> None:
    block = with_defaults(
        net([no("A")], {"instruction": "ADD", "in1": "N", "in2": "1", "out": "R"})
    )

    passes(block, step({"A": True, "N": 32767}, {"R": -32768}))


def test_real_arithmetic_and_the_tolerance_of_the_comparison() -> None:
    block = with_defaults(
        net([no("A")], {"instruction": "DIV", "in1": "X", "in2": "3.0", "out": "F"})
    )

    passes(block, step({"A": True, "X": 1.0}, {"F": 0.3333333}))


def test_an_instruction_does_nothing_while_its_rung_is_false() -> None:
    block = with_defaults(net([no("A")], {"instruction": "MOVE", "in": "N", "out": "R"}))
    block["networks"] = [
        network
        for network in block["networks"]
        if network["outputs"][0].get("in") != "0" or network["outputs"][0]["out"] != "R"
    ]

    passes(
        block,
        step({"A": True, "N": 7}, {"R": 7}),
        step({"A": False, "N": 9}, {"R": 7}),
    )


# --- Scan cycle -----------------------------------------------------------------------------


def test_networks_run_in_order_and_a_later_network_sees_the_write_of_an_earlier_one() -> None:
    block = with_defaults(net([no("A")], coil("Y")), net([no("Y")], coil("Z")))

    passes(block, step({"A": True}, {"Y": True, "Z": True}))  # one scan is enough


def test_an_earlier_network_sees_the_write_of_a_later_one_in_the_next_scan() -> None:
    block = with_defaults(net([no("Y")], coil("Z")), net([no("A")], coil("Y")))

    passes(
        block,
        step({"A": True}, {"Y": True, "Z": False}),  # advance 0: exactly one scan
        step({}, {"Z": True}, advance_ms=10),
    )


def test_inputs_keep_their_value_until_a_step_changes_them() -> None:
    passes(
        block_fixture("arranque_paro"),
        step({"Arranque": True}, {"Motor": True}),
        step({}, {"Motor": True}, advance_ms=1000),
    )


def test_initial_values_are_the_state_before_the_first_scan() -> None:
    block = block_fixture("comparacion")

    passes(block, step({}, {"Minimo": 20.0, "Maximo": 80.0, "Bomba": False}))


def test_the_scan_period_can_be_set_by_the_test() -> None:
    block = with_defaults(
        net([no("A")], {"instruction": "TON", "instance": "T", "preset_ms": 100}),
        net([no("T.Q")], coil("Y")),
        statics=[var("T", "TIMER")],
    )

    result = run(block, step({"A": True}, {"T.ET": 95}, advance_ms=95), scan_ms=50)

    assert result["passed"] is True, result


# --- Wrong tests and wrong blocks come back as data ------------------------------------------


def test_a_test_that_sets_something_that_is_not_an_input_is_an_error() -> None:
    result = run(block_fixture("arranque_paro"), step({"Motor": True}, {}))

    assert result["passed"] is False
    assert "Motor" in result["error"]["message"]
    assert result["steps"] == []


def test_a_test_that_expects_a_variable_the_block_does_not_have_is_an_error() -> None:
    result = run(block_fixture("arranque_paro"), step({}, {"Lampara": True}))

    assert "Lampara" in result["error"]["message"]


def test_a_value_of_the_wrong_type_in_the_test_is_an_error() -> None:
    result = run(block_fixture("arranque_paro"), step({"Arranque": 1}, {}))

    assert "Arranque" in result["error"]["message"]


def test_a_test_that_breaks_the_contract_is_an_error() -> None:
    result = simulate_ladder_block(block_fixture("arranque_paro"), {"steps": []})

    assert result["passed"] is False
    assert "/steps" in result["error"]["message"]


def test_a_block_the_verifier_rejects_is_not_simulated() -> None:
    block = copy.deepcopy(block_fixture("arranque_paro"))
    block["networks"][0]["conditions"][1]["operand"] = "Emergencia"

    result = simulate_ladder_block(block, case_fixture("arranque_paro"))

    assert result["passed"] is False
    assert "Emergencia" in result["error"]["message"]


@pytest.mark.parametrize("platform_word", ["XIC", "ENO"])
def test_a_reserved_word_of_one_platform_does_not_stop_the_simulation(platform_word: str) -> None:
    block = block_fixture("arranque_paro")
    block["name"] = platform_word

    assert simulate_ladder_block(block, case_fixture("arranque_paro"))["passed"] is True


def test_every_instruction_of_the_contract_can_be_simulated() -> None:
    result = run(
        block_fixture("todas_las_instrucciones"),
        step({"Marcha": True}, {"Enclavado": True}, advance_ms=5000),
    )

    assert result["error"] is None
    assert result["passed"] is True
