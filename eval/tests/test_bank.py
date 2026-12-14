"""TESIS-EVAL-C1-BANCO: the bank of C1 tasks is well formed and its expected values are right."""

import math
from collections import Counter

import pytest

from mcp_dominio.hardware import recommend_hardware
from plc_eval.bank import TASKS_DIR, Task, load_tasks

TASKS = load_tasks()


def test_the_bank_has_six_tasks_per_platform_and_two_of_them_do_not_fit() -> None:
    assert Counter(task.platform for task in TASKS) == {"tia": 6, "logix": 6}
    assert Counter(task.platform for task in TASKS if not task.fits) == {"tia": 2, "logix": 2}


def test_every_task_file_is_named_after_its_id_and_ids_are_unique() -> None:
    assert sorted(path.stem for path in TASKS_DIR.glob("*.json")) == sorted(
        task.id for task in TASKS
    )
    assert len({task.id for task in TASKS}) == len(TASKS)


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.id)
def test_the_prompt_names_the_manufacturer_of_its_platform(task: Task) -> None:
    words = {
        "tia": ("siemens", "tia portal", "s7-1500"),
        "logix": ("rockwell", "allen-bradley", "studio 5000", "controllogix"),
    }
    assert any(word in task.prompt.lower() for word in words[task.platform])


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.id)
def test_whether_a_task_fits_agrees_with_the_deterministic_rules(task: Task) -> None:
    # The expected answer of the bank is checked against mcp-dominio, never typed on trust.
    request = {
        "platform": task.platform,
        "project_name": "Banco",
        "signals": task.required,
        "reserve_percent": 0,
    }
    status = recommend_hardware(request)["status"]
    assert status == ("fits" if task.fits else "does_not_fit")


def test_a_malformed_task_is_rejected_with_the_field_path(tmp_path) -> None:
    (tmp_path / "c1-tia-99.json").write_text(
        '{"id": "c1-tia-99", "platform": "tia", "prompt": "Siemens, 4 DI por favor",'
        ' "expected": {"fits": true, "required": {"DI": -4, "DO": 0, "AI": 0, "AO": 0}}}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="/expected/required/DI"):
        load_tasks(tmp_path)


def test_required_counts_are_whole_and_not_all_zero() -> None:
    for task in TASKS:
        assert sum(task.required.values()) > 0
        assert all(math.floor(count) == count for count in task.required.values())
