"""TESIS-TASK-C1-DOMINIO: reserve per signal type, rounded up (scenario 1)."""

import pytest

from mcp_dominio.sizing import compute_io_requirement


def request(di: int = 0, do: int = 0, ai: int = 0, ao: int = 0, reserve: float = 0) -> dict:
    return {
        "platform": "logix",
        "project_name": "Prueba",
        "signals": {"DI": di, "DO": do, "AI": ai, "AO": ao},
        "reserve_percent": reserve,
    }


def test_scenario1_given_9_di_and_20_percent_then_11_are_required() -> None:
    result = compute_io_requirement(request(di=9, reserve=20))
    assert result["required"]["DI"] == 11
    assert result["reserve"]["DI"] == 2


@pytest.mark.parametrize(
    ("signals", "percent", "required"),
    [
        (0, 20, 0),
        (10, 0, 10),
        (10, 20, 12),
        (15, 20, 18),
        (1, 1, 2),
        (24, 12.5, 27),
        (7, 100, 14),
    ],
)
def test_reserve_is_rounded_up_per_type(signals: int, percent: float, required: int) -> None:
    result = compute_io_requirement(request(do=signals, reserve=percent))
    assert result["required"]["DO"] == required
    assert result["reserve"]["DO"] == required - signals


def test_each_type_is_computed_on_its_own() -> None:
    result = compute_io_requirement(request(di=24, do=10, ai=4, ao=2, reserve=20))
    assert result["required"] == {"DI": 29, "DO": 12, "AI": 5, "AO": 3}
    assert result["signals"] == {"DI": 24, "DO": 10, "AI": 4, "AO": 2}


def test_binary_floating_point_does_not_add_a_spare_signal() -> None:
    # 10 * 1.1 is 11.000000000000002 in binary floating point: the answer is 11, not 12.
    assert compute_io_requirement(request(di=10, reserve=10))["required"]["DI"] == 11


def test_an_invalid_request_is_rejected_with_the_field_path() -> None:
    bad = request(di=-1)
    with pytest.raises(ValueError, match="/signals/DI"):
        compute_io_requirement(bad)
