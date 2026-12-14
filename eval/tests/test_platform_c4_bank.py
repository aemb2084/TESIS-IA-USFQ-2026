"""TESIS-EVAL-C4-BANCO, platform: the bank of edits against the real servers and software.

The model is replaced by one that answers with the reference edit of each problem, so this
measures the bank, the harness, the servers and the compilers, **not the model**: on both
platforms every starting block has to be imported and called, and every reference edit has to
replace it, compile, pass its test, come back as proposed and keep the networks the task
requires unchanged. Its output goes to ``eval/work`` and is not a result for the paper. Run by
hand:

    dotnet build PlcMcp.slnx
    uv run pytest -m platform eval/tests/test_platform_c4_bank.py -s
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
from plc_eval import c4, harness
from plc_eval.bank import EVAL_DIR

ROOT = Path(__file__).resolve().parents[2]
WORK = EVAL_DIR / "work" / ("c4-platform-" + datetime.now().strftime("%Y%m%d-%H%M%S"))


@pytest.mark.platform
@pytest.mark.parametrize("task", c4.load_tasks(), ids=lambda task: task.id)
def test_platform_every_reference_edit_is_applied_compiles_and_passes_its_test(
    task: c4.C4Task,
) -> None:
    if not os.environ.get("PLC_TIA_CPU_PASSWORD"):
        # A throwaway password for projects only this test uses; it is never written anywhere.
        os.environ["PLC_TIA_CPU_PASSWORD"] = "Tp." + uuid.uuid4().hex[:8] + "Zq7"
    config = agent_config.load_config(ROOT)

    async def go() -> dict:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            return await c4.run_task(
                task,
                FakeModel(edits=[c4.reference(task.problem)]),
                tools,
                WORK / task.platform,
                harness.CONFIGS["A"],
            )

    row = asyncio.run(go())

    print(
        f"{'ok ' if row['passed'] else 'NO '} {row['id']}  {row['kind']}  {row['status']}  "
        f"iteraciones {row['iterations']}  edición {row['edit']}  {row['seconds']:.0f} s  "
        f"{row['reason']}"
    )
    assert row["passed"] is True, row["reason"]
    assert (row["compiled"], row["functional_passed"], row["collateral_free"]) == (True, True, True)
    assert row["iterations"] == 1 and row["rejections"] == []
    assert row["restored"] is False
