"""TESIS-TASK-C1-S7-1200-PROTECCION: the controller family of a request.

The engineer may name the family (``controller_family``); without it the platform keeps its
default one. Every family has its own measured CPU, rack and modules in the curated table, and a
family the platform does not have is reported, never replaced by another one.
"""

import copy
import json
from collections import Counter
from pathlib import Path

import pytest

import plc_contract
from mcp_dominio.hardware import load_hardware, recommend_hardware
from mcp_dominio.model import build_project_model
from mcp_dominio.verifier import verify_project_model

FIXTURE = Path(plc_contract.SCHEMAS_DIR) / "fixtures" / "io_request" / "valid" / "tia_s7_1200.json"
CPU_1200 = "6ES7 214-1AG40-0XB0"
CPU_1500 = "6ES7 511-1AK02-0AB0"


def request(platform: str = "tia", family: str | None = None, reserve: float = 0, **signals: int):
    data: dict = {
        "platform": platform,
        "project_name": "Prueba",
        "signals": {"DI": 0, "DO": 0, "AI": 0, "AO": 0} | signals,
        "reserve_percent": reserve,
    }
    if family is not None:
        data["controller_family"] = family
    return data


def the_request_of_the_engineer() -> dict:
    """10 DI, 10 DO, 1 AI, 2 AO and 20 % of reserve on an S7-1200."""
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the versioned table


def test_every_row_of_the_table_belongs_to_a_family() -> None:
    assert all(row.family for row in load_hardware())


def test_every_family_has_one_cpu_and_at_least_one_rack() -> None:
    rows = load_hardware()
    families = {(row.platform, row.family) for row in rows}
    cpus = Counter((row.platform, row.family) for row in rows if row.kind == "cpu")
    racks = {(row.platform, row.family) for row in rows if row.kind == "rack"}
    assert cpus == Counter(families)
    assert racks == families


def test_the_families_of_each_platform() -> None:
    families = {(row.platform, row.family) for row in load_hardware()}
    assert families == {("tia", "s7-1500"), ("tia", "s7-1200"), ("logix", "controllogix")}


# ---------------------------------------------------------------- scenario 1: the family asked


def test_scenario1_given_an_s7_1200_request_then_the_cpu_and_modules_are_s7_1200() -> None:
    result = recommend_hardware(the_request_of_the_engineer())

    assert result["status"] == "fits"
    assert result["controller"] == {"catalog_ref": CPU_1200, "firmware": "V4.6"}
    assert result["required"] == {"DI": 12, "DO": 12, "AI": 2, "AO": 3}
    assert result["modules"] == [
        {"kind": "DI", "catalog_ref": "6ES7 221-1BH32-0XB0", "channels": 16, "count": 1},
        {"kind": "DO", "catalog_ref": "6ES7 222-1BH32-0XB0", "channels": 16, "count": 1},
        {"kind": "AI", "catalog_ref": "6ES7 231-4HD32-0XB0", "channels": 4, "count": 1},
        {"kind": "AO", "catalog_ref": "6ES7 232-4HD32-0XB0", "channels": 4, "count": 1},
    ]
    assert (result["slots_required"], result["slots_available"]) == (4, 8)


def test_scenario1_the_reason_names_the_family_and_says_the_onboard_io_stays_free() -> None:
    reason = recommend_hardware(the_request_of_the_engineer())["reason"]

    assert "S7-1200" in reason
    assert CPU_1200 in reason
    assert "integradas" in reason


def test_scenario1_the_model_of_an_s7_1200_is_valid_and_starts_in_slot_2() -> None:
    result = build_project_model(the_request_of_the_engineer())

    assert result["status"] == "ok"
    model = result["project_model"]
    assert model["controller"]["catalog_ref"] == CPU_1200
    assert model["rack"] == {"catalog_ref": "System:Rack.S71200", "slots": 10}
    assert [module["slot"] for module in model["modules"]] == [2, 3, 4, 5]
    # Every module names its firmware: the catalog also has SIPLUS variants of each article.
    assert all(module.get("firmware") for module in model["modules"])
    assert plc_contract.validate("project_model", model) == []
    assert verify_project_model(model) == []


