"""TESIS-EVAL-C5-BANCO: the bank of C5 and its harness, with a fake model and fake servers.

Scenario 1: the bank is coherent (every test passes with its own reference solution and fails
with a deliberately wrong one). Scenario 2: a model that gets it right at the second proposal is
not solved in A and solved in two iterations in B, with the source of the rejection.
"""

import asyncio
import json
from pathlib import Path

import pytest

from fakes import COMPILER_ERROR, FakeModel, FakeTools
from mcp_dominio.ladder_simulator import simulate_ladder_block
from mcp_dominio.ladder_verifier import verify_ladder_block
from plc_agent import __version__
from plc_agent.core import ModelError
from plc_eval import c5, harness
from plc_eval.bank import EVAL_DIR, problems

TASKS = c5.load_tasks()
PROBLEMS = c5.load_problems()


def by_id(task_id: str) -> c5.C5Task:
    return next(task for task in TASKS if task.id == task_id)


# ---------------------------------------------------------------- scenario 1: the bank


def test_scenario1_the_bank_has_ten_problems_in_three_levels_for_both_platforms() -> None:
    assert len(PROBLEMS) == 10
    levels = [problem.level for problem in PROBLEMS]
    assert (levels.count("basico"), levels.count("intermedio"), levels.count("avanzado")) == (
        3,
        4,
        3,
    )
    assert len(TASKS) == 20
    assert {task.platform for task in TASKS} == {"tia", "logix"}
    assert len({task.id for task in TASKS}) == 20
    assert by_id("c5-tia-01").problem == by_id("c5-logix-01").problem == "c5-01"


