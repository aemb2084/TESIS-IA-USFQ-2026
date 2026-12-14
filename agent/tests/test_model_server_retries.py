"""TESIS-TASK-C5-CANDIDATOS: a server of the model that does not take the connection.

The bank of configuration C with ``qwen2.5-coder:32b`` lost tasks because the server of the model,
on another machine of the local network, refused connections for minutes and then answered again.
That is a failure of the infrastructure, not an answer of the model: the client waits and tries
again as many times as the model's table says, and when it gives up it raises
``ModelUnreachable`` so that the harness can tell it apart from a failure of the model. A call that
times out is not repeated: the server took it, and a runaway answer would cost the time again.
"""

import asyncio
import copy
import json
from pathlib import Path
from typing import Any

import pytest

from fakes import FakeModel, FakeTools, FakeUi, block_fixture, test_case_fixture
from plc_agent import block_format
from plc_agent import config as agent_config
from plc_agent.c5 import BlockTarget, C5Flow
from plc_agent.core import ModelError, ModelUnreachable, Settings
from plc_agent.model import OpenAICompatibleModel

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = {
    "id": "open-small",
    "provider": "openai_compatible",
    "base_url": "http://localhost:11434/v1",
    "retries": 3,
    "retry_wait_seconds": 30,
}
REQUEST = {
    "platform": "tia",
    "description": "Arranque y paro de un motor",
    "interface": None,
    "previous_block": None,
    "errors": [],
}


class FakePost:
    def __init__(self, replies: list[Any]) -> None:
        self._replies = replies
        self.payloads: list[dict[str, Any]] = []

    def __call__(self, payload: dict[str, Any]) -> tuple[int, Any]:
        self.payloads.append(payload)
        answer = self._replies.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def answer() -> tuple[int, dict[str, Any]]:
    block = block_format.to_flat(block_fixture("arranque_paro"))
    content = json.dumps({"possible": True, "block": block, "explanation": "Listo."})
    return 200, {
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 10},
    }


def model_with(
    *replies: Any, settings: dict[str, Any] | None = None
) -> tuple[OpenAICompatibleModel, FakePost, list[float]]:
    post = FakePost(list(replies))
    waits: list[float] = []
    model = OpenAICompatibleModel(post, settings or SETTINGS, wait=waits.append)
    return model, post, waits


def test_a_refused_connection_is_tried_again_after_the_declared_wait() -> None:
    model, post, waits = model_with(
        ConnectionRefusedError("refused"), ConnectionResetError("reset"), answer()
    )

    result = model.generate_block(REQUEST)

    assert result["block"] == block_fixture("arranque_paro")
    assert len(post.payloads) == 3
    assert waits == [30, 30]
    assert model.usage["calls"] == 1


def test_when_the_retries_run_out_the_server_is_unreachable_and_named() -> None:
    model, post, waits = model_with(*[ConnectionRefusedError("refused")] * 4)

    with pytest.raises(ModelUnreachable, match="sin conexión con el servidor del modelo") as caught:
        model.generate_block(REQUEST)

    assert isinstance(caught.value, ModelError)
    assert "http://localhost:11434/v1" in str(caught.value)
    assert len(post.payloads) == 4
    assert len(waits) == 3


def test_a_call_that_times_out_is_not_repeated_and_is_a_failure_of_the_model() -> None:
    model, post, waits = model_with(TimeoutError("timed out"), answer())

    with pytest.raises(ModelError) as caught:
        model.generate_block(REQUEST)

    assert not isinstance(caught.value, ModelUnreachable)
    assert "tiempo" in str(caught.value)
    assert len(post.payloads) == 1
    assert waits == []


def test_without_declared_retries_a_refused_connection_fails_at_once() -> None:
    settings = {key: value for key, value in SETTINGS.items() if not key.startswith("retr")}
    model, post, waits = model_with(ConnectionRefusedError("refused"), settings=settings)

    with pytest.raises(ModelUnreachable):
        model.generate_block(REQUEST)

    assert len(post.payloads) == 1
    assert waits == []


def test_the_versioned_open_models_declare_their_retries() -> None:
    config = agent_config.load_config(ROOT)
    for model_id in ("qwen2.5-coder:7b", "qwen2.5-coder:32b"):
        declared = config["models"][model_id]
        assert declared["retries"] >= 1
        assert declared["retry_wait_seconds"] >= 1


def test_an_unreachable_server_ends_the_run_even_with_several_candidates(tmp_path: Path) -> None:
    class Unreachable(FakeModel):
        def generate_block(self, request: dict) -> dict:
            self.block_calls.append(copy.deepcopy(request))
            raise ModelUnreachable("El modelo de lenguaje no respondió: sin conexión")

    model = Unreachable()
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False, candidates=3)
    target = BlockTarget(
        platform="tia",
        project_path="D:/trabajo/Mezcladora_01.ap20",
        input_tags=["DI_000", "DI_001"],
        output_tags=["DO_000"],
    )
    flow = C5Flow(model, FakeTools(), FakeUi(), settings)

    with pytest.raises(ModelUnreachable):
        asyncio.run(flow.run("Arranque", target, test=test_case_fixture("arranque_paro")))

    assert len(model.block_calls) == 1
