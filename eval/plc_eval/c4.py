"""Bank and harness of C4: edit the logic of an existing block, without collateral changes.

A problem of the bank is a starting block (a reference solution of the bank of C5), the request
of the engineer, the networks that must stay equal and a functional test of the new behaviour.
Every problem runs on both platforms, so the bank has two tasks per problem.

The harness prepares each task without the model under test: ``C1Flow`` creates the project with
a scripted request and ``C5Flow`` imports and calls the starting block from a script. Then
``EditFlow``, the same core the console uses, reads the block, asks the model for the edit and
checks it. A task is solved when the edited block compiles in the engineering software, passes
its test in the simulation of the intermediate model **and** keeps equal every network the task
requires unchanged.

That last criterion is the bank's own. The flow rejects what the model changed without
declaring it; the bank also fails an edit that declares, and changes, a network the request did
not ask to touch.

Configuration A is a single proposal of the model; configuration B is the correction loop.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from plc_agent import __version__
from plc_agent.c4 import EditFlow
from plc_agent.c5 import BlockTarget, C5Flow
from plc_agent.core import C1Flow, ModelError, Outcome, Settings, ToolError, Tools
from plc_eval.bank import EVAL_DIR, problems
from plc_eval.c5 import PROJECT_SIGNALS, _detail, _ProjectModel, interface_of
from plc_eval.harness import _KEY_PATTERN, AutoUi, RunConfig

TASKS_DIR = EVAL_DIR / "tasks" / "c4"
PLATFORMS = ("tia", "logix")
SOURCES = ("contract", "collateral", "verifier", "import", "compiler", "simulation")
PROJECT_NAME = "Banco_C4"

# Reasons recorded in the result files: Spanish, like everything the author reads.
REASON_OK = "compila, pasa la simulación y no tiene cambios colaterales"
REASON_START = "no se pudo preparar el proyecto de partida ({status}){detail}"
REASON_NOT_COMPILED = "no compiló ({status}){detail}"
REASON_NOT_CORRECT = "compiló, pero no pasó la simulación{detail}"
REASON_COLLATERAL = (
    "compiló y pasó la simulación, pero cambió una red que debía quedar igual (cambio colateral)"
)
REASON_NOT_APPLIED = "no se dio por aplicada ({status}){detail}"


@dataclass(frozen=True)
class C4Problem:
    """One problem of the bank, the same for both platforms."""

    id: str
    kind: str
    title: str
    prompt: str
    start_from: str
    block: dict[str, Any]
    unchanged: tuple[int, ...]
    wrong_fails: str
    test: dict[str, Any]
    platforms: tuple[str, ...] = PLATFORMS


@dataclass(frozen=True)
class C4Task:
    """A problem on one platform: what the harness runs."""

    id: str
    problem: str
    platform: str
    kind: str
    title: str
    prompt: str
    block: dict[str, Any]
    unchanged: tuple[int, ...]
    test: dict[str, Any]


def load_problems(folder: Path | None = None) -> list[C4Problem]:
    """Every problem of the bank, in id order; ``ValueError`` when a file breaks its schema."""
    found = []
    for path in sorted((folder or TASKS_DIR).glob("c4-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        issues = problems("c4_task", data)
        if issues:
            raise ValueError(f"{path.name}: {issues[0]}")
        found.append(
            C4Problem(
                id=data["id"],
                kind=data["kind"],
                title=data["title"],
                prompt=data["prompt"],
                start_from=data["start_from"],
                block=data["block"],
                unchanged=tuple(data["unchanged_networks"]),
                wrong_fails=data["wrong_fails"],
                test=data["ladder_test"],
                platforms=tuple(data["platforms"]),
            )
        )
    return found


def load_tasks(folder: Path | None = None) -> list[C4Task]:
    """One task per problem and platform: ``c4-tia-01``, ``c4-logix-01``…"""
    return [
        C4Task(
            id=problem.id.replace("c4-", f"c4-{platform}-"),
            problem=problem.id,
            platform=platform,
            kind=problem.kind,
            title=problem.title,
            prompt=problem.prompt,
            block=problem.block,
            unchanged=problem.unchanged,
            test=problem.test,
        )
        for problem in load_problems(folder)
        for platform in problem.platforms
    ]


def _edit(kind: str, problem_id: str) -> dict[str, Any]:
    return json.loads((TASKS_DIR / kind / f"{problem_id}.json").read_text(encoding="utf-8"))


def reference(problem_id: str) -> dict[str, Any]:
    """The project's own edit (a ``ladder_edit``) of a problem: it meets the three criteria."""
    return _edit("reference", problem_id)


