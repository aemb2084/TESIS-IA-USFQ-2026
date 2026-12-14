"""Bank and harness of C5: create a block (FB or AOI) and include it in a program.

A problem of the bank is a statement in Spanish, the interface the block must have and a
functional test (``ladder_test``). Every problem runs on both platforms with the same statement
and the same test, so the bank has two tasks per problem.

The harness drives the same core the console uses: ``C1Flow`` creates the project inside the run
(with a scripted request: the model under test is not asked for it) and ``C5Flow`` generates,
verifies, imports, compiles, calls and simulates. A task is solved when the block compiles in the
engineering software **and** passes its test in the simulation of the intermediate model.

Configuration A is a single proposal of the model; configuration B is the correction loop;
configuration C is the loop with several proposals per iteration, of which code keeps the one
that gets furthest without the engineering software (TESIS-TASK-C5-CANDIDATOS). Every
rejection is recorded with its source (contract, verifier, import, compiler, simulation), so that
the results can tell who caught what even when A and B end the same.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from plc_agent import __version__
from plc_agent.c5 import BlockTarget, C5Flow
from plc_agent.core import (
    C1Flow,
    ModelError,
    ModelUnreachable,
    Outcome,
    Settings,
    ToolError,
    Tools,
)
from plc_eval.bank import EVAL_DIR, problems
from plc_eval.harness import _KEY_PATTERN, AutoUi, RunConfig

TASKS_DIR = EVAL_DIR / "tasks" / "c5"
PLATFORMS = ("tia", "logix")
SOURCES = ("contract", "verifier", "import", "compiler", "simulation")
MODEL_UNREACHABLE = "model_unreachable"
# The project every task gets: enough digital signals to wire any block of the bank.
PROJECT_SIGNALS = {"DI": 8, "DO": 8, "AI": 0, "AO": 0}
PROJECT_NAME = "Banco_C5"

# Reasons recorded in the result files: Spanish, like everything the author reads.
REASON_OK = "compila y pasa la simulación"
REASON_PROJECT = "no se pudo crear el proyecto de destino ({status}){detail}"
REASON_NOT_COMPILED = "no compiló ({status}){detail}"
REASON_NOT_CORRECT = "compiló, pero no pasó la simulación{detail}"


@dataclass(frozen=True)
class C5Problem:
    """One problem of the bank, the same for both platforms."""

    id: str
    level: str
    title: str
    prompt: str
    interface: dict[str, Any]
    test: dict[str, Any]
    uses: list[str] = field(default_factory=list)
    platforms: tuple[str, ...] = PLATFORMS


@dataclass(frozen=True)
class C5Task:
    """A problem on one platform: what the harness runs."""

    id: str
    problem: str
    platform: str
    level: str
    title: str
    prompt: str
    interface: dict[str, Any]
    test: dict[str, Any]
    uses: list[str] = field(default_factory=list)


def load_problems(folder: Path | None = None) -> list[C5Problem]:
    """Every problem of the bank, in id order; ``ValueError`` when a file breaks its schema."""
    found = []
    for path in sorted((folder or TASKS_DIR).glob("c5-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        issues = problems("c5_task", data)
        if issues:
            raise ValueError(f"{path.name}: {issues[0]}")
        found.append(
            C5Problem(
                id=data["id"],
                level=data["level"],
                title=data["title"],
                prompt=data["prompt"],
                interface=data["interface"],
                test=data["ladder_test"],
                uses=list(data["uses"]),
                platforms=tuple(data["platforms"]),
            )
        )
    return found


def load_tasks(folder: Path | None = None) -> list[C5Task]:
    """One task per problem and platform: ``c5-tia-01``, ``c5-logix-01``…"""
    return [
        C5Task(
            id=problem.id.replace("c5-", f"c5-{platform}-"),
            problem=problem.id,
            platform=platform,
            level=problem.level,
            title=problem.title,
            prompt=problem.prompt,
            interface=problem.interface,
            test=problem.test,
            uses=problem.uses,
        )
        for problem in load_problems(folder)
        for platform in problem.platforms
    ]


def _solution(kind: str, problem_id: str) -> dict[str, Any]:
    return json.loads((TASKS_DIR / kind / f"{problem_id}.json").read_text(encoding="utf-8"))


def reference(problem_id: str) -> dict[str, Any]:
    """The project's own solution of a problem: it passes the test of the problem."""
    return _solution("reference", problem_id)


def wrong(problem_id: str) -> dict[str, Any]:
    """A deliberately wrong solution: valid in form, it fails the test of the problem."""
    return _solution("wrong", problem_id)


def interface_of(block: dict[str, Any]) -> dict[str, Any]:
    """Inputs and outputs of a block, as a problem declares them."""
    return {"inputs": block["interface"]["inputs"], "outputs": block["interface"]["outputs"]}


def project_request(task: C5Task) -> dict[str, Any]:
    """The request of the project that receives the block of a task."""
    return {
        "platform": task.platform,
        "project_name": PROJECT_NAME,
        "signals": dict(PROJECT_SIGNALS),
        "reserve_percent": 0,
    }


