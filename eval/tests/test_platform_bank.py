"""TESIS-EVAL-C1-BANCO: the harness against the real servers and the real engineering software.

``platform``: the language model is replaced by a scripted one that already "understood" each
task, so this measures the deterministic part of the pipeline (rules, servers, compilers) and
the harness itself, not the model. Its output goes to ``eval/work`` and is NOT a result for the
paper: real results come from ``uv run plc-eval`` and live in ``eval/results``.

    dotnet build PlcMcp.slnx
    uv run pytest -m platform eval/tests/test_platform_bank.py -s
"""

import asyncio
import os
import uuid
from datetime import datetime

import pytest

from fakes import FakeModel
from plc_agent import config as agent_config
from plc_agent.tools import McpToolBox, default_servers
from plc_eval import harness
from plc_eval.bank import EVAL_DIR, Task, load_tasks

ROOT = EVAL_DIR.parent
WORK = EVAL_DIR / "work" / ("bank-platform-" + datetime.now().strftime("%Y%m%d-%H%M%S"))


def scripted(task: Task) -> FakeModel:
    request = {
        "platform": task.platform,
        "project_name": "Banco_" + task.id.replace("-", "_"),
        "signals": dict(task.required),
        "reserve_percent": 0,
    }
    return FakeModel(interpretations=[{"io_request": request, "missing": []}])


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_every_task_of_the_bank_meets_its_criteria_with_a_scripted_model(
    platform: str,
) -> None:
    if not os.environ.get("PLC_TIA_CPU_PASSWORD"):
        # A throwaway password for projects only this test uses; it is never written anywhere.
        os.environ["PLC_TIA_CPU_PASSWORD"] = "Tp." + uuid.uuid4().hex[:8] + "Zq7"
    config = agent_config.load_config(ROOT)
    tasks = [task for task in load_tasks() if task.platform == platform]

    async def go() -> dict:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            return await harness.run_bank(
                tasks,
                harness.CONFIGS["A"],
                model_factory=scripted,
                tools=tools,
                work_dir=WORK,
                model_name="scripted (no language model)",
                progress=lambda row: print(row),
            )

    results = asyncio.run(go())
    path = harness.write_results(results, WORK / "results")
    print(f"summary: {results['summary']} -> {path}")

    assert results["summary"]["tasks"] == 6
    assert [row["id"] for row in results["tasks"] if not row["passed"]] == []
    assert results["summary"]["compiled"] == 4
