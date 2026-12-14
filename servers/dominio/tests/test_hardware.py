"""TESIS-TASK-C1-DOMINIO: deterministic hardware selection from the curated table."""

import json
from pathlib import Path

import pytest

from mcp_dominio.hardware import HardwareRow, load_hardware, recommend_hardware

DATA = Path(__file__).resolve().parents[1] / "src" / "mcp_dominio" / "data" / "hardware.json"


def request(platform: str = "logix", reserve: float = 0, **signals: int) -> dict:
    return {
        "platform": platform,
        "project_name": "Prueba",
        "signals": {"DI": 0, "DO": 0, "AI": 0, "AO": 0} | signals,
        "reserve_percent": reserve,
    }


def row(kind: str, ref: str, size: int, **extra: object) -> HardwareRow:
    fields: dict = {"platform": "logix", "catalog_ref": ref, "kind": kind, "evidence": "test"}
    fields["slots" if kind == "rack" else "channels"] = size
    if kind == "cpu":
        fields = {**fields, "firmware": "1"}
        fields.pop("channels")
    return HardwareRow.from_dict(fields | extra)


def synthetic(*rows: HardwareRow) -> list[HardwareRow]:
    return [row("cpu", "CPU", 0), *rows]


# ---------------------------------------------------------------- the versioned table


def test_every_row_of_the_curated_table_cites_its_evidence() -> None:
    rows = json.loads(DATA.read_text(encoding="utf-8"))["hardware"]
    assert rows
    for item in rows:
        assert item["evidence"].strip(), item["catalog_ref"]
        assert item["platform"] in {"tia", "logix"}
        assert item["kind"] in {"cpu", "rack", "DI", "DO", "AI", "AO"}


@pytest.mark.parametrize("platform", ["tia", "logix"])
def test_the_table_has_at_least_one_cpu_and_one_rack_per_platform(platform: str) -> None:
    rows = [r for r in load_hardware() if r.platform == platform]
    assert [r for r in rows if r.kind == "cpu"]
    assert [r for r in rows if r.kind == "rack"]


def test_the_first_cpu_of_tia_is_the_default_one_an_s7_1500() -> None:
    cpu = next(r for r in load_hardware() if r.platform == "tia" and r.kind == "cpu")
    assert cpu.catalog_ref.startswith("6ES7 51")


# ---------------------------------------------------------------- selection rule


def test_fewest_modules_wins() -> None:
    table = synthetic(row("rack", "R8", 8), row("DI", "DI8", 8), row("DI", "DI32", 32))
    result = recommend_hardware(request(DI=20), table)
    assert result["status"] == "fits"
    assert result["modules"] == [{"kind": "DI", "catalog_ref": "DI32", "channels": 32, "count": 1}]


def test_on_a_tie_the_module_with_fewer_spare_channels_wins() -> None:
    table = synthetic(row("rack", "R8", 8), row("DI", "DI32", 32), row("DI", "DI16", 16))
    result = recommend_hardware(request(DI=10), table)
    assert result["modules"][0]["catalog_ref"] == "DI16"


def test_the_smallest_rack_with_enough_room_is_chosen() -> None:
    table = synthetic(
        row("rack", "R17", 17), row("rack", "R4", 4), row("rack", "R7", 7), row("DI", "DI16", 16)
    )
    # 4 modules need slots 1 to 4: R4 has only 3 I/O slots (slot 0 is the CPU).
    result = recommend_hardware(request(DI=64), table)
    assert result["rack"]["catalog_ref"] == "R7"
    assert result["slots_required"] == 4
    assert recommend_hardware(request(DI=48), table)["rack"]["catalog_ref"] == "R4"


def test_a_type_with_no_signals_gets_no_module() -> None:
    table = synthetic(row("rack", "R8", 8), row("DI", "DI16", 16), row("DO", "DO16", 16))
    result = recommend_hardware(request(DI=1), table)
    assert [m["kind"] for m in result["modules"]] == ["DI"]


def test_the_recommendation_gives_a_short_reason() -> None:
    result = recommend_hardware(request(DI=9, reserve=20))
    assert result["status"] == "fits"
    assert "11" in result["reason"]
    assert len(result["reason"]) < 400


def test_scenario3_given_more_modules_than_slots_then_does_not_fit() -> None:
    table = synthetic(row("rack", "R4", 4), row("rack", "R7", 7), row("DI", "DI16", 16))
    result = recommend_hardware(request(DI=16 * 7), table)
    assert result["status"] == "does_not_fit"
    assert result["slots_required"] == 7
    assert result["slots_available"] == 6
    assert "project_model" not in result
    assert "modules" not in result


def test_scenario3_with_the_versioned_table() -> None:
    result = recommend_hardware(request(platform="logix", DI=16 * 17))
    assert result["status"] == "does_not_fit"
    assert result["slots_required"] == 17
    assert result["slots_available"] == 16


def test_a_signal_type_without_a_measured_module_is_reported_not_guessed() -> None:
    table = synthetic(row("rack", "R8", 8), row("DI", "DI16", 16))
    result = recommend_hardware(request(DI=1, AI=2), table)
    assert result["status"] == "unsupported"
    assert result["missing_kinds"] == ["AI"]
