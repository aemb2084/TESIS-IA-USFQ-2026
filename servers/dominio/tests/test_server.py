"""TESIS-TASK-C1-DOMINIO: the MCP tools of mcp-dominio, called through an in-memory client."""

import asyncio
import json

from mcp import Client

from mcp_dominio.server import server

REQUEST = {
    "platform": "logix",
    "project_name": "Prueba",
    "signals": {"DI": 15, "DO": 0, "AI": 0, "AO": 0},
    "reserve_percent": 20,
}


def call(tool: str, arguments: dict) -> dict:
    async def run() -> dict:
        async with Client(server) as client:
            result = await client.call_tool(tool, arguments)
            assert not result.is_error, result.content
            return json.loads(result.content[0].text)

    return asyncio.run(run())


def test_the_server_exposes_the_domain_tools_with_english_descriptions() -> None:
    async def run() -> dict[str, str]:
        async with Client(server) as client:
            listed = await client.list_tools()
            return {tool.name: tool.description or "" for tool in listed.tools}

    tools = asyncio.run(run())
    assert set(tools) == {
        "compute_io_requirement",
        "recommend_hardware",
        "build_project_model",
        "verify_project_model",
        "verify_ladder_block",
        "simulate_ladder_block",
        "diff_ladder_blocks",
    }
    assert all(len(description) > 20 for description in tools.values())


def test_compute_io_requirement_tool() -> None:
    assert call("compute_io_requirement", {"io_request": REQUEST})["required"]["DI"] == 18


def test_recommend_then_build_then_verify() -> None:
    recommended = call("recommend_hardware", {"io_request": REQUEST})
    assert recommended["status"] == "fits"
    built = call("build_project_model", {"io_request": REQUEST})
    assert built["status"] == "ok"
    verified = call("verify_project_model", {"project_model": built["project_model"]})
    assert verified == {"valid": True, "issues": []}


def test_an_invalid_request_comes_back_as_data_not_as_an_exception() -> None:
    bad = {**REQUEST, "platform": "codesys"}
    result = call("recommend_hardware", {"io_request": bad})
    assert result["status"] == "invalid"
    assert result["errors"][0]["path"] == "/platform"


def test_verify_reports_contract_and_assignment_problems() -> None:
    built = call("build_project_model", {"io_request": REQUEST})["project_model"]
    built["tags"][0]["channel"] = 31
    verified = call("verify_project_model", {"project_model": built})
    assert verified["valid"] is False
    assert verified["issues"][0]["code"] == "channel_out_of_range"


# TESIS-TASK-C5-VERIFICADOR: the verifier of the neutral Ladder block as an MCP tool.
def test_verify_ladder_block_tool_returns_errors_as_data() -> None:
    from pathlib import Path

    import plc_contract

    block = json.loads(
        (
            Path(plc_contract.SCHEMAS_DIR) / "fixtures" / "ladder_block" / "valid" / "contador.json"
        ).read_text(encoding="utf-8")
    )
    assert call("verify_ladder_block", {"platform": "tia", "block": block})["valid"] is True

    block["networks"][0]["conditions"][0]["operand"] = "Barrera"
    result = call("verify_ladder_block", {"platform": "tia", "block": block})
    assert result["valid"] is False
    assert result["source"] == "verifier"
    assert result["errors"][0]["location"] == {"block": "Conteo_Piezas", "network": 1}


def test_verify_ladder_block_tool_rejects_an_unknown_platform_as_data() -> None:
    result = call("verify_ladder_block", {"platform": "codesys", "block": {}})
    assert result["valid"] is False
    assert "codesys" in result["errors"][0]["message"]


# TESIS-TASK-C5-SIMULADOR: the simulator of the neutral Ladder block as an MCP tool.
def test_simulate_ladder_block_tool_runs_a_test_and_returns_the_steps() -> None:
    from pathlib import Path

    import plc_contract

    fixtures = Path(plc_contract.SCHEMAS_DIR) / "fixtures"
    block = json.loads(
        (fixtures / "ladder_block" / "valid" / "arranque_paro.json").read_text("utf-8")
    )
    test = json.loads(
        (fixtures / "ladder_test" / "valid" / "arranque_paro.json").read_text("utf-8")
    )

    result = call("simulate_ladder_block", {"block": block, "test": test})

    assert result["passed"] is True
    assert result["source"] == "simulation"
    assert len(result["steps"]) == len(test["steps"])


def test_diff_ladder_blocks_tool_compares_two_blocks_network_by_network() -> None:
    from pathlib import Path

    import plc_contract

    folder = Path(plc_contract.SCHEMAS_DIR) / "fixtures"
    before = json.loads(
        (folder / "ladder_block" / "valid" / "temporizador.json").read_text(encoding="utf-8")
    )
    after = json.loads(
        (folder / "ladder_edit" / "valid" / "cambiar_preajuste.json").read_text(encoding="utf-8")
    )["block"]

    diff = call("diff_ladder_blocks", {"before": before, "after": after})

    assert diff["changed"] == [{"index": 2, "new_index": 2}]
    assert diff["errors"] == []
