"""TESIS-TASK-CONSOLA-CONVERSACION: the model says what a request asks for; code acts on it.

The console no longer guesses from the first word of the sentence. The model classifies every
request (new project, new block, read, edit or conversation) and writes the answer of a
conversation; code validates the classification, finds the project and still decides everything
the engineer reads about a project.

Scenarios:

1. Given a general question, when the model routes it as conversation, then its answer is
   printed and no tool and no flow runs.
2. Given a read or an edit written in any form, when the model routes it, then the flow of that
   capability runs: it is never taken for a new project.
3. Given a session without a project, when the request needs one, then the last project of the
   work folder is offered and nothing is opened before the engineer accepts.
4. Given a classification outside the list, then it is an error and the console keeps running.

``e2e`` (by hand, with the key of the model): the real model classifies the sentences.

    uv run pytest -m e2e agent/tests/test_router.py -s
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from fakes import FakeModel, FakeTools, block_fixture
from plc_agent import config as agent_config
from plc_agent import messages, router
from plc_agent.console import app
from plc_agent.core import Settings
from plc_agent.model import ROUTE_SYSTEM, AnthropicModel

ROOT = Path(__file__).resolve().parents[2]
QUESTION = "¿Qué diferencia hay entre un FB y un FC?"
ANSWER = "Un FB guarda sus datos en un DB de instancia; un FC no conserva datos entre llamadas."
PROJECT = "Rockwell, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva"


def chat(answer: str = ANSWER) -> dict[str, Any]:
    return {"intent": "chat", "answer": answer}


def to(intent: str) -> dict[str, Any]:
    return {"intent": intent, "answer": ""}


def console(
    tmp_path: Path, lines: list[str], model: FakeModel, tools: FakeTools | None = None
) -> tuple[str, FakeTools]:
    """Run the console over the typed lines; the output holds the prompts and what was said."""
    tools = tools or FakeTools()
    pending = [*lines, "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        printed.append(prompt)
        return pending.pop(0)

    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    asyncio.run(app.run_console(model, tools, settings, read=read, write=printed.append))
    return "\n".join(printed), tools


def project_file(work: Path, request: str, name: str, seconds: int) -> Path:
    """A project a past session left in the work folder, last written at ``seconds``."""
    path = work / request / "iter-1" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    os.utime(path, (seconds, seconds))
    return path


# ---------------------------------------------------------------- scenario 1: conversation


def test_scenario1_a_general_question_is_answered_and_nothing_else_runs(tmp_path: Path) -> None:
    model = FakeModel(routes=[chat()])

    output, tools = console(tmp_path, [QUESTION], model)

    assert ANSWER in output
    assert tools.calls == []
    assert model.interpret_calls == []
    assert "Falta un dato" not in output
    assert output.rstrip().endswith("Sesión terminada.")


def test_scenario1_the_model_gets_the_message_the_project_and_the_conversation(
    tmp_path: Path,
) -> None:
    model = FakeModel(routes=[chat(), to("create_project"), chat("Es un ControlLogix.")])

    console(tmp_path, [QUESTION, PROJECT, "s", "s", "¿y qué controlador quedó?"], model)

    first, second, third = model.route_calls
    assert first == {"message": QUESTION, "project": None, "history": []}
    assert second["history"] == [{"engineer": QUESTION, "agent": ANSWER}]
    assert second["project"] is None
    # After the project compiled, the model knows there is one and where it is.
    assert third["project"]["platform"] == "logix"
    assert third["project"]["path"].endswith("Mezcladora_01.ACD")
    assert third["history"][0] == {"engineer": QUESTION, "agent": ANSWER}
    assert third["history"][1] == {
        "engineer": PROJECT,
        "agent": messages.HISTORY_FLOWS["create_project"],
    }


def test_scenario1_only_the_last_exchanges_are_sent_to_the_model(tmp_path: Path) -> None:
    count = router.HISTORY_LIMIT + 3
    model = FakeModel(routes=[chat(f"Respuesta {number}.") for number in range(count)])

    console(tmp_path, [f"Pregunta {number}" for number in range(count)], model)

    history = model.route_calls[-1]["history"]
    assert len(history) == router.HISTORY_LIMIT
    assert history[-1] == {
        "engineer": f"Pregunta {count - 2}",
        "agent": f"Respuesta {count - 2}.",
    }


def test_scenario1_a_conversation_without_an_answer_asks_to_say_it_again(tmp_path: Path) -> None:
    model = FakeModel(routes=[chat("   ")])

    output, tools = console(tmp_path, ["mmm"], model)

    assert messages.CHAT_EMPTY in output
    assert tools.calls == []


def test_scenario1_the_welcome_invites_questions(tmp_path: Path) -> None:
    output, _ = console(tmp_path, [], FakeModel())

    assert "pregunta" in output.splitlines()[0].lower()


# ---------------------------------------------------------------- scenario 2: read and edit


@pytest.mark.parametrize(
    "text",
    ["puedes leer el último proyecto que ejecutamos?", "lectura", "lectura siemens"],
)
def test_scenario2_a_read_in_any_form_is_never_taken_for_a_new_project(
    tmp_path: Path, text: str
) -> None:
    """The three sentences of the session of 2026-11-26 that ended asking for signals."""
    model = FakeModel(routes=[to("read")])

    # TESIS-TASK-MEMORIA-PROYECTO: the agent asks where the project is; nothing to offer.
    output, tools = console(tmp_path, [text, ""], model)

    assert "Indique la carpeta del proyecto o la ruta de su archivo" in output
    assert "No hay ningún proyecto en la carpeta de trabajo" in output
    assert "Falta un dato" not in output
    assert model.interpret_calls == []
    assert tools.calls == []


def test_scenario2_an_edit_in_any_form_runs_the_edit_flow(tmp_path: Path) -> None:
    model = FakeModel(routes=[to("create_project"), to("edit")])
    tools = FakeTools(project_blocks=[block_fixture("temporizador")])

    output, tools = console(
        tmp_path,
        [PROJECT, "s", "s", "¿puedes dejar el retardo de Motor_Retardo en 8 segundos?", "s"],
        model,
        tools,
    )

    assert "Edición aplicada en 1 iteración" in output
    assert len(model.interpret_calls) == 1  # only the new project


def test_scenario2_after_a_copy_was_read_a_block_goes_into_that_copy(tmp_path: Path) -> None:
    model = FakeModel()

    output, tools = console(
        tmp_path,
        [
            r"¿Qué tiene el proyecto D:\Planta\Linea_3.ap20?",
            "Crea un bloque de arranque y paro de un motor con retardo de 5 s",
            "s",
        ],
        model,
    )

    assert "Primero cree el proyecto" not in output
    assert tools.names("tia").count("open_project_copy") == 1
    sent = next(arguments for _, tool, arguments in tools.calls if tool == "import_block")
    assert sent["project_path"].endswith("Linea_3-copia.ap20")


# ---------------------------------------------------------------- scenario 3: the last project


def test_scenario3_the_last_project_of_the_work_folder_is_offered_and_read(tmp_path: Path) -> None:
    project_file(tmp_path, "20261126-181654-01", "Vieja.ap20", 1_000)
    newest = project_file(tmp_path, "20261126-193930-01", "Linea_3.ap20", 2_000)
    model = FakeModel(routes=[to("read")])

    output, tools = console(
        tmp_path, ["puedes leer el último proyecto que ejecutamos?", "", "s"], model
    )

    assert str(newest) in output
    assert "¿Lo uso?" in output
    # A project of TIA Portal that this session did not compile is compiled before it is read.
    assert tools.flow_names("tia") == ["compile_project", "read_project"]
    read = next(arguments for _, tool, arguments in tools.calls if tool == "read_project")
    assert read["project_path"] == str(newest)
    assert "Controlador" in output


def test_scenario3_nothing_is_opened_when_the_engineer_declines(tmp_path: Path) -> None:
    project_file(tmp_path, "20261126-193930-01", "Linea_3.ap20", 2_000)
    model = FakeModel(routes=[to("read")])

    output, tools = console(tmp_path, ["lectura", "", "n"], model)

    assert tools.calls == []
    assert "no se indicó un proyecto" in output


def test_scenario3_the_accepted_project_stays_for_the_next_requests(tmp_path: Path) -> None:
    newest = project_file(tmp_path, "20261126-193930-01", "Linea_3.ACD", 2_000)
    model = FakeModel(routes=[to("read"), to("edit")])
    tools = FakeTools(project_blocks=[block_fixture("temporizador")])

    output, tools = console(
        tmp_path,
        ["lectura", "", "s", "Cambia el retardo de Motor_Retardo a 8 segundos", "s"],
        model,
        tools,
    )

    assert output.count("¿Lo uso?") == 1
    assert "Edición aplicada" in output
    sent = next(arguments for _, tool, arguments in tools.calls if tool == "import_block")
    assert sent["project_path"] == str(newest)


def test_scenario3_a_block_request_also_gets_the_last_project(tmp_path: Path) -> None:
    newest = project_file(tmp_path, "20261126-193930-01", "Linea_3.ap20", 2_000)
    model = FakeModel(routes=[to("create_block")])

    output, tools = console(
        tmp_path, ["necesito un arranque y paro con retardo", "", "s", "s"], model
    )

    assert "¿Lo uso?" in output
    sent = next(arguments for _, tool, arguments in tools.calls if tool == "import_block")
    assert sent["project_path"] == str(newest)


def test_scenario3_the_newest_project_wins_and_its_extension_tells_the_platform(
    tmp_path: Path,
) -> None:
    assert router.latest_project(tmp_path) is None
    assert router.latest_project(tmp_path / "no-existe") is None

    project_file(tmp_path, "20261126-181654-01", "Vieja.ap20", 1_000)
    newest = project_file(tmp_path, "20261126-193930-01", "Linea_3.ACD", 3_000)
    # The backup Studio 5000 leaves beside the project is not a project.
    project_file(tmp_path, "20261126-193930-01", "Linea_3.ACD.BAK", 4_000)

    assert router.latest_project(tmp_path) == ("logix", str(newest))

    later = project_file(tmp_path, "20261126-200000-02", "Otra.ap20", 5_000)
    assert router.latest_project(tmp_path) == ("tia", str(later))


# ---------------------------------------------------------------- scenario 4: validation


def test_scenario4_an_intent_outside_the_list_is_an_error_and_the_console_goes_on(
    tmp_path: Path,
) -> None:
    model = FakeModel(routes=[to("download_to_plc"), chat()])

    output, tools = console(tmp_path, ["descarga al PLC", QUESTION], model)

    assert "[error]" in output
    assert "download_to_plc" in output
    assert ANSWER in output
    assert tools.calls == []


def test_scenario4_route_request_returns_only_what_code_checked() -> None:
    model = FakeModel(routes=[{"intent": "read", "answer": "El proyecto tiene 3 bloques."}])

    route = router.route_request(model, "lectura", None, [])

    # Whatever the model wrote about a project is dropped: only a conversation has an answer.
    assert route == router.Route(intent="read", answer="")


# ---------------------------------------------------------------- the client of the model


def test_route_asks_the_model_for_one_of_the_five_intents_and_the_answer() -> None:
    answer = {"intent": "chat", "answer": "Hola."}
    requests: list[dict[str, Any]] = []

    def create(**request: Any) -> Any:
        requests.append(request)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=json.dumps(answer))],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        )

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    model = AnthropicModel(client, {"id": "claude-opus-5-5", "effort": "medium"})
    request = {"message": "hola", "project": None, "history": []}

    assert model.route(request) == answer

    sent = requests[0]
    assert sent["system"] == ROUTE_SYSTEM
    assert json.loads(sent["messages"][0]["content"]) == request
    schema = sent["output_config"]["format"]["schema"]
    assert schema["properties"]["intent"] == {"enum": list(router.INTENTS)}
    assert schema["required"] == ["intent", "answer", "block", "equipment"]


def test_the_instructions_name_every_intent_and_keep_the_model_away_from_project_contents() -> None:
    for intent in router.INTENTS:
        assert f'"{intent}"' in ROUTE_SYSTEM
    assert "Spanish" in ROUTE_SYSTEM
    assert "never state what a project contains" in ROUTE_SYSTEM


# ---------------------------------------------------------------- e2e: the real model

E2E_SENTENCES = [
    # The session of 2026-11-26.
    ("puedes leer el último proyecto que ejecutamos?", "read"),
    ("lectura", "read"),
    ("lectura siemens", "read"),
    # The sentences the rules of the console recognised until 0.27.0.
    ("¿Qué tiene el proyecto?", "read"),
    ("Muéstrame la lógica de Motor_FB", "read"),
    ("Lee el proyecto D:\\Planta\\Linea_3.ap20", "read"),
    ("Lista los tags", "read"),
    ("En Motor_Retardo, el retardo debe ser de 8 segundos", "edit"),
    ("Cambia el retardo de Motor_Retardo a 8 s", "edit"),
    ("Agrega un paro de emergencia a Motor_Arranque_Paro", "edit"),
    ("Quita la tercera red de Motor_Retardo", "edit"),
    ("Crea un bloque de arranque y paro de un motor", "create_block"),
    ("Necesito un FB de bombeo alternado", "create_block"),
    ("Quiero un AOI con la lógica de un temporizador", "create_block"),
    ("Agrega un bloque nuevo que cuente piezas", "create_block"),
    (PROJECT, "create_project"),
    ("Necesito un proyecto en TIA Portal con 4 DI y 2 DO", "create_project"),
    ("Siemens S7-1200, 16 DI y 8 DO", "create_project"),
    # Conversation.
    (QUESTION, "chat"),
    ("hola, ¿qué puedes hacer?", "chat"),
    ("¿Para qué sirve un temporizador TON?", "chat"),
]


@pytest.mark.e2e
@pytest.mark.parametrize(("text", "intent"), E2E_SENTENCES)
def test_e2e_the_real_model_routes_the_sentences_of_the_engineer(text: str, intent: str) -> None:
    from plc_agent import model as model_module

    model = model_module.from_config(agent_config.load_config(ROOT))

    route = router.route_request(model, text, None, [])
    print(f"{text!r} -> {route.intent}: {route.answer}")

    assert route.intent == intent
    assert bool(route.answer) is (intent == "chat")


# The session of 2026-11-27 (TESIS-TASK-C5-LLAMAR-EXISTENTE): both sentences ask for a block
# that already exists to be used in the main block for two pieces of equipment.
CALL_SENTENCES = [
    "ahora integra el arranque estrella triángulo de dos motores, "
    "uno de soda caustica y otro de ácido",
    "no deseo editar el bloque deseo que lo coloques en el bloque principal "
    "para arrancar dos bombas",
]
CALL_MEMORY = {
    "description": "siemens, s7-1500, 10DI 10DO 1AI 1AO, 20%",
    "blocks": [
        {
            "name": "Arranque_Estrella_Triangulo",
            "description": "Arranque de motor estrella-triángulo con marcha, paro, emergencia, "
            "térmico y rearme",
        }
    ],
    "pending": [],
}


@pytest.mark.e2e
@pytest.mark.parametrize("text", CALL_SENTENCES)
def test_e2e_the_real_model_routes_the_sentences_of_the_log_as_a_call(text: str) -> None:
    from plc_agent import model as model_module

    model = model_module.from_config(agent_config.load_config(ROOT))
    project = {"platform": "tia", "path": r"D:\PLC-Agent\ProyectoTest_1\ProyectoTest_1.ap20"}

    route = router.route_request(model, text, project, [], CALL_MEMORY)
    print(f"{text!r} -> {route.intent}: block {route.block!r}, equipment {route.equipment}")

    assert route.intent == "call_block"
    assert route.block == "Arranque_Estrella_Triangulo"
    assert len(route.equipment) == 2


# The session of 2026-11-27 (TESIS-TASK-C5-DOCUMENTAR-TAGS): the engineer asks for the comments
# of the tags wired to the block; in both platforms it is a request to agree them.
@pytest.mark.e2e
@pytest.mark.parametrize(
    "project",
    [
        {"platform": "tia", "path": r"D:\PLC-Agent\ProyectoTest_1\ProyectoTest_1.ap20"},
        {"platform": "logix", "path": r"D:\PLC-Agent\ProyectoTest_1\ProyectoTest_1.ACD"},
    ],
)
def test_e2e_the_real_model_routes_the_sentence_of_the_log_as_tag_notes(
    project: dict[str, str],
) -> None:
    from plc_agent import model as model_module

    model = model_module.from_config(agent_config.load_config(ROOT))
    text = "crea los comentarios de cada tag asignado al bloque"

    route = router.route_request(model, text, project, [], CALL_MEMORY)
    print(f"{project['platform']}: {text!r} -> {route.intent}: block {route.block!r}")

    assert route.intent == "label_tags"
    assert route.block in ("", "Arranque_Estrella_Triangulo")
