"""TESIS-TASK-C1-DOMINIO: project model, channel assignment and the independent verifier."""

import copy
import json
from pathlib import Path

import pytest

import plc_contract
from mcp_dominio.model import build_project_model
from mcp_dominio.verifier import verify_project_model

FIXTURES = Path(plc_contract.SCHEMAS_DIR) / "fixtures" / "io_request" / "valid"


def request(platform: str = "logix", reserve: float = 0, **signals: int) -> dict:
    return {
        "platform": platform,
        "project_name": "Prueba",
        "signals": {"DI": 0, "DO": 0, "AI": 0, "AO": 0} | signals,
        "reserve_percent": reserve,
    }


def built(platform: str = "logix", reserve: float = 0, **signals: int) -> dict:
    result = build_project_model(request(platform, reserve, **signals))
    assert result["status"] == "ok", result
    return result["project_model"]


def tag(model: dict, name: str) -> dict:
    return next(t for t in model["tags"] if t["name"] == name)


# ---------------------------------------------------------------- scenario 2


def test_scenario2_given_18_di_on_16_channel_modules_then_two_modules_in_channel_order() -> None:
    model = built(DI=15, reserve=20)
    modules = [m for m in model["modules"] if m["kind"] == "DI"]
    assert len(modules) == 2
    assert all(m["channels"] == 16 for m in modules)
    first, second = modules
    assert (tag(model, "DI_000")["slot"], tag(model, "DI_000")["channel"]) == (first["slot"], 0)
    assert (tag(model, "DI_015")["slot"], tag(model, "DI_015")["channel"]) == (first["slot"], 15)
    assert (tag(model, "DI_016")["slot"], tag(model, "DI_016")["channel"]) == (second["slot"], 0)


def test_scenario2_reserve_tags_are_last_and_marked() -> None:
    model = built(DI=15, reserve=20)
    tags = [t for t in model["tags"] if t["kind"] == "DI"]
    assert [t["name"] for t in tags] == [f"DI_{i:03d}" for i in range(18)]
    assert [t["reserve"] for t in tags] == [False] * 15 + [True] * 3


def test_modules_are_placed_in_consecutive_slots_by_type() -> None:
    model = built(DI=17, DO=1, AI=1, AO=1)
    assert [m["kind"] for m in model["modules"]] == ["DI", "DI", "DO", "AI", "AO"]
    slots = [m["slot"] for m in model["modules"]]
    assert slots == list(range(slots[0], slots[0] + 5))
    assert slots[0] == 1  # slot 0 of a ControlLogix chassis holds the controller


def test_tia_modules_start_after_the_cpu_slot() -> None:
    model = built(platform="tia", DI=1, DO=1)
    assert [m["slot"] for m in model["modules"]] == [2, 3]
    assert model["controller"]["catalog_ref"].startswith("6ES7 51")


def test_the_model_carries_the_controller_the_rack_and_the_default_ip() -> None:
    model = built(DI=1)
    assert model["controller"] == {
        "catalog_ref": "1756-L85E",
        "firmware": "38",
        "ip": "192.168.1.10",
    }
    assert model["rack"]["slots"] == 17
    assert model["project_name"] == "Prueba"


def test_scenario3_when_it_does_not_fit_there_is_no_project_model() -> None:
    result = build_project_model(request(DI=16 * 17))
    assert result["status"] == "does_not_fit"
    assert "project_model" not in result


# ---------------------------------------------------------------- scenario 4


@pytest.mark.parametrize("fixture", sorted(FIXTURES.glob("*.json")), ids=lambda p: p.stem)
def test_scenario4_the_model_of_every_valid_request_fixture_is_valid(fixture: Path) -> None:
    result = build_project_model(json.loads(fixture.read_text(encoding="utf-8")))
    if result["status"] == "unsupported":
        # The curated table has no measured module for that signal type on that platform.
        assert result["missing_kinds"]
        return
    model = result["project_model"]
    assert plc_contract.validate("project_model", model) == []
    assert verify_project_model(model) == []


@pytest.mark.parametrize("platform", ["tia", "logix"])
def test_scenario4_a_digital_request_is_valid_on_both_platforms(platform: str) -> None:
    model = built(platform=platform, DI=24, DO=10, reserve=20)
    assert plc_contract.validate("project_model", model) == []
    assert verify_project_model(model) == []


# ---------------------------------------------------------------- the verifier


def codes(model: dict) -> set[str]:
    return {issue["code"] for issue in verify_project_model(model)}


def test_verifier_rejects_a_tag_on_a_channel_the_module_does_not_have() -> None:
    model = built(DI=2)
    model["tags"][0]["channel"] = 31  # a 16-channel module: the compiler would not notice
    assert "channel_out_of_range" in codes(model)


def test_verifier_rejects_two_tags_on_the_same_channel() -> None:
    model = built(DI=2)
    model["tags"][1]["channel"] = model["tags"][0]["channel"]
    assert "duplicate_channel" in codes(model)


def test_verifier_rejects_a_tag_on_an_empty_slot() -> None:
    model = built(DI=2)
    model["tags"][0]["slot"] = 9
    assert "no_module_in_slot" in codes(model)


def test_verifier_rejects_a_tag_on_a_module_of_another_type() -> None:
    model = built(DI=1, DO=1)
    model["tags"][0]["slot"] = model["modules"][1]["slot"]
    assert "kind_mismatch" in codes(model)


def test_verifier_rejects_modules_in_invalid_or_repeated_slots() -> None:
    model = built(DI=17)
    repeated = copy.deepcopy(model)
    repeated["modules"][1]["slot"] = repeated["modules"][0]["slot"]
    assert "duplicate_slot" in codes(repeated)
    outside = copy.deepcopy(model)
    outside["modules"][1]["slot"] = 17
    assert "slot_out_of_range" in codes(outside)
    on_cpu = copy.deepcopy(model)
    on_cpu["modules"][1]["slot"] = 0
    assert "slot_out_of_range" in codes(on_cpu)


def test_verifier_rejects_hardware_that_is_not_in_the_curated_table() -> None:
    model = built(DI=1)
    model["modules"][0]["catalog_ref"] = "1756-IB99X"
    assert "unknown_hardware" in codes(model)


def test_verifier_rejects_duplicate_tag_names() -> None:
    model = built(DI=2)
    model["tags"][1]["name"] = model["tags"][0]["name"]
    assert "duplicate_tag" in codes(model)


def test_every_issue_names_the_field_and_explains_it() -> None:
    model = built(DI=2)
    model["tags"][0]["channel"] = 31
    issue = verify_project_model(model)[0]
    assert issue["path"] == "/tags/0/channel"
    assert issue["message"]
