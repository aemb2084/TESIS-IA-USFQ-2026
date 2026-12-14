"""TESIS-EVAL-C5-BANCO, platform: the bank of C5 against the real servers and software.

The model is replaced by one that answers with the reference solution of each problem, so this
measures the bank, the harness, the servers and the compilers, **not the model**: every reference
solution has to be imported, called, compiled and pass its test on both platforms. Its output
goes to ``eval/work`` and is not a result for the paper. Run by hand:

    dotnet build PlcMcp.slnx
    uv run pytest -m platform eval/tests/test_platform_c5_bank.py -s
"""

import asyncio
import os
import uuid
from datetime import datetime
from pathlib import Path

import pytest

from fakes import FakeModel
from plc_agent import config as agent_config
from plc_agent.tools import McpToolBox, default_servers
from plc_eval import c5, harness
from plc_eval.bank import EVAL_DIR

ROOT = Path(__file__).resolve().parents[2]
WORK = EVAL_DIR / "work" / ("c5-platform-" + datetime.now().strftime("%Y%m%d-%H%M%S"))


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_every_reference_solution_is_imported_called_compiled_and_passes_its_test(
    platform: str,
) -> None:
    if not os.environ.get("PLC_TIA_CPU_PASSWORD"):
        # A throwaway password for projects only this test uses; it is never written anywhere.
        os.environ["PLC_TIA_CPU_PASSWORD"] = "Tp." + uuid.uuid4().hex[:8] + "Zq7"
    config = agent_config.load_config(ROOT)
    tasks = [task for task in c5.load_tasks() if task.platform == platform]

    def show(row: dict) -> None:
        print(
            f"{'ok ' if row['passed'] else 'NO '} {row['id']}  {row['status']}  "
            f"iteraciones {row['iterations']}  {row['seconds']:.0f} s  {row['reason']}"
        )

    async def go() -> dict:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            return await c5.run_bank(
                tasks,
                harness.CONFIGS["A"],
                repetition=1,
                model_factory=lambda task: FakeModel(blocks=[c5.reference(task.problem)]),
                tools=tools,
                work_dir=WORK / platform,
                model_name="referencia (sin modelo)",
                progress=show,
            )

    results = asyncio.run(go())

    print(results["summary"])
    failed = [(row["id"], row["reason"]) for row in results["tasks"] if not row["passed"]]
    assert failed == []
    assert results["summary"]["first_attempt"] == len(tasks) == 10
