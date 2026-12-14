"""TESIS-EVAL-C4-BANCO: the bank of edits (C4) and its harness, with a fake model and fake servers.

A problem is a starting block (a reference solution of the bank of C5), the engineer's request,
the networks that must stay equal and a test of the new behaviour. Scenario 1: every reference
edit compiles, passes its test and has no collateral change. Scenario 2: every deliberately
wrong edit fails by the criterion it was written for. Scenario 3: a run writes a traceable
result file.
"""

import asyncio
import json
from pathlib import Path

import pytest

import plc_contract
from fakes import COMPILER_ERROR, FakeModel, FakeTools
from mcp_dominio.ladder_diff import diff_ladder_blocks
from mcp_dominio.ladder_simulator import simulate_ladder_block
from mcp_dominio.ladder_verifier import verify_ladder_block
from plc_agent import __version__
from plc_eval import c4, c5, harness, summary
from plc_eval.bank import EVAL_DIR, problems

TASKS = c4.load_tasks()
PROBLEMS = c4.load_problems()


def by_id(task_id: str) -> c4.C4Task:
    return next(task for task in TASKS if task.id == task_id)


# ---------------------------------------------------------------- scenario 1: the bank


def test_the_bank_has_five_kinds_of_edit_for_both_platforms() -> None:
    assert [problem.kind for problem in PROBLEMS] == [
        "parametro",
        "condicion",
        "agregar_red",
        "quitar_red",
        "dos_redes",
    ]
    assert len(TASKS) == 10
    assert {task.platform for task in TASKS} == {"tia", "logix"}
    assert by_id("c4-tia-01").problem == by_id("c4-logix-01").problem == "c4-01"
    assert by_id("c4-tia-03").prompt == by_id("c4-logix-03").prompt


