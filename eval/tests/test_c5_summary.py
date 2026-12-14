"""TESIS-EVAL-C5-CORRIDAS: the summary of the result files of C5 that the paper cites.

A row whose project could not be created is a failure of the run's setup, not a result of the
model: it is counted apart and never enters a rate.
"""

import json
from pathlib import Path

from plc_eval import summary
from plc_eval.bank import EVAL_DIR


def row(
    task: str, status: str = "compiled", iterations: int = 1, sources: tuple[str, ...] = ()
) -> dict:
    platform = task.split("-")[1]
    passed = status == "compiled"
    return {
        "id": task,
        "problem": "c5-" + task[-2:],
        "platform": platform,
        "level": "basico",
        "uses": [],
        "passed": passed,
        "compiled": status in ("compiled", "not_correct"),
        "functional_passed": None if status in ("project_not_created", "not_compiled") else passed,
        "status": status,
        "reason": "",
        "iterations": iterations,
        "rejections": [
            {"iteration": index + 1, "source": source, "errors": 1}
            for index, source in enumerate(sources)
        ],
        "seconds": 20.0,
        "cost_usd": 0.04 if status != "project_not_created" else 0.0,
    }


def write(folder: Path, name: str, config: str, repetition: int, rows: list[dict]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(
        json.dumps({"capability": "c5", "config": config, "repetition": repetition, "tasks": rows}),
        encoding="utf-8",
    )


def test_rows_are_grouped_by_platform_and_configuration(tmp_path: Path) -> None:
    write(
        tmp_path,
        "c5-a.json",
        "A",
        1,
        [row("c5-tia-01"), row("c5-logix-01", "not_correct", 1, ("simulation",))],
    )
    write(
        tmp_path,
        "c5-b.json",
        "B",
        1,
        [row("c5-tia-01"), row("c5-logix-01", "compiled", 2, ("simulation",))],
    )

    groups = summary.summarize(tmp_path)

    assert groups[("logix", "A")]["runs"] == 1
    assert groups[("logix", "A")]["passed"] == 0
    assert groups[("logix", "A")]["compiled"] == 1
    assert groups[("logix", "A")]["functional_passed"] == 0
    assert groups[("logix", "B")]["passed"] == 1
    assert groups[("logix", "B")]["first_attempt"] == 0
    assert groups[("logix", "B")]["corrected"] == 1  # solved after at least one rejection
    assert groups[("logix", "B")]["rejections"] == {"simulation": 1}
    assert groups[("tia", "A")]["first_attempt"] == 1
    assert groups[("tia", "A")]["cost_usd"] == 0.04


def test_a_project_that_was_not_created_is_excluded_and_counted_apart(tmp_path: Path) -> None:
    write(
        tmp_path,
        "c5-a.json",
        "A",
        1,
        [row("c5-tia-01", "project_not_created", 0), row("c5-tia-02")],
    )

    group = summary.summarize(tmp_path)[("tia", "A")]

    assert group["runs"] == 1
    assert group["excluded"] == 1
    assert group["passed"] == 1


def test_the_tasks_that_were_not_solved_are_listed_with_their_file(tmp_path: Path) -> None:
    write(tmp_path, "c5-x.json", "A", 2, [row("c5-logix-03", "not_correct", 1, ("simulation",))])

    group = summary.summarize(tmp_path)[("logix", "A")]

    assert group["unsolved"] == [("c5-logix-03", "c5-x.json", "not_correct")]


def test_the_table_is_markdown_with_one_line_per_group(tmp_path: Path) -> None:
    write(tmp_path, "c5-a.json", "A", 1, [row("c5-tia-01")])

    lines = summary.table(summary.summarize(tmp_path))

    assert lines[0].startswith("| Plataforma | Config. |")
    assert "| TIA Portal | A | 1 | 1 | 1 | 1 | 1 | 0 |" in lines[2]


def test_the_versioned_results_of_c5_cover_sixty_runs_per_platform_and_configuration() -> None:
    groups = summary.summarize(EVAL_DIR / "results", "c5", model="claude-opus-5-5")

    for platform in ("tia", "logix"):
        for config in ("A", "B"):
            assert groups[(platform, config)]["runs"] == 30, (platform, config)
    # The first launch had no CPU password: its TIA rows are setup failures, kept and excluded.
    assert groups[("tia", "A")]["excluded"] == 30 and groups[("tia", "B")]["excluded"] == 30
    assert groups[("logix", "A")]["excluded"] == 0