def test_scenario1_every_problem_file_is_valid_and_named_after_its_id() -> None:
    for path in sorted(c5.TASKS_DIR.glob("c5-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert problems("c5_task", data) == [], path.name
        assert data["id"] == path.stem


def test_both_platforms_get_the_same_statement_interface_and_test() -> None:
    for problem in PROBLEMS:
        tia, logix = (
            by_id(problem.id.replace("c5-", "c5-tia-")),
            by_id(problem.id.replace("c5-", "c5-logix-")),
        )
        assert tia.prompt == logix.prompt
        assert tia.interface == logix.interface
        assert tia.test == logix.test


@pytest.mark.parametrize("problem", PROBLEMS, ids=lambda problem: problem.id)
def test_the_statement_names_every_variable_of_the_required_interface(
    problem: c5.C5Problem,
) -> None:
    for section in ("inputs", "outputs"):
        for variable in problem.interface[section]:
            assert variable["name"] in problem.prompt
            assert variable["type"] in problem.prompt


@pytest.mark.parametrize("problem", PROBLEMS, ids=lambda problem: problem.id)
def test_scenario1_the_reference_solution_is_valid_on_both_platforms_and_passes_its_test(
    problem: c5.C5Problem,
) -> None:
    reference = c5.reference(problem.id)

    for platform in ("tia", "logix"):
        assert verify_ladder_block(platform, reference)["errors"] == []
    assert c5.interface_of(reference) == problem.interface
    result = simulate_ladder_block(reference, problem.test)
    assert result["error"] is None
    assert result["passed"] is True, [step for step in result["steps"] if not step["matches"]]


@pytest.mark.parametrize("problem", PROBLEMS, ids=lambda problem: problem.id)
def test_scenario1_a_deliberately_wrong_solution_fails_the_test(problem: c5.C5Problem) -> None:
    wrong = c5.wrong(problem.id)

    # It is wrong in what it does, not in its form: the verifier accepts it and the test catches it.
    assert verify_ladder_block("tia", wrong)["errors"] == []
    assert c5.interface_of(wrong) == problem.interface
    result = simulate_ladder_block(wrong, problem.test)
    assert result["error"] is None
    assert result["passed"] is False


def test_the_problems_that_need_the_wide_group_of_instructions_are_marked() -> None:
    marked = {problem.id: problem.uses for problem in PROBLEMS if problem.uses}

    assert marked == {"c5-07": ["movimientos"], "c5-10": ["flancos"]}
    for problem in PROBLEMS:
        text = json.dumps(c5.reference(problem.id))
        assert ('"MOVE"' in text) == ("movimientos" in problem.uses)
        assert ('"P"' in text or '"N"' in text) == ("flancos" in problem.uses)


def test_the_project_of_the_bank_has_enough_digital_signals_for_every_problem() -> None:
    for problem in PROBLEMS:
        booleans = [
            variable for variable in problem.interface["inputs"] if variable["type"] == "BOOL"
        ]
        assert len(booleans) <= c5.PROJECT_SIGNALS["DI"]
        assert len(problem.interface["outputs"]) <= c5.PROJECT_SIGNALS["DO"]


# ---------------------------------------------------------------- scenario 2: the harness


def model_for(task: c5.C5Task, *blocks: dict) -> FakeModel:
    request = c5.project_request(task)
    return FakeModel(interpretations=[{"io_request": request, "missing": []}], blocks=list(blocks))


def run_one(
    task: c5.C5Task, model: FakeModel, tools: FakeTools, tmp_path: Path, config: str
) -> dict:
    return asyncio.run(c5.run_task(task, model, tools, tmp_path, harness.CONFIGS[config]))


def test_a_reference_solution_solves_the_task_at_the_first_attempt(tmp_path: Path) -> None:
    task = by_id("c5-logix-04")
    tools = FakeTools()

    row = run_one(task, model_for(task, c5.reference("c5-04")), tools, tmp_path, "A")

    assert row["passed"] is True
    assert row["compiled"] is True
    assert row["functional_passed"] is True
    assert row["iterations"] == 1
    assert row["rejections"] == []
    assert (row["id"], row["problem"], row["platform"], row["level"]) == (
        "c5-logix-04",
        "c5-04",
        "logix",
        "intermedio",
    )
    # The project is created by C1 inside the same run, then the block goes into it.
    assert tools.names("logix")[:3] == ["create_project", "compile_project", "list_blocks"]
    created = next(arguments for _, tool, arguments in tools.calls if tool == "create_project")
    assert str(tmp_path) in created["work_dir"]


def test_scenario2_a_model_right_at_the_second_proposal_fails_a_and_passes_b_in_two(
    tmp_path: Path,
) -> None:
    task = by_id("c5-tia-01")
    blocks = (c5.wrong("c5-01"), c5.reference("c5-01"))

    in_a = run_one(task, model_for(task, *blocks), FakeTools(), tmp_path / "a", "A")
    in_b = run_one(task, model_for(task, *blocks), FakeTools(), tmp_path / "b", "B")

    assert in_a["passed"] is False
    assert in_a["compiled"] is True  # it compiled; the simulation is what rejected it
    assert in_a["functional_passed"] is False
    assert in_a["status"] == "not_correct"
    assert in_a["iterations"] == 1
    assert in_b["passed"] is True
    assert in_b["iterations"] == 2
    assert in_b["rejections"] == [{"iteration": 1, "source": "simulation", "errors": 1}]


def test_a_rejection_of_the_compiler_is_recorded_with_its_source(tmp_path: Path) -> None:
    task = by_id("c5-tia-03")
    first = c5.reference("c5-03")
    second = c5.reference("c5-03")
    second["networks"][0]["title"] = "Luz de alarma corregida"
    tools = FakeTools(compile_results=[[], [COMPILER_ERROR], []])  # the project, then the block

    row = run_one(task, model_for(task, first, second), tools, tmp_path, "B")

    assert row["passed"] is True
    assert row["iterations"] == 2
    assert row["rejections"] == [{"iteration": 1, "source": "compiler", "errors": 1}]


def test_a_block_that_never_compiles_is_not_solved_and_says_why(tmp_path: Path) -> None:
    task = by_id("c5-tia-01")
    tools = FakeTools(compile_results=[[], [COMPILER_ERROR]])

    row = run_one(task, model_for(task, c5.reference("c5-01")), tools, tmp_path, "A")

    assert row["passed"] is False
    assert row["compiled"] is False
    assert row["functional_passed"] is None
    assert row["status"] == "not_compiled"
    assert "compil" in row["reason"]


def test_a_project_that_cannot_be_created_fails_the_task_without_asking_the_model(
    tmp_path: Path,
) -> None:
    task = by_id("c5-logix-02")
    model = model_for(task, c5.reference("c5-02"))
    tools = FakeTools(compile_results=[[COMPILER_ERROR]])

    row = run_one(task, model, tools, tmp_path, "A")

    assert row["passed"] is False
    assert row["status"] == "project_not_created"
    assert model.block_calls == []


def test_a_tool_failure_fails_the_task_and_does_not_stop_the_bank(tmp_path: Path) -> None:
    class Broken(FakeTools):
        async def call(self, server: str, tool: str, arguments: dict) -> dict:
            if tool == "import_block":
                from plc_agent.core import ToolError

                raise ToolError("La herramienta import_block de tia falló: servidor caído")
            return await super().call(server, tool, arguments)

    tasks = [by_id("c5-tia-01"), by_id("c5-tia-04")]

    results = asyncio.run(
        c5.run_bank(
            tasks,
            harness.CONFIGS["A"],
            repetition=1,
            model_factory=lambda task: model_for(task, c5.reference(task.problem)),
            tools=Broken(),
            work_dir=tmp_path,
            model_name="modelo-falso",
        )
    )

    assert [row["status"] for row in results["tasks"]] == ["error", "error"]
    assert "servidor caído" in results["tasks"][0]["reason"]


class InterruptedModel(FakeModel):
    """Answers the first ``answers`` proposals and then fails as a cut-off answer does."""

    def __init__(self, answers: int, **options: object) -> None:
        super().__init__(**options)
        self._answers = answers

    def generate_block(self, request: dict) -> dict:
        if len(self.block_calls) >= self._answers:
            self.block_calls.append(request)
            raise ModelError("El modelo de lenguaje no respondió: finish_reason length")
        return super().generate_block(request)


def interrupted_for(task: c5.C5Task, answers: int, *blocks: dict) -> InterruptedModel:
    request = c5.project_request(task)
    return InterruptedModel(
        answers,
        interpretations=[{"io_request": request, "missing": []}],
        blocks=list(blocks),
    )


def test_a_model_failure_in_a_later_iteration_keeps_what_the_run_did_before(
    tmp_path: Path,
) -> None:
    """TESIS-BUGFIX-REGISTRO-CORRIDAS-FALLIDAS: the error does not erase the iterations."""
    task = by_id("c5-tia-01")
    model = interrupted_for(task, 1, c5.wrong("c5-01"))

    row = run_one(task, model, FakeTools(), tmp_path, "B")

    assert row["status"] == "error"
    assert "finish_reason length" in row["reason"]
    assert row["passed"] is False
    assert row["iterations"] == 2
    assert row["compiled"] is True
    assert row["functional_passed"] is False
    assert row["rejections"] == [{"iteration": 1, "source": "simulation", "errors": 1}]


def test_a_model_failure_at_the_first_proposal_is_recorded_in_iteration_one(
    tmp_path: Path,
) -> None:
    task = by_id("c5-tia-01")

    row = run_one(task, interrupted_for(task, 0, c5.wrong("c5-01")), FakeTools(), tmp_path, "B")

    assert row["status"] == "error"
    assert row["iterations"] == 1
    assert row["compiled"] is False
    assert row["functional_passed"] is None
    assert row["rejections"] == []


# ---------------------------------------------------------------- result files


def bank_results(tmp_path: Path, config: str = "B", repetition: int = 1) -> dict:
    tasks = [by_id("c5-tia-01"), by_id("c5-logix-01"), by_id("c5-tia-04")]

    def factory(task: c5.C5Task) -> FakeModel:
        if task.id == "c5-tia-04":
            return model_for(task, c5.reference(task.problem))
        return model_for(task, c5.wrong(task.problem), c5.reference(task.problem))

    return asyncio.run(
        c5.run_bank(
            tasks,
            harness.CONFIGS[config],
            repetition=repetition,
            model_factory=factory,
            tools=FakeTools(),
            work_dir=tmp_path,
            model_name="modelo-falso",
        )
    )


def test_scenario3_the_result_declares_version_model_date_cost_and_the_breakdown(
    tmp_path: Path,
) -> None:
    results = bank_results(tmp_path, "B", repetition=2)

    assert problems("c5_result", results) == []
    assert results["capability"] == "c5"
    assert results["version"] == __version__
    assert results["model"] == "modelo-falso"
    assert results["config"] == "B" and results["repetition"] == 2
    assert results["summary"] == {
        "tasks": 3,
        "passed": 3,
        "compiled": 3,
        "functional_passed": 3,
        "first_attempt": 1,
        "mean_iterations": pytest.approx(1.67, abs=0.01),
        "rejections_by_source": {
            "contract": 0,
            "verifier": 0,
            "import": 0,
            "compiler": 0,
            "simulation": 2,
        },
    }


def test_scenario4_a_and_b_are_reported_as_they_come_out(tmp_path: Path) -> None:
    in_a = bank_results(tmp_path / "a", "A")

    assert in_a["summary"]["passed"] == 1
    assert in_a["summary"]["compiled"] == 3
    assert in_a["summary"]["functional_passed"] == 1
    assert in_a["summary"]["rejections_by_source"]["simulation"] == 2


def test_the_result_file_is_named_by_capability_config_and_repetition(tmp_path: Path) -> None:
    results = bank_results(tmp_path / "work", "A", repetition=3)

    path = c5.write_results(results, tmp_path / "results")
    again = c5.write_results(results, tmp_path / "results")

    day = results["date"][:10]
    assert path.name == f"c5-{day}-A-r3.json"
    assert again.name == f"c5-{day}-run2-A-r3.json"  # an existing file is never overwritten
    assert json.loads(path.read_text(encoding="utf-8")) == results


def test_a_c5_result_with_a_key_pattern_is_never_written(tmp_path: Path) -> None:
    results = bank_results(tmp_path / "work")
    results["tasks"][0]["reason"] = "sk-" + "ant-" + "abcdefgh12345678"

    with pytest.raises(ValueError, match="clave"):
        c5.write_results(results, tmp_path / "results")


def test_the_results_of_c1_already_versioned_still_validate() -> None:
    for path in sorted((EVAL_DIR / "results").glob("c1-*.json")):
        assert problems("result", json.loads(path.read_text(encoding="utf-8"))) == [], path.name


def test_the_cli_selects_the_capability_and_the_repetitions() -> None:
    from plc_eval import cli

    arguments = cli.parse(
        ["--capability", "c5", "--config", "A", "--config", "B", "--repetitions", "3"]
    )

    assert arguments.capability == "c5"
    assert arguments.config == ["A", "B"]
    assert arguments.repetitions == 3
    assert cli.parse(["--config", "A"]).capability == "c1"
