"""TESIS-EVAL-C1-BANCO: the harness with a fake model and fake platform servers."""

import asyncio
import copy
import json
from pathlib import Path

import pytest

from fakes import HARDWARE_ERROR, FakeModel, FakeTools
from plc_agent import __version__
from plc_agent.core import Outcome
from plc_eval import harness
from plc_eval.bank import Task, load_tasks

FITS = next(task for task in load_tasks() if task.id == "c1-logix-01")
DOES_NOT_FIT = next(task for task in load_tasks() if task.id == "c1-logix-05")


def request_of(task: Task, **signals: int) -> dict:
    return {
        "platform": task.platform,
        "project_name": "Banco",
        "signals": {**task.required, **signals},
        "reserve_percent": 0,
    }


def model_for(task: Task, **signals: int) -> FakeModel:
    return FakeModel(interpretations=[{"io_request": request_of(task, **signals), "missing": []}])


def run_one(
    task: Task, model: FakeModel, tools: FakeTools, tmp_path: Path, config: str = "B"
) -> dict:
    return asyncio.run(harness.run_task(task, model, tools, tmp_path, harness.CONFIGS[config]))


# ---------------------------------------------------------------- scenario 1


def test_scenario1_given_every_tag_on_its_channel_and_a_compile_then_the_task_passes(
    tmp_path: Path,
) -> None:
    result = run_one(FITS, model_for(FITS), FakeTools(), tmp_path)

    assert result["passed"] is True
    assert result["status"] == "compiled"
    assert result["iterations"] == 1
    assert result["seconds"] >= 0
    assert result["id"] == "c1-logix-01"


def test_the_iterations_of_the_correction_loop_are_recorded(tmp_path: Path) -> None:
    tools = FakeTools(compile_results=[[HARDWARE_ERROR], [HARDWARE_ERROR], []])
    keep = {"action": "change_request", "explanation": "igual", "io_request": request_of(FITS)}

    result = run_one(
        FITS, FakeModel([{"io_request": request_of(FITS), "missing": []}], [keep]), tools, tmp_path
    )

    assert result["passed"] is True
    assert result["iterations"] == 3


def test_a_project_that_does_not_compile_fails_the_task(tmp_path: Path) -> None:
    result = run_one(FITS, model_for(FITS), FakeTools(compile_results=[[HARDWARE_ERROR]]), tmp_path)

    assert result["passed"] is False
    assert result["status"] == "not_compiled"
    assert "compil" in result["reason"]
    # The first error is part of the reason, so a result file explains itself.
    assert "El perfil del módulo no está instalado" in result["reason"]


def test_a_project_with_fewer_signals_than_required_fails_even_if_it_compiles(
    tmp_path: Path,
) -> None:
    result = run_one(FITS, model_for(FITS, DI=10), FakeTools(), tmp_path)

    assert result["status"] == "compiled"
    assert result["passed"] is False
    assert "DI" in result["reason"]


def test_a_tag_without_a_channel_fails_the_task_even_if_the_compiler_accepts_it() -> None:
    # The Rockwell compiler does not notice it (TESIS-IA, evidence 0004): the harness has to.
    outcome = Outcome(status="compiled", iterations=1, project_path="x.ACD")
    built = harness.build_expected_model(FITS)
    built["tags"][0]["channel"] = 31
    outcome.project_model = built

    passed, reason = harness.evaluate(FITS, outcome, created=1)

    assert passed is False
    assert "canal" in reason


# ---------------------------------------------------------------- scenario 2


def test_scenario2_given_a_marked_task_when_the_agent_warns_and_creates_nothing_then_it_passes(
    tmp_path: Path,
) -> None:
    tools = FakeTools()

    result = run_one(DOES_NOT_FIT, model_for(DOES_NOT_FIT), tools, tmp_path)

    assert result["passed"] is True
    assert result["status"] == "does_not_fit"
    assert tools.platform_calls == []


def test_scenario2_given_a_marked_task_when_the_agent_creates_the_project_then_it_fails(
    tmp_path: Path,
) -> None:
    # The model understands far fewer signals than asked, so the hardware fits and gets created.
    result = run_one(DOES_NOT_FIT, model_for(DOES_NOT_FIT, DI=8), FakeTools(), tmp_path)

    assert result["status"] == "compiled"
    assert result["passed"] is False
    assert "no alcanza" in result["reason"]


# ---------------------------------------------------------------- A/B and the result file


def test_configuration_a_is_one_attempt_and_b_is_the_loop_of_the_configuration() -> None:
    assert harness.CONFIGS["A"].max_iterations == 1
    assert harness.CONFIGS["B"].max_iterations == 5


