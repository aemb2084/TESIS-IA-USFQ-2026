"""TESIS-TASK-C5-VERIFICADOR: one test per rule of ``verify_ladder_block``.

Scenario 1: correct blocks have no errors. Scenario 2: undeclared operand. Scenario 3:
incompatible type. Scenario 4: a name the target platform does not admit.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

import plc_contract
from mcp_dominio.ladder_verifier import verify_ladder_block

FIXTURES = Path(plc_contract.SCHEMAS_DIR) / "fixtures" / "ladder_block" / "valid"
PLATFORMS = ["tia", "logix"]


def fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def errors(block: dict[str, Any], platform: str = "tia") -> list[dict[str, Any]]:
    return verify_ladder_block(platform, block)["errors"]


def warnings(block: dict[str, Any], platform: str = "tia") -> list[dict[str, Any]]:
    return verify_ladder_block(platform, block)["warnings"]


def only(found: list[dict[str, Any]]) -> dict[str, Any]:
    assert len(found) == 1, found
    return found[0]


def start_stop() -> dict[str, Any]:
    return fixture("arranque_paro")


def timer() -> dict[str, Any]:
    return fixture("temporizador")


# --- Scenario 1 -----------------------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.json")), ids=lambda path: path.stem)
@pytest.mark.parametrize("platform", PLATFORMS)
def test_scenario1_the_valid_fixtures_of_the_contract_have_no_errors(
    path: Path, platform: str
) -> None:
    result = verify_ladder_block(platform, json.loads(path.read_text(encoding="utf-8")))

    assert result["errors"] == []
    assert result["valid"] is True
    assert result["source"] == "verifier"


def test_the_errors_use_the_common_format_and_validate_against_the_contract() -> None:
    block = start_stop()
    block["networks"][0]["conditions"][1]["operand"] = "Emergencia"

    result = verify_ladder_block("logix", block)

    assert result["valid"] is False
    error = only(result["errors"])
    assert plc_contract.validate("plc_error", error) == []
    assert error["platform"] == "logix"
    assert error["kind"] == "syntax"
    assert error["original_message"] == ""


def test_a_block_that_breaks_the_contract_is_reported_with_the_path_and_not_checked_further() -> (
    None
):
    block = start_stop()
    block["networks"][0]["outputs"] = []

    result = verify_ladder_block("tia", block)

    assert result["valid"] is False
    assert "/networks/0/outputs" in only(result["errors"])["message"]


# --- Scenario 2 -----------------------------------------------------------------------------


def test_scenario2_an_undeclared_operand_gives_the_block_the_network_and_the_name() -> None:
    block = timer()
    block["networks"][1]["conditions"][0]["operand"] = "Arranque_Remoto"

    error = only(errors(block))

    assert error["location"] == {"block": "Motor_Retardo", "network": 2}
    assert "Arranque_Remoto" in error["message"]
    assert "no está declarad" in error["message"]


def test_scenario2_an_undeclared_operand_inside_a_nested_branch_is_found() -> None:
    block = fixture("ramas_anidadas")
    block["networks"][0]["conditions"][0]["branches"][0][1]["branches"][1][0]["operand"] = "Otro"

    assert "Otro" in only(errors(block))["message"]


def test_scenario2_a_member_of_something_that_is_not_a_timer_or_counter_is_an_error() -> None:
    block = timer()
    block["networks"][2]["conditions"][0]["operand"] = "Enclavado.Q"

    assert "Enclavado.Q" in only(errors(block))["message"]


def test_scenario2_cv_of_a_timer_and_et_of_a_counter_do_not_exist() -> None:
    block = fixture("contador")
    block["networks"][2]["outputs"][0]["in"] = "Contador.ET"

    assert "Contador.ET" in only(errors(block))["message"]


# --- Scenario 3 -----------------------------------------------------------------------------


def test_scenario3_a_contact_on_an_int_names_the_instruction_the_operand_and_the_type() -> None:
    block = fixture("contador")
    block["networks"][1]["conditions"][0]["operand"] = "Piezas"

    error = only(errors(block))

    assert error["location"]["network"] == 2
    for part in ("NO", "Piezas", "BOOL", "INT"):
        assert part in error["message"]


def test_scenario3_an_addition_with_a_bool_operand_is_an_error() -> None:
    block = fixture("aritmetica")
    block["networks"][0]["outputs"][0]["in2"] = "Pulso"

    error = only(errors(block))

    for part in ("ADD", "Pulso", "BOOL"):
        assert part in error["message"]


def test_scenario3_a_coil_on_a_number_is_an_error() -> None:
    block = fixture("aritmetica")
    block["networks"][2]["outputs"].append({"instruction": "COIL", "operand": "Total"})

    assert "COIL" in only(errors(block))["message"]


def test_scenario3_a_comparison_between_a_bool_and_a_number_is_an_error() -> None:
    block = fixture("comparacion")
    block["networks"][0]["conditions"][1]["right"] = "Habilitado"

    assert "Habilitado" in only(errors(block))["message"]


def test_scenario3_a_decimal_literal_with_integer_operands_is_an_error() -> None:
    block = fixture("aritmetica")
    block["networks"][1]["conditions"][0]["right"] = "0.5"

    assert "0.5" in only(errors(block))["message"]


def test_scenario3_mixing_an_integer_and_a_real_variable_in_one_instruction_is_an_error() -> None:
    block = fixture("comparacion")
    block["interface"]["statics"].append({"name": "Limite", "type": "INT"})
    block["networks"][0]["conditions"][1]["right"] = "Limite"

    error = only(errors(block))

    assert "Limite" in error["message"]
    assert "REAL" in error["message"]


def test_scenario3_a_comparison_between_two_literals_is_an_error() -> None:
    block = fixture("comparacion")
    block["networks"][0]["conditions"][1].update(left="1", right="2")

    assert only(errors(block))["location"]["network"] == 1


def test_scenario3_the_instance_of_a_timer_must_be_a_static_of_type_timer() -> None:
    block = timer()
    block["networks"][1]["outputs"][0]["instance"] = "Enclavado"

    found = errors(block)

    assert any("TIMER" in error["message"] and "Enclavado" in error["message"] for error in found)


def test_scenario3_the_reset_of_a_counter_must_be_a_bool() -> None:
    block = fixture("contador")
    block["networks"][0]["outputs"][0]["reset"] = "Piezas"

    assert "Piezas" in only(errors(block))["message"]


def test_scenario3_the_memory_of_an_edge_must_be_a_static_bool() -> None:
    block = fixture("aritmetica")
    block["networks"][0]["conditions"][0]["memory"] = "Pulso"

    assert "Pulso" in only(errors(block))["message"]


# --- Scenario 4 and names -------------------------------------------------------------------


def test_scenario4_a_reserved_word_of_studio_5000_is_an_error_only_for_logix() -> None:
    block = start_stop()
    block["name"] = "XIC"

    assert "XIC" in only(errors(block, "logix"))["message"]
    assert errors(block, "tia") == []


def test_scenario4_a_reserved_word_of_tia_portal_is_an_error_only_for_tia() -> None:
    block = start_stop()
    block["interface"]["inputs"][0]["name"] = "ENO"
    block["networks"][0]["conditions"][0]["branches"][0][0]["operand"] = "ENO"

    assert "ENO" in only(errors(block, "tia"))["message"]
    assert errors(block, "logix") == []


def test_names_are_unique_without_regard_to_case() -> None:
    block = start_stop()
    block["interface"]["statics"].append({"name": "arranque", "type": "BOOL"})

    found = errors(block)

    assert any("arranque" in error["message"] and "repetid" in error["message"] for error in found)


def test_a_variable_cannot_be_named_like_the_block() -> None:
    block = start_stop()
    block["interface"]["statics"].append({"name": "Motor_Arranque_Paro", "type": "BOOL"})

    assert any("Motor_Arranque_Paro" in error["message"] for error in errors(block))


def test_an_initial_value_of_the_wrong_type_is_an_error() -> None:
    block = fixture("comparacion")
    block["interface"]["statics"][0]["initial"] = True

    assert "Minimo" in only(errors(block))["message"]


# --- Instances, outputs and inputs ----------------------------------------------------------


def test_one_timer_instance_cannot_serve_two_timer_instructions() -> None:
    block = timer()
    block["networks"][2]["outputs"].append(
        {"instruction": "TON", "instance": "Retardo", "preset_ms": 1000}
    )

    error = only(errors(block))

    assert "Retardo" in error["message"]
    assert error["location"]["network"] == 3


def test_one_counter_instance_cannot_serve_two_counter_instructions() -> None:
    block = fixture("contador")
    block["networks"][1]["outputs"].append(
        {"instruction": "CTD", "instance": "Contador", "preset": 5, "reset": "Reinicio"}
    )

    assert "Contador" in only(errors(block))["message"]


def test_an_output_that_no_network_writes_is_an_error() -> None:
    block = start_stop()
    block["interface"]["outputs"].append({"name": "Alarma", "type": "BOOL"})

    error = only(errors(block))

    assert "Alarma" in error["message"]
    assert "network" not in error["location"]


def test_an_input_cannot_be_written() -> None:
    block = start_stop()
    block["networks"][0]["outputs"].append({"instruction": "SET", "operand": "Paro"})

    error = only(errors(block))

    assert "Paro" in error["message"]
    assert "entrada" in error["message"]


def test_an_input_cannot_be_the_result_of_a_calculation() -> None:
    block = fixture("aritmetica")
    block["networks"][0]["outputs"][0]["out"] = "Cantidad"

    assert "Cantidad" in only(errors(block))["message"]


# --- Warnings -------------------------------------------------------------------------------


def test_a_declared_variable_that_is_not_used_is_a_warning_and_does_not_block() -> None:
    block = start_stop()
    block["interface"]["statics"].append({"name": "Sobrante", "type": "BOOL"})

    result = verify_ladder_block("tia", block)

    assert result["valid"] is True
    assert "Sobrante" in only(result["warnings"])["message"]
    assert plc_contract.validate("plc_error", result["warnings"][0]) == []


def test_a_coil_written_in_two_networks_is_a_warning() -> None:
    block = timer()
    block["networks"].append(copy.deepcopy(block["networks"][2]))

    warning = only(warnings(block))

    assert "Motor" in warning["message"]
    assert warning["location"]["network"] == 4


def test_set_and_reset_of_the_same_bit_in_two_networks_is_not_a_warning() -> None:
    assert warnings(fixture("comparacion")) == []
