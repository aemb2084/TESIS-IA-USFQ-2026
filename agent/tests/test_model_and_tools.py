"""TESIS-TASK-C1-AGENTE: the Claude client and the MCP tool box, without network or platform."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import pytest

import plc_contract
from fakes import REQUEST
from mcp_dominio.server import server as domain_server
from plc_agent import config as agent_config
from plc_agent.core import ModelError, ToolError
from plc_agent.model import AnthropicModel, model_schema
from plc_agent.tools import McpToolBox, default_servers

ROOT = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------- Claude client


class FakeMessages:
    def __init__(self, replies: list[Any]) -> None:
        self._replies = replies
        self.requests: list[dict[str, Any]] = []

    def create(self, **request: Any) -> Any:
        self.requests.append(request)
        return self._replies.pop(0)


def reply(
    payload: dict | None, stop_reason: str = "end_turn", tokens: tuple[int, int] = (100, 50)
) -> Any:
    content = [SimpleNamespace(type="thinking", thinking="")]
    if payload is not None:
        content.append(SimpleNamespace(type="text", text=json.dumps(payload)))
    return SimpleNamespace(
        content=content,
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=tokens[0], output_tokens=tokens[1]),
    )


def model_with(*replies: Any) -> tuple[AnthropicModel, FakeMessages]:
    messages = FakeMessages(list(replies))
    settings = {
        "id": "claude-opus-5-5",
        "effort": "medium",
        "input_usd_per_mtok": 4.0,
        "output_usd_per_mtok": 20.0,
    }
    return AnthropicModel(SimpleNamespace(messages=messages), settings), messages


def test_interpret_returns_the_request_the_model_wrote() -> None:
    model, messages = model_with(reply({"io_request": REQUEST, "missing": []}))

    answer = model.interpret("Rockwell, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva")

    assert answer == {"io_request": REQUEST, "missing": []}
    request = messages.requests[0]
    assert request["model"] == "claude-opus-5-5"
    assert request["output_config"]["effort"] == "medium"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert "Rockwell, 24 DI" in request["messages"][-1]["content"]
    assert "tool_choice" not in request  # forced tool use is rejected by this model


def test_a_correction_of_the_engineer_carries_the_previous_request() -> None:
    model, messages = model_with(reply({"io_request": REQUEST, "missing": []}))

    model.interpret("son 30 DI", previous=REQUEST)

    assert '"Mezcladora_01"' in messages.requests[0]["messages"][-1]["content"]


def test_propose_fix_sends_the_structured_errors_and_returns_the_proposal() -> None:
    proposal = {"action": "give_up", "explanation": "x", "io_request": None, "project_model": None}
    model, messages = model_with(reply(proposal))
    errors = [
        {
            "platform": "logix",
            "location": {},
            "kind": "hardware",
            "message": "m",
            "original_message": "RxX",
        }
    ]

    assert model.propose_fix(REQUEST, {"platform": "logix"}, errors) == proposal
    assert "RxX" in messages.requests[0]["messages"][-1]["content"]


def test_usage_and_cost_accumulate_over_the_calls() -> None:
    model, _ = model_with(
        reply({"io_request": REQUEST, "missing": []}, tokens=(1000, 500)),
        reply({"io_request": REQUEST, "missing": []}, tokens=(2000, 1500)),
    )
    model.interpret("a")
    model.interpret("b")

    assert model.usage == {"calls": 2, "input_tokens": 3000, "output_tokens": 2000}
    assert model.cost_usd == pytest.approx(3000 * 4.0 / 1e6 + 2000 * 20.0 / 1e6)


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_a_refusal_or_a_cut_off_answer_is_an_error_not_a_guess(stop_reason: str) -> None:
    model, _ = model_with(reply({"io_request": REQUEST, "missing": []}, stop_reason=stop_reason))
    with pytest.raises(ModelError):
        model.interpret("a")


def test_an_answer_without_json_is_an_error() -> None:
    model, _ = model_with(reply(None))
    with pytest.raises(ModelError):
        model.interpret("a")


class FailingMessages:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def create(self, **request: Any) -> Any:
        raise self._error


def api_error(status: int, body: Any) -> anthropic.APIStatusError:
    response: Any = SimpleNamespace(request=None, status_code=status, headers={})
    return anthropic.APIStatusError(f"Error code: {status} - {body}", response=response, body=body)


def failing_model(error: Exception) -> AnthropicModel:
    return AnthropicModel(SimpleNamespace(messages=FailingMessages(error)), {"id": "m"})


# TESIS-BUGFIX-MODELO-CAUSA
# Given the API rejects the call, when the agent reports it, then the engineer reads the cause in
# Spanish, the status code and the original message of the API in quotes.
def test_a_rejected_call_tells_the_cause_and_keeps_the_original_message() -> None:
    original = "Your credit balance is too low to access the Anthropic API."
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": original}}
    model = failing_model(api_error(400, body))

    with pytest.raises(ModelError) as raised:
        model.interpret("Siemens, 24 DI")

    text = str(raised.value)
    assert "la API rechazó la solicitud (400)" in text
    assert f"«{original}»" in text
    assert "BadRequestError" not in text
    assert "{" not in text


@pytest.mark.parametrize(
    ("status", "cause"),
    [
        (401, "la clave del modelo no es válida"),
        (403, "la clave no tiene permiso para usar el modelo"),
        (404, "el modelo configurado no existe"),
        (429, "se alcanzó el límite de uso de la API"),
        (500, "la API no está disponible"),
        (529, "la API no está disponible"),
        (418, "la API rechazó la solicitud"),
    ],
)
def test_each_status_of_the_api_has_its_cause_in_spanish(status: int, cause: str) -> None:
    body = {"type": "error", "error": {"type": "x", "message": "original text"}}
    model = failing_model(api_error(status, body))

    with pytest.raises(ModelError, match=rf"{cause} \({status}\): «original text»"):
        model.interpret("Siemens, 24 DI")


@pytest.mark.parametrize("body", [None, "plain text", {"error": "not an object"}])
def test_a_rejection_without_a_message_still_tells_the_cause(body: Any) -> None:
    model = failing_model(api_error(401, body))

    with pytest.raises(ModelError) as raised:
        model.interpret("Siemens, 24 DI")

    assert str(raised.value).endswith("la clave del modelo no es válida (401)")


def test_the_schemas_given_to_the_model_come_from_the_contract_without_unsupported_keywords() -> (
    None
):
    schema = model_schema("project_model")
    text = json.dumps(schema)
    for keyword in ('"pattern"', '"minimum"', '"maximum"', '"minLength"', '"$id"', '"$schema"'):
        assert keyword not in text
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(plc_contract.load_schema("project_model")["required"])


def test_c5_scenario3_ladder_block_given_to_the_model_has_no_unsupported_keywords() -> None:
    schema = model_schema("ladder_block")
    text = json.dumps(schema)
    for keyword in (
        '"pattern"',
        '"minimum"',
        '"maximum"',
        '"minLength"',
        '"minItems"',
        '"maxItems"',
        '"$id"',
        '"$schema"',
        '"$ref"',
    ):
        assert keyword not in text
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"name", "description", "interface", "networks"}


def test_without_a_key_the_client_is_not_created_and_the_message_names_the_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    with pytest.raises(ModelError, match="ANTHROPIC_API_KEY"):
        AnthropicModel.from_config({"model": {"id": "claude-opus-5-5"}})


# ---------------------------------------------------------------- secrets


def test_a_secret_comes_from_the_environment_first_and_then_from_the_local_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = {"secrets": {"plc_tia_cpu_password": "from-file"}}
    monkeypatch.delenv("PLC_TIA_CPU_PASSWORD", raising=False)
    assert agent_config.secret(config, "PLC_TIA_CPU_PASSWORD") == "from-file"
    monkeypatch.setenv("PLC_TIA_CPU_PASSWORD", "from-env")
    assert agent_config.secret(config, "PLC_TIA_CPU_PASSWORD") == "from-env"
    assert agent_config.secret({}, "ANTHROPIC_NOT_SET_ANYWHERE") is None


# ---------------------------------------------------------------- MCP tool box


def test_the_tool_box_calls_a_tool_of_a_server_and_returns_its_json() -> None:
    async def run() -> dict:
        async with McpToolBox({"dominio": domain_server}) as tools:
            return await tools.call("dominio", "compute_io_requirement", {"io_request": REQUEST})

    assert asyncio.run(run())["required"]["DI"] == 29


def test_an_unknown_server_or_a_failing_tool_is_a_tool_error() -> None:
    async def run(server: str, tool: str) -> None:
        async with McpToolBox({"dominio": domain_server}) as tools:
            await tools.call(server, tool, {})

    with pytest.raises(ToolError, match="codesys"):
        asyncio.run(run("codesys", "create_project"))
    with pytest.raises(ToolError, match="no_such_tool"):
        asyncio.run(run("dominio", "no_such_tool"))


def test_the_default_servers_are_the_three_processes_with_the_session_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLC_TIA_CPU_PASSWORD", "x-not-a-real-one")
    config = {"session": {"timeout_seconds": 90, "retries": 1}, "servers": {"build": "Debug"}}

    servers = default_servers(config, ROOT)

    assert set(servers) == {"dominio", "tia", "logix"}
    assert servers["dominio"].command == sys.executable
    assert servers["dominio"].args == ["-m", "mcp_dominio"]
    assert (
        Path(servers["tia"].command)
        == ROOT / "servers/tia/PlcMcp.Tia/bin/Debug/net48/PlcMcp.Tia.exe"
    )
    assert (
        Path(servers["logix"].command)
        == ROOT / "servers/logix/PlcMcp.Logix/bin/Debug/net8.0/PlcMcp.Logix.exe"
    )
    for name in ("tia", "logix"):
        assert servers[name].env["PLC_SESSION_TIMEOUT_S"] == "90"
        assert servers[name].env["PLC_SESSION_RETRIES"] == "1"
    assert servers["tia"].env["PLC_TIA_CPU_PASSWORD"] == "x-not-a-real-one"
    assert "PLC_TIA_CPU_PASSWORD" not in servers["logix"].env
    assert "PLC_TIA_CPU_PASSWORD" not in servers["dominio"].env


def test_c5_a_field_named_like_a_keyword_survives_the_reduction() -> None:
    network = model_schema("ladder_block")["properties"]["networks"]["items"]
    assert "title" in network["properties"]
    assert set(network["required"]) == set(network["properties"])


# ---------------------------------------------------------------- TESIS-TASK-C5-AGENTE


def test_c5_generate_block_asks_for_a_ladder_block_and_returns_what_the_model_wrote() -> None:
    from fakes import COMPILER_ERROR, block_fixture

    block = block_fixture("temporizador")
    from plc_agent.block_format import to_flat

    model, messages = model_with(
        reply({"possible": True, "block": to_flat(block), "explanation": "Bloque propuesto."})
    )

    answer = model.generate_block(
        {
            "platform": "tia",
            "description": "Arranque y paro de un motor con retardo de 5 s",
            "interface": None,
            "previous_block": block,
            "errors": [{**COMPILER_ERROR, "source": "compiler"}],
        }
    )

    assert answer["block"] == block
    request = messages.requests[0]
    assert request["model"] == "claude-opus-5-5"
    schema = request["output_config"]["format"]["schema"]
    assert set(schema["required"]) == {"possible", "block", "explanation"}
    # Measured: the contract schema is too large for the API; the model gets the flat one.
    assert "anyOf" not in json.dumps(schema)
    sent = json.loads(request["messages"][0]["content"])
    # The model gets the structured errors and its previous block, never XML.
    assert sent["errors"][0]["source"] == "compiler"
    assert sent["previous_block"]["name"] == "Motor_Retardo"
    assert sent["platform"] == "tia"
    assert "SimaticML" not in request["messages"][0]["content"]
    assert "ladder_block" in request["system"] or "Ladder" in request["system"]


def test_c5_the_cost_accumulates_over_the_proposals_of_one_task() -> None:
    from fakes import block_fixture
    from plc_agent.block_format import to_flat

    answer = {"possible": True, "block": to_flat(block_fixture("arranque_paro")), "explanation": ""}
    model, _ = model_with(reply(answer, tokens=(1000, 2000)), reply(answer, tokens=(3000, 1000)))
    request = {"platform": "logix", "description": "x", "interface": None, "previous_block": None}

    model.generate_block({**request, "errors": []})
    model.generate_block({**request, "errors": []})

    assert model.usage == {"calls": 2, "input_tokens": 4000, "output_tokens": 3000}
    assert model.cost_usd == pytest.approx((4000 * 4.0 + 3000 * 20.0) / 1_000_000)


def test_c5_when_the_model_says_it_is_not_possible_there_is_no_block() -> None:
    from fakes import block_fixture
    from plc_agent.block_format import to_flat

    empty = to_flat(block_fixture("arranque_paro"))
    model, _ = model_with(reply({"possible": False, "block": empty, "explanation": "No se puede."}))

    answer = model.generate_block(
        {
            "platform": "tia",
            "description": "x",
            "interface": None,
            "previous_block": None,
            "errors": [],
        }
    )

    assert answer == {"block": None, "explanation": "No se puede."}


# ---------------------------------------------------------------- TESIS-TASK-C4-EDITAR-BLOQUE


def test_c4_edit_block_sends_the_block_that_was_read_and_returns_the_edit_of_the_contract() -> None:
    from fakes import block_fixture, edit_fixture
    from plc_agent.block_format import edit_schema, to_flat_edit

    edit = edit_fixture("cambiar_preajuste")
    model, messages = model_with(reply(to_flat_edit(edit)))

    answer = model.edit_block(
        {
            "platform": "logix",
            "request": "El retardo debe ser de 8 segundos",
            "block": block_fixture("temporizador"),
            "first_network_number": 0,
            "previous_edit": None,
            "errors": [],
        }
    )

    assert answer == edit
    assert plc_contract.validate("ladder_edit", answer) == []
    request = messages.requests[0]
    assert request["output_config"]["format"]["schema"] == edit_schema()
    sent = json.loads(request["messages"][0]["content"])
    assert sent["block"]["name"] == "Motor_Retardo"
    assert sent["request"] == "El retardo debe ser de 8 segundos"
    # The prompt says what a collateral change is and that the lists start at 1.
    assert "collateral" in request["system"]
    assert "changed_networks" in request["system"]
    assert "L5X" not in request["messages"][0]["content"]


def test_c4_when_the_model_says_the_edit_is_not_possible_the_block_is_null() -> None:
    from fakes import edit_fixture
    from plc_agent.block_format import to_flat_edit

    flat = to_flat_edit(edit_fixture("cambiar_preajuste"))
    flat.update(possible=False, explanation="No se puede.")
    model, _ = model_with(reply(flat))

    answer = model.edit_block({"platform": "tia", "request": "x", "block": {}, "errors": []})

    assert answer["possible"] is False and answer["block"] is None
    assert answer["explanation"] == "No se puede."


def test_c4_the_rules_of_the_block_are_the_same_for_writing_and_for_editing() -> None:
    from plc_agent import model as model_module

    # One text for the Ladder rules: an edit must not follow other rules than a new block.
    assert model_module.BLOCK_RULES in model_module.GENERATE_SYSTEM
    assert model_module.BLOCK_RULES in model_module.EDIT_SYSTEM
    assert "- conditions: NO and NC contacts on a BOOL" in model_module.BLOCK_RULES


# ---------------------------------------------------------------- TESIS-TASK-C4-EDITAR-RED


def test_c4_edit_network_sends_one_network_and_the_operands_and_returns_one_network() -> None:
    from fakes import block_fixture
    from plc_agent.block_format import network_schema, to_flat

    block = block_fixture("arranque_paro")
    flat = to_flat(block)["networks"][0]
    model, messages = model_with(
        reply({"possible": True, "explanation": "Cambio.", "network": flat})
    )

    answer = model.edit_network(
        {
            "platform": "tia",
            "request": "El paro debe ser DI_001",
            "block_name": "Main",
            "network": block["networks"][0],
            "network_number": 1,
            "operands": ["DI_000", "DI_001", "DO_000"],
            "previous_network": None,
            "errors": [],
        }
    )

    assert answer == {"possible": True, "explanation": "Cambio.", "network": block["networks"][0]}
    request = messages.requests[0]
    schema = request["output_config"]["format"]["schema"]
    assert schema["properties"]["network"] == network_schema()
    assert set(schema["required"]) == {"possible", "explanation", "network"}
    sent = json.loads(request["messages"][0]["content"])
    assert sent["operands"] == ["DI_000", "DI_001", "DO_000"]
    assert "operands" in request["system"]


def test_c4_edit_network_that_is_not_possible_has_no_network() -> None:
    from fakes import block_fixture
    from plc_agent.block_format import to_flat

    flat = to_flat(block_fixture("arranque_paro"))["networks"][0]
    model, _ = model_with(reply({"possible": False, "explanation": "No.", "network": flat}))

    answer = model.edit_network({"platform": "tia", "request": "x", "errors": []})

    assert answer == {"possible": False, "explanation": "No.", "network": None}
