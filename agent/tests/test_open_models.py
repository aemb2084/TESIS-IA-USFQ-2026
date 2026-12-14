"""TESIS-EVAL-MODELOS-ABIERTOS: open-weight models served with an OpenAI-compatible API.

Given a model declared with ``provider = "openai_compatible"``, when the agent asks it for a block,
then the request goes to the chat-completions endpoint of its server with the same instructions
and the same output schema Claude gets, and an answer that cannot be used is an error, not a guess.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from fakes import block_fixture
from plc_agent import block_format
from plc_agent import config as agent_config
from plc_agent import model as agent_model
from plc_agent.core import ModelError
from plc_agent.model import AnthropicModel, OpenAICompatibleModel

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = {
    "id": "open-small",
    "provider": "openai_compatible",
    "base_url": "http://localhost:11434/v1",
    "input_usd_per_mtok": 0.0,
    "output_usd_per_mtok": 0.0,
}
REQUEST = {
    "platform": "tia",
    "description": "Arranque y paro de un motor",
    "interface": None,
    "previous_block": None,
    "errors": [],
}


class FakePost:
    """The transport: records every payload and answers with the scripted replies."""

    def __init__(self, replies: list[Any]) -> None:
        self._replies = replies
        self.payloads: list[dict[str, Any]] = []

    def __call__(self, payload: dict[str, Any]) -> tuple[int, Any]:
        self.payloads.append(payload)
        answer = self._replies.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def completion(
    content: str | None, finish_reason: str = "stop", tokens: tuple[int, int] = (300, 120)
) -> tuple[int, dict[str, Any]]:
    return 200, {
        "choices": [
            {"message": {"role": "assistant", "content": content}, "finish_reason": finish_reason}
        ],
        "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]},
    }


def block_answer() -> str:
    block = block_format.to_flat(block_fixture("arranque_paro"))
    return json.dumps({"possible": True, "block": block, "explanation": "Listo."})


def model_with(
    *replies: Any, settings: dict[str, Any] | None = None
) -> tuple[OpenAICompatibleModel, FakePost]:
    post = FakePost(list(replies))
    return OpenAICompatibleModel(post, settings or SETTINGS), post


# ---------------------------------------------------------------- the request


def test_generate_block_asks_the_server_with_the_instructions_and_the_schema_claude_gets() -> None:
    model, post = model_with(completion(block_answer()))

    answer = model.generate_block(REQUEST)

    assert answer["block"] == block_fixture("arranque_paro")
    payload = post.payloads[0]
    assert payload["model"] == "open-small"
    assert payload["stream"] is False
    assert [message["role"] for message in payload["messages"]] == ["system", "user"]
    assert payload["messages"][0]["content"] == agent_model.GENERATE_SYSTEM
    assert json.loads(payload["messages"][1]["content"]) == REQUEST
    response_format = payload["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    assert response_format["json_schema"]["schema"]["properties"]["block"] == (
        block_format.generation_schema()
    )


def test_it_is_a_model_of_the_core_with_the_five_operations() -> None:
    model, _ = model_with()

    assert model.model_id == "open-small"
    for operation in ("interpret", "propose_fix", "generate_block", "edit_block", "edit_network"):
        assert callable(getattr(model, operation))


def test_usage_accumulates_and_a_local_model_costs_nothing() -> None:
    model, _ = model_with(completion(block_answer()), completion(block_answer(), tokens=(500, 200)))

    model.generate_block(REQUEST)
    model.generate_block(REQUEST)

    assert model.usage == {"calls": 2, "input_tokens": 800, "output_tokens": 320}
    assert model.cost_usd == 0.0


def test_a_hosted_open_model_reports_its_cost_from_the_declared_prices() -> None:
    priced = {**SETTINGS, "input_usd_per_mtok": 1.0, "output_usd_per_mtok": 2.0}
    model, _ = model_with(completion(block_answer(), tokens=(1_000_000, 500_000)), settings=priced)

    model.generate_block(REQUEST)

    assert model.cost_usd == pytest.approx(2.0)


# ---------------------------------------------------------------- answers that cannot be used


@pytest.mark.parametrize(
    ("reply", "detail"),
    [
        (completion(block_answer()[:40], finish_reason="length"), "finish_reason length"),
        (completion("Claro, aquí está el bloque:"), "respuesta que no es JSON"),
        (completion(None), "respuesta sin contenido"),
        ((200, {"choices": []}), "respuesta sin contenido"),
    ],
)
def test_a_cut_off_or_unusable_answer_is_an_error_not_a_guess(reply: Any, detail: str) -> None:
    model, _ = model_with(reply)

    with pytest.raises(ModelError, match=detail):
        model.generate_block(REQUEST)


def test_a_cut_off_answer_still_counts_its_tokens() -> None:
    model, _ = model_with(completion("{", finish_reason="length", tokens=(300, 16000)))

    with pytest.raises(ModelError):
        model.generate_block(REQUEST)

    assert model.usage == {"calls": 1, "input_tokens": 300, "output_tokens": 16000}


def test_a_rejected_call_tells_the_cause_and_keeps_the_original_message() -> None:
    model, _ = model_with((404, {"error": {"message": "model 'open-small' not found"}}))

    with pytest.raises(ModelError) as caught:
        model.generate_block(REQUEST)

    text = str(caught.value)
    assert "el modelo configurado no existe (404)" in text
    assert "«model 'open-small' not found»" in text


def test_a_server_that_does_not_answer_is_an_error_that_names_it() -> None:
    model, _ = model_with(ConnectionRefusedError("refused"))

    with pytest.raises(ModelError, match="sin conexión con el servidor del modelo") as caught:
        model.generate_block(REQUEST)

    assert "http://localhost:11434/v1" in str(caught.value)


# ---------------------------------------------------------------- choosing the client


def test_the_provider_of_the_model_chooses_the_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x-not-a-real-one")
    monkeypatch.delenv("PLC_MODEL_BASE_URL", raising=False)
    claude = {"model": {"id": "claude-opus-5-5", "effort": "medium"}}
    local = {"model": SETTINGS}

    assert isinstance(agent_model.from_config(claude), AnthropicModel)
    chosen = agent_model.from_config(local)
    assert isinstance(chosen, OpenAICompatibleModel)
    assert chosen.model_id == "open-small"


def test_an_open_model_needs_no_key_of_claude(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)

    assert isinstance(agent_model.from_config({"model": SETTINGS}), OpenAICompatibleModel)


def test_the_address_of_the_server_can_come_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLC_MODEL_BASE_URL", "http://192.0.2.10:11434/v1/")

    model = agent_model.from_config({"model": SETTINGS})

    assert model.base_url == "http://192.0.2.10:11434/v1"


def test_an_open_model_without_an_address_is_an_error_that_says_how_to_set_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PLC_MODEL_BASE_URL", raising=False)
    settings = {key: value for key, value in SETTINGS.items() if key != "base_url"}

    with pytest.raises(ModelError, match="PLC_MODEL_BASE_URL"):
        agent_model.from_config({"model": settings})


def test_an_unknown_provider_is_an_error() -> None:
    with pytest.raises(ModelError, match="proveedor"):
        agent_model.from_config({"model": {**SETTINGS, "provider": "other"}})


# ---------------------------------------------------------------- the versioned configuration


def test_the_versioned_configuration_declares_a_small_and_a_medium_open_model() -> None:
    config = agent_config.load_config(ROOT)
    declared = {
        name: settings
        for name, settings in config["models"].items()
        if settings.get("provider") == "openai_compatible"
    }

    assert len(declared) >= 2
    for name, settings in declared.items():
        chosen = agent_config.select_model(config, name)["model"]
        assert chosen["id"] == name
        assert settings["input_usd_per_mtok"] == 0 and settings["output_usd_per_mtok"] == 0, name
        assert settings["base_url"].startswith("http://localhost"), name
    assert config["model"]["id"] == "claude-opus-5-5"
    assert config["model"].get("provider", "anthropic") == "anthropic"