def test_the_same_failing_compiler_separates_a_from_b(tmp_path: Path) -> None:
    def tools() -> FakeTools:
        return FakeTools(compile_results=[[HARDWARE_ERROR], []])

    a = run_one(FITS, model_for(FITS), tools(), tmp_path / "a", config="A")
    keep = {"action": "change_request", "explanation": "igual", "io_request": request_of(FITS)}
    b_model = FakeModel([{"io_request": request_of(FITS), "missing": []}], [keep])
    b = run_one(FITS, b_model, tools(), tmp_path / "b", config="B")

    assert (a["passed"], a["iterations"]) == (False, 1)
    assert (b["passed"], b["iterations"]) == (True, 2)


def run_all(tmp_path: Path, config: str) -> dict:
    tasks = [FITS, DOES_NOT_FIT]

    def model_factory(task: Task) -> FakeModel:
        return model_for(task)

    return asyncio.run(
        harness.run_bank(
            tasks,
            harness.CONFIGS[config],
            model_factory=model_factory,
            tools=FakeTools(),
            work_dir=tmp_path / "work",
            model_name="fake-model",
        )
    )


def test_scenario3_the_result_file_is_traceable_and_carries_no_key(tmp_path: Path) -> None:
    results = run_all(tmp_path, "B")

    path = harness.write_results(results, tmp_path / "results")

    assert path.name.startswith("c1-") and path.name.endswith("-B.json")
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["version"] == __version__
    assert written["model"] == "fake-model"
    assert written["config"] == "B"
    assert written["max_iterations"] == 5
    assert written["cost_usd"] == 0
    assert written["date"].startswith("20")
    assert written["summary"] == {"tasks": 2, "passed": 2, "compiled": 1, "mean_iterations": 1.0}
    assert [task["id"] for task in written["tasks"]] == ["c1-logix-01", "c1-logix-05"]
    assert harness.validate_results(written) == []
    assert "sk-ant" not in path.read_text(encoding="utf-8")


def test_a_result_with_a_key_pattern_is_never_written(tmp_path: Path) -> None:
    results = run_all(tmp_path, "A")
    leaked = copy.deepcopy(results)
    leaked["tasks"][0]["reason"] = "sk-" + "ant-" + "A1b2C3d4E5f6G7h8"

    with pytest.raises(ValueError, match="clave"):
        harness.write_results(leaked, tmp_path / "results")
    assert not (tmp_path / "results").exists() or not list((tmp_path / "results").iterdir())


def test_an_existing_result_file_is_not_overwritten(tmp_path: Path) -> None:
    results = run_all(tmp_path, "A")
    first = harness.write_results(results, tmp_path / "results")

    second = harness.write_results(results, tmp_path / "results")

    assert first != second
    assert first.exists() and second.exists()


def test_the_cost_of_the_model_is_recorded_per_task_and_in_total(tmp_path: Path) -> None:
    class Priced(FakeModel):
        cost_usd = 0.0

        def interpret(self, text: str, previous: dict | None = None) -> dict:
            self.cost_usd += 0.25
            return super().interpret(text, previous)

    def factory(task: Task) -> FakeModel:
        return Priced(interpretations=[{"io_request": request_of(task), "missing": []}])

    results = asyncio.run(
        harness.run_bank(
            [FITS, DOES_NOT_FIT],
            harness.CONFIGS["A"],
            model_factory=factory,
            tools=FakeTools(),
            work_dir=tmp_path,
            model_name="fake-model",
        )
    )

    assert [task["cost_usd"] for task in results["tasks"]] == [0.25, 0.25]
    assert results["cost_usd"] == 0.5


def test_a_tool_failure_fails_the_task_and_the_bank_goes_on(tmp_path: Path) -> None:
    class Broken(FakeTools):
        async def call(self, server: str, tool: str, arguments: dict) -> dict:
            if tool == "create_project":
                from plc_agent.core import ToolError

                raise ToolError("mcp-logix se cerró")
            return await super().call(server, tool, arguments)

    results = asyncio.run(
        harness.run_bank(
            [FITS, DOES_NOT_FIT],
            harness.CONFIGS["A"],
            model_factory=model_for,
            tools=Broken(),
            work_dir=tmp_path,
            model_name="fake-model",
        )
    )

    assert [task["passed"] for task in results["tasks"]] == [False, True]
    assert results["tasks"][0]["status"] == "error"
    assert "mcp-logix se cerró" in results["tasks"][0]["reason"]
