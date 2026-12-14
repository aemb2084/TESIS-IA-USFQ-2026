"""TESIS-TASK-C5-CANDIDATOS: configuration C of the C5 bank, the loop with several proposals.

C is configuration B (the correction loop with its limit of iterations) with three proposals of
the model per iteration. A and B keep one proposal per iteration, so the results already
versioned keep their meaning. Every row records how many proposals the model made.
"""

import asyncio
import json
from pathlib import Path

import pytest

from fakes import FakeModel, FakeTools
from plc_agent.core import ModelUnreachable
from plc_eval import c5, cli, harness, summary
from plc_eval.bank import EVAL_DIR, problems

TASK = next(task for task in c5.load_tasks() if task.id == "c5-logix-01")


def model_for(*blocks: dict) -> FakeModel:
    request = c5.project_request(TASK)
    return FakeModel(interpretations=[{"io_request": request, "missing": []}], blocks=list(blocks))


def undeclared() -> dict:
    block = c5.reference("c5-01")
    block["networks"][0]["outputs"][0]["operand"] = "No_Declarada"
    return block


def test_configuration_c_is_the_loop_of_b_with_three_proposals_per_iteration() -> None:
    assert harness.CONFIGS["C"].max_iterations == harness.CONFIGS["B"].max_iterations == 5
    assert harness.CONFIGS["C"].candidates == 3
    assert harness.CONFIGS["A"].candidates == harness.CONFIGS["B"].candidates == 1


def test_in_c_a_task_is_solved_by_the_best_of_the_proposals_of_one_iteration(
    tmp_path: Path,
) -> None:
    model = model_for(undeclared(), c5.wrong("c5-01"), c5.reference("c5-01"))

    row = asyncio.run(c5.run_task(TASK, model, FakeTools(), tmp_path, harness.CONFIGS["C"]))

    assert row["passed"] is True
    assert row["iterations"] == 1
    assert row["proposals"] == 3
    assert row["rejections"] == []


def test_in_b_every_row_records_one_proposal_per_iteration(tmp_path: Path) -> None:
    model = model_for(c5.wrong("c5-01"), c5.reference("c5-01"))

    row = asyncio.run(c5.run_task(TASK, model, FakeTools(), tmp_path, harness.CONFIGS["B"]))

    assert row["iterations"] == 2
    assert row["proposals"] == 2


def test_the_result_of_c_declares_its_proposals_and_follows_its_schema(tmp_path: Path) -> None:
    results = asyncio.run(
        c5.run_bank(
            [TASK],
            harness.CONFIGS["C"],
            repetition=1,
            model_factory=lambda _task: model_for(c5.reference("c5-01")),
            tools=FakeTools(),
            work_dir=tmp_path,
            model_name="modelo-falso",
        )
    )

    assert problems("c5_result", results) == []
    assert results["config"] == "C"
    assert results["max_iterations"] == 5
    assert results["candidates"] == 3
    path = c5.write_results(results, tmp_path / "results")
    assert path.name.endswith("-C-r1.json")


def test_the_c5_results_already_versioned_still_validate() -> None:
    for path in sorted((EVAL_DIR / "results").glob("c5-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert problems("c5_result", data) == [], path.name


def test_the_cli_accepts_c_for_the_bank_of_c5() -> None:
    arguments = cli.parse(["--capability", "c5", "--config", "B", "--config", "C"])

    assert arguments.config == ["B", "C"]


@pytest.mark.parametrize("capability", ["c1", "c4"])
def test_the_cli_rejects_c_for_the_other_banks(capability: str) -> None:
    with pytest.raises(SystemExit):
        cli.parse(["--capability", capability, "--config", "C"])


# ---------------------------------------------------------------- a server that does not answer


class UnreachableModel(FakeModel):
    """Answers the first ``answers`` proposals; then its server stops taking the connection."""

    def __init__(self, answers: int, **options: object) -> None:
        super().__init__(**options)
        self._answers = answers

    def generate_block(self, request: dict) -> dict:
        if len(self.block_calls) >= self._answers:
            self.block_calls.append(request)
            raise ModelUnreachable(
                "El modelo de lenguaje no respondió: sin conexión con el servidor"
            )
        return super().generate_block(request)


def test_a_server_of_the_model_that_does_not_answer_is_recorded_apart(tmp_path: Path) -> None:
    request = c5.project_request(TASK)
    model = UnreachableModel(
        3,
        interpretations=[{"io_request": request, "missing": []}],
        blocks=[undeclared(), c5.wrong("c5-01"), no_contract()],
    )

    row = asyncio.run(c5.run_task(TASK, model, FakeTools(), tmp_path, harness.CONFIGS["C"]))

    assert row["status"] == "model_unreachable"
    assert "sin conexión" in row["reason"]
    assert row["passed"] is False
    # What the run did before the server stopped answering is kept.
    assert row["iterations"] == 2
    assert row["rejections"] == [{"iteration": 1, "source": "simulation", "errors": 1}]


def no_contract() -> dict:
    block = c5.reference("c5-01")
    block["networks"] = []
    return block


def test_the_summary_counts_a_run_without_server_as_excluded_not_as_a_failure(
    tmp_path: Path,
) -> None:
    rows = [
        {"id": "c5-logix-01", "platform": "logix", "status": "model_unreachable"},
        {"id": "c5-logix-02", "platform": "logix", "status": "project_not_created"},
    ]
    (tmp_path / "c5-x.json").write_text(
        json.dumps({"capability": "c5", "config": "C", "repetition": 1, "tasks": rows}),
        encoding="utf-8",
    )

    group = summary.summarize(tmp_path)[("logix", "C")]

    assert group["runs"] == 0
    assert group["excluded"] == 2


# ---------------------------------------------------------------- resuming a bank


def test_the_cli_numbers_the_repetitions_from_the_first_one_given() -> None:
    arguments = cli.parse(
        ["--capability", "c5", "--config", "C", "--repetitions", "1", "--first-repetition", "3"]
    )

    assert list(cli.repetition_numbers(arguments)) == [3]


def test_by_default_the_repetitions_start_at_one() -> None:
    arguments = cli.parse(["--capability", "c5", "--config", "C", "--repetitions", "3"])

    assert list(cli.repetition_numbers(arguments)) == [1, 2, 3]


def test_the_cli_rejects_a_first_repetition_below_one() -> None:
    with pytest.raises(SystemExit):
        cli.parse(["--capability", "c5", "--config", "C", "--first-repetition", "0"])