class _ProjectModel:
    """The "model" of the project stage: it already understood the request.

    The project is not what C5 measures, so the model under test is not asked for it.
    """

    def __init__(self, request: dict[str, Any]) -> None:
        self._request = request

    def interpret(self, text: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"io_request": self._request, "missing": []}

    def propose_fix(self, *_: Any) -> dict[str, Any]:
        return {"action": "give_up", "explanation": ""}

    def generate_block(self, request: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


def _detail(outcome: Outcome) -> str:
    if not outcome.errors:
        return ""
    first = outcome.errors[0].get("message", "")
    original = outcome.errors[0].get("original_message", "")
    # The manufacturer's text is what tells the author what to fix.
    return f": {first}" + (f" «{original}»" if original else "")


async def run_task(
    task: C5Task, model: Any, tools: Tools, work_dir: Path, config: RunConfig
) -> dict[str, Any]:
    """Run one task with one configuration and return its row of the result file."""
    folder = work_dir / task.id
    cost_before = float(getattr(model, "cost_usd", 0.0))
    started = time.perf_counter()
    row: dict[str, Any] = {
        "id": task.id,
        "problem": task.problem,
        "platform": task.platform,
        "level": task.level,
        "uses": list(task.uses),
        "passed": False,
        "compiled": False,
        "functional_passed": None,
        "status": "error",
        "reason": "",
        "iterations": 0,
        "proposals": 0,
        "rejections": [],
    }
    flow: C5Flow | None = None
    try:
        project = await C1Flow(
            _ProjectModel(project_request(task)),
            tools,
            AutoUi(),
            Settings(work_dir=folder, max_iterations=1, color=False),
        ).run(task.title)
        if project.status != "compiled":
            row["status"] = "project_not_created"
            row["reason"] = REASON_PROJECT.format(status=project.status, detail=_detail(project))
        else:
            flow = C5Flow(
                model,
                tools,
                AutoUi(),
                Settings(
                    work_dir=folder,
                    max_iterations=config.max_iterations,
                    color=False,
                    candidates=config.candidates,
                ),
            )
            outcome = await flow.run(
                task.prompt,
                BlockTarget.from_outcome(project),
                interface=task.interface,
                test=task.test,
            )
            row["status"] = outcome.status
            _record_progress(row, outcome)
            row["passed"] = outcome.status == "compiled" and outcome.functional_passed is True
            if row["passed"]:
                row["reason"] = REASON_OK
            elif outcome.block_compiled:
                row["reason"] = REASON_NOT_CORRECT.format(detail=_detail(outcome))
            else:
                row["reason"] = REASON_NOT_COMPILED.format(
                    status=outcome.status, detail=_detail(outcome)
                )
    except (ToolError, ModelError) as error:
        # A server of the model that never took the connection is not a result of the model.
        status = MODEL_UNREACHABLE if isinstance(error, ModelUnreachable) else "error"
        row["status"], row["reason"] = status, str(error)
        if flow is not None and flow.progress is not None:
            # The failure does not erase what the run had done before it.
            _record_progress(row, flow.progress)
    row["seconds"] = round(time.perf_counter() - started, 2)
    row["cost_usd"] = round(float(getattr(model, "cost_usd", 0.0)) - cost_before, 6)
    return row


def _record_progress(row: dict[str, Any], outcome: Outcome) -> None:
    """Copy to the row how far the loop got: iterations, stages passed and rejections."""
    row["iterations"] = outcome.iterations
    row["proposals"] = outcome.proposals
    row["compiled"] = outcome.block_compiled
    row["functional_passed"] = outcome.functional_passed
    row["rejections"] = [
        {
            "iteration": rejection["iteration"],
            "source": rejection["source"],
            "errors": len(rejection["errors"]),
        }
        for rejection in outcome.rejections
    ]


async def run_bank(
    tasks: list[C5Task],
    config: RunConfig,
    *,
    repetition: int,
    model_factory: Callable[[C5Task], Any],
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
        "capability": "c5",
        "version": __version__,
        "model": model_name,
        "date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config": config.name,
        "repetition": repetition,
        "max_iterations": config.max_iterations,
        "candidates": config.candidates,
        "cost_usd": round(sum(row["cost_usd"] for row in rows), 6),
        "summary": {
            "tasks": len(rows),
            "passed": len(solved),
            "compiled": sum(1 for row in rows if row["compiled"]),
            "functional_passed": sum(1 for row in rows if row["functional_passed"]),
            "first_attempt": sum(1 for row in solved if row["iterations"] == 1),
            "mean_iterations": (
                round(sum(row["iterations"] for row in solved) / len(solved), 2) if solved else None
            ),
            "rejections_by_source": by_source,
        },
        "tasks": rows,
    }


def write_results(results: dict[str, Any], folder: Path) -> Path:
    """Write ``c5-<date>-<config>-r<repetition>.json`` and return its path.

    A result that breaks its schema or holds a key pattern is not written, and an existing file
    is never overwritten: a second run of the same day gets a numbered name.
    """
    found = problems("c5_result", results)
    if found:
        raise ValueError(f"el resultado no cumple su esquema: {found[0]}")
    text = json.dumps(results, ensure_ascii=False, indent=2) + "\n"
    if _KEY_PATTERN.search(text):
        raise ValueError("el resultado contiene un patrón de clave; no se escribe")
    folder.mkdir(parents=True, exist_ok=True)
    day = results["date"][:10]
    tail = f"{results['config']}-r{results['repetition']}.json"
    path = folder / f"c5-{day}-{tail}"
    number = 2
    while path.exists():
        path = folder / f"c5-{day}-run{number}-{tail}"
        number += 1
    path.write_text(text, encoding="utf-8", newline="\n")
    return path
