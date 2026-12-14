"""TESIS-EVAL-MODELO-MENOR: the bank can run with another model and the summary keeps them apart.

Given result files of two models, when the summary is built, then every model has its own table
and the runs of one never enter the rates of the other.
"""

import json
from pathlib import Path

from plc_eval import cli, summary
from plc_eval.bank import EVAL_DIR

REFERENCE = "claude-opus-5-5"


def row(task: str, passed: bool = True, iterations: int = 1) -> dict:
    return {
        "id": task,
        "platform": task.split("-")[1],
        "passed": passed,
        "compiled": True,
        "functional_passed": passed,
        "status": "compiled" if passed else "not_correct",
        "iterations": iterations,
        "rejections": [{"iteration": 1, "source": "simulation", "errors": 1}] * (iterations - 1),
        "seconds": 20.0,
        "cost_usd": 0.01,
    }


def write(folder: Path, name: str, model: str, rows: list[dict]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    data = {"capability": "c5", "model": model, "config": "B", "repetition": 1, "tasks": rows}
    (folder / name).write_text(json.dumps(data), encoding="utf-8")


def test_the_cli_takes_the_model_of_the_run_and_defaults_to_the_configured_one() -> None:
    assert cli.parse(["--config", "A"]).model is None
    assert cli.parse(["--config", "A", "--model", "claude-haiku-5-5"]).model == "claude-haiku-5-5"


def test_the_summary_lists_the_models_of_the_result_files(tmp_path: Path) -> None:
    write(tmp_path, "c5-1.json", "small", [row("c5-tia-01")])
    write(tmp_path, "c5-2.json", "big", [row("c5-tia-01")])
    write(tmp_path, "c4-1.json", "other", [row("c4-tia-01")])

    assert summary.models(tmp_path, "c5") == ["big", "small"]


def test_the_runs_of_one_model_never_enter_the_rates_of_another(tmp_path: Path) -> None:
    write(tmp_path, "c5-1.json", "big", [row("c5-tia-01"), row("c5-logix-01")])
    write(tmp_path, "c5-2.json", "small", [row("c5-tia-01", iterations=2)])

    big = summary.summarize(tmp_path, "c5", model="big")
    small = summary.summarize(tmp_path, "c5", model="small")

    assert big[("tia", "B")]["runs"] == 1 and big[("tia", "B")]["corrected"] == 0
    assert big[("logix", "B")]["runs"] == 1
    assert set(small) == {("tia", "B")}
    assert small[("tia", "B")]["corrected"] == 1
    assert summary.summarize(tmp_path, "c5")[("tia", "B")]["runs"] == 2


def test_the_printed_summary_has_one_table_per_model(tmp_path: Path, capsys, monkeypatch) -> None:
    write(tmp_path / "results", "c5-1.json", "big", [row("c5-tia-01")])
    write(tmp_path / "results", "c5-2.json", "small", [row("c5-tia-01", passed=False)])
    monkeypatch.setattr(summary, "EVAL_DIR", tmp_path)

    assert summary.main([]) == 0

    out = capsys.readouterr().out
    assert out.index("Modelo: big") < out.index("Modelo: small")
    assert out.count("| Plataforma |") == 2
    assert "no resuelta: c5-tia-01" in out.split("Modelo: small")[1]


def test_the_versioned_results_of_the_reference_model_are_the_ones_the_paper_cites() -> None:
    groups = summary.summarize(EVAL_DIR / "results", "c5", model=REFERENCE)

    for platform in ("tia", "logix"):
        for config in ("A", "B"):
            assert groups[(platform, config)]["runs"] == 30, (platform, config)
