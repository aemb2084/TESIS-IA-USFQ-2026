"""TESIS-TASK-MEMORIA-PROYECTO: what the model is asked with and without the memory.

Story 3, scenario 4: a flow of the core that runs without memory, as in the evaluation harness,
sends the model the instructions and the request of version 0.28.0. The digests below are those
of the instructions of that version (computed on ``develop`` before this task).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest
from test_model_and_tools import model_with, reply

from fakes import REQUEST, FakeModel, FakeTools, FakeUi, block_fixture
from plc_agent import model as agent_model
from plc_agent.c5 import BlockTarget, C5Flow
from plc_agent.core import Settings

V0_28_0 = {
    "INTERPRET_SYSTEM": "36fab1d5f8e92ac349766c604931d05b110d2e05ea7a35fac25fb9873436a6dd",
    "FIX_SYSTEM": "b2df887f200e0a04ef95aac18ab47733bda7902cddc6c3e039d89e7b5d76051c",
    "GENERATE_SYSTEM": "b63a11d1b5135e70f62bea5d1b7c089321e52becccc2045be76d45ee1785e7cd",
    "EDIT_SYSTEM": "5cca51f3c4277e77ac9aeeac83417f07afb4e882b388bc56b965022ebeb484d3",
    "EDIT_NETWORK_SYSTEM": "3fafe709b9f3fbd859175baf04cf509f03374a7deef9b614312643643a1fe49c",
}
CONTEXT = {
    "project_description": "Rockwell, 24 DI y un arranque estrella-triángulo",
    "tags": {"inputs": ["DI_000"], "outputs": ["DO_000"]},
    "blocks": [],
    "pending": ["Arranque estrella-triángulo"],
    "requested": "",
}
BLOCK_ANSWER = {"possible": False, "block": None, "explanation": "No."}


@pytest.mark.parametrize("name", sorted(V0_28_0))
def test_story3_scenario4_the_instructions_of_the_core_are_those_of_version_0_28_0(
    name: str,
) -> None:
    text = getattr(agent_model, name)

    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == V0_28_0[name]


def test_story3_scenario4_interpret_sends_the_text_alone_with_the_same_instructions() -> None:
    model, sent = model_with(reply({"io_request": REQUEST, "missing": []}))

    model.interpret("Rockwell, 24 DI")

    request = sent.requests[0]
    assert request["system"] == agent_model.INTERPRET_SYSTEM
    assert request["messages"] == [{"role": "user", "content": "Rockwell, 24 DI"}]
    assert set(request["output_config"]["format"]["schema"]["properties"]) == {
        "io_request",
        "missing",
    }


def test_story3_scenario4_a_block_without_context_is_asked_for_as_before(tmp_path: Path) -> None:
    fake = FakeModel()
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    target = BlockTarget(platform="tia", project_path=str(tmp_path / "P.ap20"))

    asyncio.run(C5Flow(fake, FakeTools(), FakeUi(), settings).run("Crea un bloque", target))

    assert fake.block_calls[0] == {
        "platform": "tia",
        "description": "Crea un bloque",
        "interface": None,
        "previous_block": None,
        "errors": [],
    }

    model, sent = model_with(reply(BLOCK_ANSWER))
    model.generate_block(fake.block_calls[0])
    assert sent.requests[0]["system"] == agent_model.GENERATE_SYSTEM


def test_story3_scenario1_with_context_the_request_carries_it_and_the_model_is_told(
    tmp_path: Path,
) -> None:
    fake = FakeModel(blocks=[block_fixture("temporizador")])
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    target = BlockTarget(platform="tia", project_path=str(tmp_path / "P.ap20"))

    asyncio.run(
        C5Flow(fake, FakeTools(), FakeUi(), settings).run(
            "crea el bloque del arranque", target, context=CONTEXT
        )
    )

    assert fake.block_calls[0]["project_context"] == CONTEXT
    assert fake.block_calls[0]["description"] == "crea el bloque del arranque"

    model, sent = model_with(reply(BLOCK_ANSWER))
    model.generate_block(fake.block_calls[0])
    system = sent.requests[0]["system"]
    assert system.startswith(agent_model.GENERATE_SYSTEM)
    assert "project_context" in system[len(agent_model.GENERATE_SYSTEM) :]
    assert json.loads(sent.requests[0]["messages"][0]["content"])["project_context"] == CONTEXT


def test_story4_the_detailed_interpretation_adds_its_fields_to_the_same_instructions() -> None:
    answer = {
        "io_request": REQUEST,
        "missing": [],
        "signal_list": [{"kind": "DI", "name": "marcha"}],
        "blocks": ["Arranque"],
        "confirm": [],
    }
    model, sent = model_with(reply(answer), reply(answer))

    assert model.interpret_detailed("Rockwell, marcha y un arranque") == answer
    model.interpret_detailed("son 30 DI", previous=REQUEST)

    first, second = sent.requests
    assert first["system"].startswith(agent_model.INTERPRET_SYSTEM)
    extra = first["system"][len(agent_model.INTERPRET_SYSTEM) :]
    for field in ("signal_list", "blocks", "confirm"):
        assert field in extra
    schema = first["output_config"]["format"]["schema"]
    assert set(schema["required"]) == {"io_request", "missing", "signal_list", "blocks", "confirm"}
    assert schema["properties"]["signal_list"]["items"]["properties"]["kind"] == {
        "enum": ["DI", "DO", "AI", "AO"]
    }
    assert '"Mezcladora_01"' in second["messages"][-1]["content"]


def test_story3_the_classifier_is_told_about_the_memory_and_the_pending_blocks() -> None:
    model, sent = model_with(
        reply({"intent": "create_block", "answer": "", "block": "unspecified"})
    )
    request = {
        "message": "crea los bloques que faltan",
        "project": None,
        "history": [],
        "memory": {"description": "x", "blocks": [], "pending": ["A", "B"]},
    }

    assert model.route(request)["block"] == "unspecified"

    system = sent.requests[0]["system"]
    assert '"memory"' in system and "pending" in system and '"unspecified"' in system
    schema = sent.requests[0]["output_config"]["format"]["schema"]
    assert set(schema["required"]) == {"intent", "answer", "block", "equipment"}
