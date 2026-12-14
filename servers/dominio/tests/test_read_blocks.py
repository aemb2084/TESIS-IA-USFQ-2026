"""TESIS-TASK-C2-LECTORES, scenario 2: what the readers of SimaticML and L5X declare converted
passes the verifier.

The readers are C#. Their tests compare what they read from the exports kept in ``Feasibility/``
with the ``*.ladder.json`` files next to them; here the same files go through the contract and
through ``verify_ladder_block``. A block the reader converts and the verifier rejects is a
defect of the reader.
"""

import json
from pathlib import Path

import pytest

import plc_contract
from mcp_dominio.ladder_verifier import verify_ladder_block

SERVERS = Path(__file__).resolve().parents[2]
READ_BLOCKS = sorted(
    (platform, path)
    for platform, project in (("tia", "PlcMcp.Tia.Tests"), ("logix", "PlcMcp.Logix.Tests"))
    for path in (SERVERS / platform / project / "Feasibility").rglob("*.ladder.json")
)


def test_there_is_a_read_block_per_platform() -> None:
    assert {platform for platform, _ in READ_BLOCKS} == {"tia", "logix"}


@pytest.mark.parametrize("case", READ_BLOCKS, ids=lambda case: f"{case[0]}/{case[1].name}")
def test_scenario2_a_block_the_reader_converted_passes_the_contract_and_the_verifier(
    case: tuple[str, Path],
) -> None:
    platform, path = case
    block = json.loads(path.read_text(encoding="utf-8"))

    assert plc_contract.validate("ladder_block", block) == []
    assert verify_ladder_block(platform, block)["errors"] == []