def test_scenario1_the_analog_module_with_fewer_spare_channels_is_chosen() -> None:
    small = recommend_hardware(request(family="s7-1200", AI=2, AO=2))
    large = recommend_hardware(request(family="s7-1200", AI=6, AO=3))

    assert [module["channels"] for module in small["modules"]] == [4, 2]
    assert [module["channels"] for module in large["modules"]] == [8, 4]


# ---------------------------------------------------------------- scenario 2: no family


@pytest.mark.parametrize(
    ("platform", "cpu"), [("tia", CPU_1500), ("logix", "1756-L85E")], ids=["tia", "logix"]
)
def test_scenario2_without_a_family_the_platform_keeps_its_default(platform: str, cpu: str) -> None:
    result = recommend_hardware(request(platform=platform, DI=8))

    assert result["controller"]["catalog_ref"] == cpu


def test_scenario2_naming_the_default_family_gives_the_same_hardware() -> None:
    named = recommend_hardware(request(family="s7-1500", DI=20, AO=3))
    default = recommend_hardware(request(DI=20, AO=3))

    assert named["controller"] == default["controller"]
    assert named["modules"] == default["modules"]
    assert named["rack"] == default["rack"]


# ---------------------------------------------------------------- scenario 3: limits


def test_scenario3_an_s7_1200_takes_at_most_eight_signal_modules() -> None:
    fits = recommend_hardware(request(family="s7-1200", DI=16 * 8))
    too_many = recommend_hardware(request(family="s7-1200", DI=16 * 8 + 1))

    assert fits["status"] == "fits"
    assert too_many["status"] == "does_not_fit"
    assert (too_many["slots_required"], too_many["slots_available"]) == (9, 8)
    assert "project_model" not in build_project_model(request(family="s7-1200", DI=16 * 8 + 1))


@pytest.mark.parametrize(
    ("platform", "family"),
    [("logix", "s7-1200"), ("logix", "s7-1500"), ("tia", "controllogix")],
)
def test_scenario3_a_family_of_another_platform_is_reported_not_replaced(
    platform: str, family: str
) -> None:
    result = recommend_hardware(request(platform=platform, family=family, DI=8))

    assert result["status"] == "unsupported"
    assert "controller" not in result
    assert result["missing_kinds"] == []
    # The reason names what was asked and what the platform does have.
    assert {"s7-1200": "S7-1200", "s7-1500": "S7-1500", "controllogix": "ControlLogix"}[
        family
    ] in result["reason"]
    assert build_project_model(request(platform=platform, family=family, DI=8)) == result


def test_scenario3_a_family_outside_the_contract_is_rejected() -> None:
    errors = plc_contract.validate("io_request", request(family="s7-300", DI=8))

    assert [error.path for error in errors] == ["/controller_family"]


# ---------------------------------------------------------------- the verifier


def test_the_verifier_rejects_a_module_of_another_family_of_the_same_platform() -> None:
    model = copy.deepcopy(build_project_model(the_request_of_the_engineer())["project_model"])
    model["modules"][0]["catalog_ref"] = "6ES7 521-1BH00-0AB0"  # DI 16 of the S7-1500

    issues = verify_project_model(model)

    assert [issue["code"] for issue in issues] == ["family_mismatch"]
    assert issues[0]["path"] == "/modules/0/catalog_ref"
    assert "S7-1200" in issues[0]["message"]


def test_the_verifier_rejects_a_slot_an_s7_1200_does_not_have() -> None:
    model = copy.deepcopy(build_project_model(the_request_of_the_engineer())["project_model"])
    model["modules"][3]["slot"] = 10
    for tag in model["tags"]:
        if tag["slot"] == 5:
            tag["slot"] = 10

    assert [issue["code"] for issue in verify_project_model(model)] == ["slot_out_of_range"]