def wrong(problem_id: str) -> dict[str, Any]:
    """A deliberately wrong edit: valid in form, it fails by the criterion the problem names."""
    return _edit("wrong", problem_id)


def unchanged_kept(task: C4Problem | C4Task, block: dict[str, Any]) -> bool:
    """Whether every network the task requires unchanged is, as it was, in the edited block."""
    return all(task.block["networks"][number - 1] in block["networks"] for number in task.unchanged)


class _StartModel:
    """The "model" of the preparation: it already has the project request and the block."""

    def __init__(self, request: dict[str, Any], block: dict[str, Any]) -> None:
        self._project = _ProjectModel(request)
        self._block = block

    def interpret(self, text: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._project.interpret(text, previous)

    def propose_fix(self, *_: Any) -> dict[str, Any]:
        return self._project.propose_fix()

    def generate_block(self, request: dict[str, Any]) -> dict[str, Any]:
        return {"block": json.loads(json.dumps(self._block)), "explanation": ""}

    def edit_block(self, request: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


async def _prepare(task: C4Task, tools: Tools, folder: Path) -> tuple[BlockTarget | None, Outcome]:
    """Create the project and put the starting block in it, called from the program."""
    request = {
        "platform": task.platform,
        "project_name": PROJECT_NAME,
        "signals": dict(PROJECT_SIGNALS),
        "reserve_percent": 0,
    }
    model = _StartModel(request, task.block)
    settings = Settings(work_dir=folder, max_iterations=1, color=False)
    project = await C1Flow(model, tools, AutoUi(), settings).run(task.title)
    if project.status != "compiled":
        return None, project
    target = BlockTarget.from_outcome(project)
    placed = await C5Flow(model, tools, AutoUi(), settings).run(
        task.title, target, interface=interface_of(task.block)
    )
    return (target if placed.status == "compiled" else None), placed


async def run_task(
    task: C4Task, model: Any, tools: Tools, work_dir: Path, config: RunConfig
) -> dict[str, Any]:
    """Run one task with one configuration and return its row of the result file."""
    folder = work_dir / task.id
    cost_before = float(getattr(model, "cost_usd", 0.0))
    started = time.perf_counter()
    row: dict[str, Any] = {
        "id": task.id,
        "problem": task.problem,
        "platform": task.platform,
        "kind": task.kind,
        "passed": False,
        "compiled": False,
        "functional_passed": None,
        "collateral_free": None,
        "status": "error",
        "reason": "",
        "iterations": 0,
        "rejections": [],
        "edit": None,
        "restored": False,
    }
    try:
        target, prepared = await _prepare(task, tools, folder)
        if target is None:
            row["status"] = "project_not_created"
            row["reason"] = REASON_START.format(status=prepared.status, detail=_detail(prepared))
        else:
            outcome = await EditFlow(
                model,
                tools,
                AutoUi(),
                Settings(work_dir=folder, max_iterations=config.max_iterations, color=False),
            ).run(task.prompt, target, block_name=task.block["name"], test=task.test)
            row["status"] = outcome.status
            row["iterations"] = outcome.iterations
            row["compiled"] = outcome.block_compiled
            row["functional_passed"] = outcome.functional_passed
            row["edit"] = outcome.edit
            row["restored"] = outcome.restored
            if outcome.block is not None:
                row["collateral_free"] = unchanged_kept(task, outcome.block)
            row["rejections"] = [
                {
                    "iteration": rejection["iteration"],
                    "source": rejection["source"],
                    "errors": len(rejection["errors"]),
                }
                for rejection in outcome.rejections
            ]
            applied = outcome.status == "compiled" and outcome.functional_passed is True
            row["passed"] = applied and row["collateral_free"] is True
            if row["passed"]:
                row["reason"] = REASON_OK
            elif applied:
                row["reason"] = REASON_COLLATERAL
            elif outcome.status in ("not_verified", "cancelled", "not_editable"):
                row["reason"] = REASON_NOT_APPLIED.format(
                    status=outcome.status, detail=_detail(outcome)
                )
            elif outcome.block_compiled:
                row["reason"] = REASON_NOT_CORRECT.format(detail=_detail(outcome))
            else:
                row["reason"] = REASON_NOT_COMPILED.format(
                    status=outcome.status, detail=_detail(outcome)
                )
    except (ToolError, ModelError) as error:
        row["status"], row["reason"] = "error", str(error)
    row["seconds"] = round(time.perf_counter() - started, 2)
    row["cost_usd"] = round(float(getattr(model, "cost_usd", 0.0)) - cost_before, 6)
    return row


async def run_bank(
    tasks: list[C4Task],
    config: RunConfig,
    *,
    repetition: int,
    model_factory: Callable[[C4Task], Any],
    tools: Tools,
    work_dir: Path,
    model_name: str,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run every task once with one configuration; the content of one result file."""
    rows = []
    for task in tasks:
        folder = work_dir / f"{config.name}-r{repetition}"
        row = await run_task(task, model_factory(task), tools, folder, config)
        rows.append(row)
        if progress:
            progress(row)
    solved = [row for row in rows if row["passed"]]
    by_source = dict.fromkeys(SOURCES, 0)
    for row in rows:
        for rejection in row["rejections"]:
            by_source[rejection["source"]] += 1
    return {
        "capability": "c4",
        "version": __version__,
        "model": model_name,
        "date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config": config.name,
        "repetition": repetition,
        "max_iterations": config.max_iterations,
        "cost_usd": round(sum(row["cost_usd"] for row in rows), 6),
        "summary": {
            "tasks": len(rows),
            "passed": len(solved),
            "compiled": sum(1 for row in rows if row["compiled"]),
            "functional_passed": sum(1 for row in rows if row["functional_passed"]),
            "collateral_free": sum(1 for row in rows if row["collateral_free"]),
            "first_attempt": sum(1 for row in solved if row["iterations"] == 1),
            "mean_iterations": (
                round(sum(row["iterations"] for row in solved) / len(solved), 2) if solved else None
            ),
            "rejections_by_source": by_source,
        },
        "tasks": rows,
    }


def write_results(results: dict[str, Any], folder: Path) -> Path:
    """Write ``c4-<date>-<config>-r<repetition>.json`` and return its path.

    A result that breaks its schema or holds a key pattern is not written, and an existing file
    is never overwritten: a second run of the same day gets a numbered name.
    """
    found = problems("c4_result", results)
    if found:
        raise ValueError(f"el resultado no cumple su esquema: {found[0]}")
    text = json.dumps(results, ensure_ascii=False, indent=2) + "\n"
    if _KEY_PATTERN.search(text):
        raise ValueError("el resultado contiene un patrón de clave; no se escribe")
    folder.mkdir(parents=True, exist_ok=True)
    day = results["date"][:10]
    tail = f"{results['config']}-r{results['repetition']}.json"
    path = folder / f"c4-{day}-{tail}"
    number = 2
    while path.exists():
        path = folder / f"c4-{day}-run{number}-{tail}"
        number += 1
    path.write_text(text, encoding="utf-8", newline="\n")
    return path