def test_every_problem_file_is_valid_and_named_after_its_id() -> None:
    for path in sorted(c4.TASKS_DIR.glob("c4-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert problems("c4_task", data) == [], path.name
        assert data["id"] == path.stem


@pytest.mark.parametrize("problem", PROBLEMS, ids=lambda problem: problem.id)
def test_the_starting_block_is_a_reference_of_the_bank_of_c5_and_the_request_names_it(
    problem: c4.C4Problem,
) -> None:
    assert problem.block == c5.reference(problem.start_from)
    assert problem.block["name"] in problem.prompt
    # The edit is needed: the block as it is does not pass the test of the new behaviour.
    assert simulate_ladder_block(problem.block, problem.test)["passed"] is False


@pytest.mark.parametrize("problem", PROBLEMS, ids=lambda problem: problem.id)
def test_scenario1_the_reference_edit_passes_its_test_and_has_no_collateral_change(
    problem: c4.C4Problem,
) -> None:
    reference = c4.reference(problem.id)
    block = reference["block"]

    assert plc_contract.validate("ladder_edit", reference) == []
    for platform in ("tia", "logix"):
        assert verify_ladder_block(platform, block)["errors"] == []
    result = simulate_ladder_block(block, problem.test)
    assert result["error"] is None
    assert result["passed"] is True, [step for step in result["steps"] if not step["matches"]]
    # What it declares is exactly what code finds.
    diff = diff_ladder_blocks(problem.block, block)
    assert [pair["index"] for pair in diff["changed"]] == reference["changed_networks"]
    assert diff["added"] == reference["added_networks"]
    assert diff["removed"] == reference["removed_networks"]
    assert diff["name_changed"] is False
    assert [item for item in diff["interface_changes"] if item["section"] != "statics"] == []
    assert c4.unchanged_kept(problem, block) is True
    # Every network of the starting block is either declared or required to stay equal.
    touched = set(reference["changed_networks"]) | set(reference["removed_networks"])
    assert touched | set(problem.unchanged) == set(range(1, len(problem.block["networks"]) + 1))
    assert touched & set(problem.unchanged) == set()


def test_the_bank_has_wrong_edits_for_both_criteria() -> None:
    assert sorted({problem.wrong_fails for problem in PROBLEMS}) == ["collateral", "simulation"]


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.id)
def test_scenario2_the_wrong_edit_fails_by_the_criterion_it_was_written_for(
    task: c4.C4Task, tmp_path: Path
) -> None:
    wrong = c4.wrong(task.problem)
    problem = next(item for item in PROBLEMS if item.id == task.problem)
    assert plc_contract.validate("ladder_edit", wrong) == []
    assert verify_ladder_block(task.platform, wrong["block"])["errors"] == []

    row = run_one(task, FakeModel(edits=[wrong]), tmp_path, "A")

    assert row["passed"] is False
    assert [rejection["source"] for rejection in row["rejections"]] == [problem.wrong_fails]
    if problem.wrong_fails == "simulation":
        assert row["compiled"] is True and row["functional_passed"] is False
    else:
        assert row["compiled"] is False and row["collateral_free"] is False


# ---------------------------------------------------------------- the harness


def run_one(
    task: c4.C4Task,
    model: FakeModel,
    tmp_path: Path,
    config: str,
    tools: FakeTools | None = None,
) -> dict:
    tools = tools or FakeTools()
    return asyncio.run(c4.run_task(task, model, tools, tmp_path, harness.CONFIGS[config]))


def test_a_reference_edit_solves_the_task_at_the_first_attempt(tmp_path: Path) -> None:
    task = by_id("c4-logix-01")
    tools = FakeTools()
    model = FakeModel(edits=[c4.reference("c4-01")])

    row = run_one(task, model, tmp_path, "A", tools)

    assert row["passed"] is True
    assert (row["compiled"], row["functional_passed"], row["collateral_free"]) == (True, True, True)
    assert row["iterations"] == 1 and row["rejections"] == []
    assert row["edit"] == {"changed": [2], "added": [], "removed": [], "statics": []}
    assert (row["id"], row["problem"], row["platform"], row["kind"]) == (
        "c4-logix-01",
        "c4-01",
        "logix",
        "parametro",
    )
    # The project and the starting block are prepared without the model under test.
    names = tools.names("logix")
    assert names[:2] == ["create_project", "compile_project"]
    assert "add_block_call" in names
    assert names.index("add_block_call") < names.index("export_block")
    assert model.block_calls == [] and model.interpret_calls == []
    assert model.edit_calls[0]["request"] == task.prompt
    assert model.edit_calls[0]["block"]["name"] == "Estrella_Triangulo"


def test_a_model_right_at_the_second_proposal_fails_a_and_passes_b_in_two(tmp_path: Path) -> None:
    task = by_id("c4-tia-02")
    edits = [c4.wrong("c4-02"), c4.reference("c4-02")]

    in_a = run_one(task, FakeModel(edits=list(edits)), tmp_path / "a", "A")
    in_b = run_one(task, FakeModel(edits=list(edits)), tmp_path / "b", "B")

    assert in_a["passed"] is False and in_a["status"] == "not_compiled"
    assert in_a["rejections"] == [{"iteration": 1, "source": "collateral", "errors": 1}]
    assert in_b["passed"] is True and in_b["iterations"] == 2
    assert in_b["rejections"] == [{"iteration": 1, "source": "collateral", "errors": 1}]
    assert in_b["collateral_free"] is True


def test_an_edit_that_declares_a_network_the_task_requires_unchanged_is_not_solved(
    tmp_path: Path,
) -> None:
    # The flow accepts a declared change; the bank still requires that network to stay equal.
    task = by_id("c4-tia-05")
    declared = c4.wrong("c4-05")
    declared["changed_networks"] = [1, 2, 3]

    row = run_one(task, FakeModel(edits=[declared]), tmp_path, "A")

    assert row["status"] == "compiled" and row["functional_passed"] is True
    assert row["collateral_free"] is False
    assert row["passed"] is False
    assert "colateral" in row["reason"]


def test_a_start_that_cannot_be_prepared_fails_the_task_without_asking_the_model(
    tmp_path: Path,
) -> None:
    task = by_id("c4-logix-04")
    model = FakeModel(edits=[c4.reference("c4-04")])

    row = run_one(task, model, tmp_path, "A", FakeTools(compile_results=[[COMPILER_ERROR]]))

    assert row["passed"] is False
    assert row["status"] == "project_not_created"
    assert model.edit_calls == []


def test_a_tool_failure_fails_the_task_and_does_not_stop_the_bank(tmp_path: Path) -> None:
    class Broken(FakeTools):
        async def call(self, server: str, tool: str, arguments: dict) -> dict:
            if tool == "export_block":
                from plc_agent.core import ToolError

                raise ToolError("La herramienta export_block de tia falló: servidor caído")
            return await super().call(server, tool, arguments)

    results = asyncio.run(
        c4.run_bank(
            [by_id("c4-tia-01"), by_id("c4-tia-02")],
            harness.CONFIGS["A"],
            repetition=1,
            model_factory=lambda task: FakeModel(edits=[c4.reference(task.problem)]),
            tools=Broken(),
            work_dir=tmp_path,
            model_name="modelo-falso",
        )
    )

    assert [row["status"] for row in results["tasks"]] == ["error", "error"]
    assert "servidor caído" in results["tasks"][0]["reason"]


# ---------------------------------------------------------------- scenario 3: result files


def bank_results(tmp_path: Path, config: str = "B", repetition: int = 1) -> dict:
    tasks = [by_id("c4-tia-01"), by_id("c4-logix-02"), by_id("c4-tia-03")]

    def factory(task: c4.C4Task) -> FakeModel:
        if task.id == "c4-tia-03":
            return FakeModel(edits=[c4.reference(task.problem)])
        return FakeModel(edits=[c4.wrong(task.problem), c4.reference(task.problem)])

    return asyncio.run(
        c4.run_bank(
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

    assert problems("c4_result", results) == []
    assert results["capability"] == "c4"
    assert results["version"] == __version__
    assert results["model"] == "modelo-falso"
    assert results["config"] == "B" and results["repetition"] == 2
    assert results["cost_usd"] == 0
    assert results["summary"] == {
        "tasks": 3,
        "passed": 3,
        "compiled": 3,
        "functional_passed": 3,
        "collateral_free": 3,
        "first_attempt": 1,
        "mean_iterations": pytest.approx(1.67, abs=0.01),
        "rejections_by_source": {
            "contract": 0,
            "collateral": 1,
            "verifier": 0,
            "import": 0,
            "compiler": 0,
            "simulation": 1,
        },
    }


def test_a_and_b_are_reported_as_they_come_out(tmp_path: Path) -> None:
    in_a = bank_results(tmp_path, "A")

    assert in_a["summary"]["passed"] == 1
    assert in_a["summary"]["compiled"] == 2
    assert in_a["summary"]["collateral_free"] == 2
    assert in_a["summary"]["rejections_by_source"]["collateral"] == 1


def test_the_result_file_is_named_by_capability_config_and_repetition(tmp_path: Path) -> None:
    results = bank_results(tmp_path / "work", "A", repetition=3)

    path = c4.write_results(results, tmp_path / "results")
    again = c4.write_results(results, tmp_path / "results")

    day = results["date"][:10]
    assert path.name == f"c4-{day}-A-r3.json"
    assert again.name == f"c4-{day}-run2-A-r3.json"  # an existing file is never overwritten
    assert json.loads(path.read_text(encoding="utf-8")) == results


def test_a_c4_result_with_a_key_pattern_is_never_written(tmp_path: Path) -> None:
    results = bank_results(tmp_path / "work")
    results["tasks"][0]["reason"] = "sk-" + "ant-" + "abcdefgh12345678"

    with pytest.raises(ValueError, match="clave"):
        c4.write_results(results, tmp_path / "results")


def test_the_results_of_c1_and_c5_already_versioned_still_validate() -> None:
    for prefix, schema in (("c1", "result"), ("c5", "c5_result")):
        for path in sorted((EVAL_DIR / "results").glob(f"{prefix}-*.json")):
            assert problems(schema, json.loads(path.read_text(encoding="utf-8"))) == [], path.name


def test_the_cli_selects_the_bank_of_edits() -> None:
    from plc_eval import cli

    arguments = cli.parse(["--capability", "c4", "--config", "A", "--repetitions", "3"])

    assert arguments.capability == "c4" and arguments.repetitions == 3


# ---------------------------------------------------------------- the summary


def test_the_summary_of_c4_comes_from_the_files_and_counts_the_collateral_changes(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "results"
    c4.write_results(bank_results(tmp_path / "a", "A"), folder)
    c4.write_results(bank_results(tmp_path / "b", "B"), folder)

    groups = summary.summarize(folder, "c4")
    lines = summary.table(groups, "c4")

    assert groups[("tia", "A")]["runs"] == 2
    assert groups[("tia", "A")]["passed"] == 1
    assert groups[("tia", "A")]["collateral_free"] == 2
    assert groups[("logix", "A")]["collateral_free"] == 0
    assert groups[("logix", "B")]["passed"] == 1
    assert groups[("logix", "B")]["rejections"] == {"collateral": 1}
    assert "Sin cambios colaterales" in lines[0]
    assert any(line.startswith("| TIA Portal | A | 2 | 1 |") for line in lines)


def test_the_summary_of_c5_is_what_it_was() -> None:
    groups = summary.summarize(EVAL_DIR / "results")

    assert "Sin cambios colaterales" not in summary.table(groups)[0]


def test_scenario3_of_the_runs_a_missing_cpu_password_stops_a_run_with_tia_tasks() -> None:
    from plc_eval import cli

    assert cli.missing_tia_password({"tia", "logix"}, {}) is True
    assert cli.missing_tia_password({"tia"}, {"PLC_TIA_CPU_PASSWORD": ""}) is True
    assert cli.missing_tia_password({"logix"}, {}) is False
    assert cli.missing_tia_password({"tia"}, {"PLC_TIA_CPU_PASSWORD": "x"}) is False
