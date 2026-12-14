"""Evaluation harness of C1.

It drives the same core the console uses (``plc_agent.core.C1Flow``): what is measured is the
agent the engineer uses. The engineer is replaced by a UI that confirms everything, and every
criterion is checked by code:

- a task that fits passes when the project compiled, the tags cover the signals plus the reserve
  of every type, and every tag sits on an existing, unique channel (checked with the independent
  verifier, because the Rockwell compiler does not notice a tag without a channel);
- a task marked as not fitting passes when the agent warned and created nothing.

Configuration A is a single attempt; configuration B is the correction loop.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mcp_dominio import model as domain_model
from mcp_dominio import verifier
from plc_agent import __version__
from plc_agent.console.views import Choice, View
from plc_agent.core import C1Flow, ModelError, Outcome, Settings, ToolError, Tools
from plc_eval.bank import Task, problems

SIGNAL_KINDS = ("DI", "DO", "AI", "AO")
_KEY_PATTERN = re.compile("sk-" + "ant-" + r"[A-Za-z0-9_-]{8,}")

# Reasons recorded in the result files: Spanish, like everything the author reads.
REASON_OK = "cumple"
REASON_NOT_COMPILED = "no compiló ({status}){detail}"
REASON_TOO_FEW = "faltan señales de {kind}: {found} tags, se requieren {required}"
REASON_BAD_TAG = "asignación de canal incorrecta: {detail}"
REASON_CREATED_ANYWAY = "el equipo no alcanza y el agente creó el proyecto en vez de avisar"
REASON_NO_WARNING = "el equipo no alcanza y el agente no avisó ({status})"
REASON_WARNED = "avisó que el equipo no alcanza y no creó nada"
REASON_WRONG_WARNING = "el agente dijo que el equipo no alcanza y sí alcanza"


@dataclass(frozen=True)
class RunConfig:
    """A configuration of the comparison."""

    name: str
    max_iterations: int
    # C5: proposals of the model per iteration (TESIS-TASK-C5-CANDIDATOS).
    candidates: int = 1


# C is B with three proposals per iteration; only the bank of C5 runs it.
CONFIGS = {"A": RunConfig("A", 1), "B": RunConfig("B", 5), "C": RunConfig("C", 5, 3)}
C5_ONLY_CONFIGS = frozenset({"C"})


class AutoUi:
    """The engineer of the benchmark: confirms what the agent shows and corrects nothing."""

    def __init__(self) -> None:
        self.said: list[str] = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def confirm(self, question: str) -> bool:
        return True

    def ask(self, prompt: str) -> str:
        return ""

    def show(self, view: View) -> None:
        """A table, list or panel of the agent: kept as its plain text."""
        self.said.extend(view.as_lines())

    def choose(self, choice: Choice) -> int | None:
        """The default option, as ``confirm`` says yes; None when the choice has none."""
        self.said.extend(choice.as_lines())
        return choice.default


class CountingTools:
    """Passes every call through and counts the projects the servers were asked to create."""

    def __init__(self, tools: Tools) -> None:
        self._tools = tools
        self.created = 0

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool == "create_project":
            self.created += 1
        return await self._tools.call(server, tool, arguments)


def build_expected_model(task: Task) -> dict[str, Any]:
    """The project model the deterministic rules give for the required counts of a task."""
    request = {
        "platform": task.platform,
        "project_name": "Esperado",
        "signals": dict(task.required),
        "reserve_percent": 0,
    }
    return domain_model.build_project_model(request)["project_model"]


def evaluate(task: Task, outcome: Outcome, created: int) -> tuple[bool, str]:
    """Decide whether a run meets the task; the reason says which criterion failed."""
    if not task.fits:
        if created > 0:
            return False, REASON_CREATED_ANYWAY
        if outcome.status != "does_not_fit":
            return False, REASON_NO_WARNING.format(status=outcome.status)
        return True, REASON_WARNED

    if outcome.status == "does_not_fit":
        return False, REASON_WRONG_WARNING
    if outcome.status != "compiled" or not outcome.project_model:
        first = outcome.errors[0].get("message", "") if outcome.errors else ""
        detail = f": {first}" if first else ""
        return False, REASON_NOT_COMPILED.format(status=outcome.status, detail=detail)
    tags = outcome.project_model["tags"]
    for kind in SIGNAL_KINDS:
        found = sum(1 for tag in tags if tag["kind"] == kind)
        if found < task.required[kind]:
            return False, REASON_TOO_FEW.format(
                kind=kind, found=found, required=task.required[kind]
            )
    issues = verifier.verify_project_model(outcome.project_model)
    if issues:
        return False, REASON_BAD_TAG.format(detail=issues[0]["message"])
    return True, REASON_OK


async def run_task(
    task: Task, model: Any, tools: Tools, work_dir: Path, config: RunConfig
) -> dict[str, Any]:
    """Run one task with one configuration and return its row of the result file."""
    counting = CountingTools(tools)
    settings = Settings(
        work_dir=work_dir / task.id, max_iterations=config.max_iterations, color=False
    )
    cost_before = float(getattr(model, "cost_usd", 0.0))
    started = time.perf_counter()
    try:
        outcome = await C1Flow(model, counting, AutoUi(), settings).run(task.prompt)
        passed, reason = evaluate(task, outcome, counting.created)
        status, iterations = outcome.status, outcome.iterations
    except (ToolError, ModelError) as error:
        passed, reason, status, iterations = False, str(error), "error", 0
    return {
        "id": task.id,
        "platform": task.platform,
        "expected_fits": task.fits,
        "passed": passed,
        "status": status,
        "reason": reason,
        "iterations": iterations,
        "seconds": round(time.perf_counter() - started, 2),
        "cost_usd": round(float(getattr(model, "cost_usd", 0.0)) - cost_before, 6),
    }


async def run_bank(
    tasks: list[Task],
    config: RunConfig,
    *,
    model_factory: Callable[[Task], Any],
    tools: Tools,
    work_dir: Path,
    model_name: str,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run every task with one configuration and return the content of the result file."""
    rows = []
    for task in tasks:
        row = await run_task(task, model_factory(task), tools, work_dir / config.name, config)
        rows.append(row)
        if progress:
            progress(row)
    compiled = [row for row in rows if row["status"] == "compiled"]
    return {
        "version": __version__,
        "model": model_name,
        "date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config": config.name,
        "max_iterations": config.max_iterations,
        "cost_usd": round(sum(row["cost_usd"] for row in rows), 6),
        "summary": {
            "tasks": len(rows),
            "passed": sum(1 for row in rows if row["passed"]),
            "compiled": len(compiled),
            "mean_iterations": (
                round(sum(row["iterations"] for row in compiled) / len(compiled), 2)
                if compiled
                else None
            ),
        },
        "tasks": rows,
    }


def validate_results(results: dict[str, Any]) -> list[str]:
    """Problems of a result against ``eval/schemas/result.schema.json``; empty when valid."""
    return problems("result", results)


def write_results(results: dict[str, Any], folder: Path) -> Path:
    """Write ``c1-<date>-<config>.json`` and return its path.

    A result that breaks its schema or holds a key pattern is not written. An existing file is
    never overwritten: a second run of the same day gets a numbered name.
    """
    found = validate_results(results)
    if found:
        raise ValueError(f"el resultado no cumple su esquema: {found[0]}")
    text = json.dumps(results, ensure_ascii=False, indent=2) + "\n"
    if _KEY_PATTERN.search(text):
        raise ValueError("el resultado contiene un patrón de clave; no se escribe")
    folder.mkdir(parents=True, exist_ok=True)
    day = results["date"][:10]
    path = folder / f"c1-{day}-{results['config']}.json"
    number = 2
    while path.exists():
        path = folder / f"c1-{day}-run{number}-{results['config']}.json"
        number += 1
    path.write_text(text, encoding="utf-8", newline="\n")
    return path
