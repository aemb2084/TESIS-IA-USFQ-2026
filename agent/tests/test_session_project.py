"""TESIS-TASK-MEMORIA-PROYECTO: the console keeps the memory of the project and works on one.

Story 1 (memory, in the console):
  1. the memory is created with the project; 2. it is updated with every request; 3. a damaged
  file is said, kept and replaced; 4. no secrets; 5. a failed write is an error, not the end.
Story 2 (one session, one project):
  1. a read that names a path binds the session; 2. the agent asks for the location; 3. a project
  of the agent with memory is opened in place; 4. a second project is refused; 5. a path that
  cannot be used is asked again; 6. a cancelled creation leaves the session free.
Story 3 (the memory is used):
  1. a short request for a block carries the description and the tags; 2. several pending blocks
  are listed and one is asked for; 3. a correction after cancelling starts from what was understood.
Story 4 (corrections of the console):
  1. the logic that was described and not created is said and kept as pending; 2. nothing is said
  when no logic was described; 4. the signals that were understood are named before confirming.
"""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from typing import Any

import pytest

from fakes import REQUEST, FakeModel, FakeTools
from plc_agent import memory
from plc_agent.console import app
from plc_agent.core import Settings

PROJECT = "Rockwell, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva"
WITH_LOGIC = PROJECT + ", con un arranque estrella-triángulo y el escalado del nivel"
BLOCK = "Crea un bloque de arranque y paro de un motor con retardo de 5 s"
READ = "¿Qué tiene el proyecto?"
STAR_DELTA = "Arranque estrella-triángulo"
SCALING = "Escalado del nivel"


def interpretation(**extra: Any) -> dict[str, Any]:
    return {"io_request": copy.deepcopy(REQUEST), "missing": [], **extra}


def to(intent: str, block: str = "") -> dict[str, Any]:
    return {"intent": intent, "answer": "", "block": block}


def console(
    work: Path,
    lines: list[str],
    model: FakeModel | None = None,
    tools: FakeTools | None = None,
    **options: Any,
) -> tuple[str, FakeTools, FakeModel]:
    """Run the console over the typed lines; the output holds the prompts and what was said."""
    model = model or FakeModel()
    tools = tools or FakeTools()
    pending = [*lines, "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        printed.append(prompt)
        return pending.pop(0)

    settings = Settings(work_dir=work, max_iterations=5, color=False)
    asyncio.run(app.run_console(model, tools, settings, read=read, write=printed.append, **options))
    return "\n".join(printed), tools, model


def created_path(tools: FakeTools) -> Path:
    return Path(
        next(arguments for _, tool, arguments in tools.calls if tool == "compile_project")[
            "project_path"
        ]
    )


def saved(path: Path) -> dict[str, Any]:
    return json.loads(memory.memory_file(path).read_text(encoding="utf-8"))


def own_project(work: Path, name: str = "Linea_3.ACD", **content: Any) -> Path:
    """A project a past session of the agent left in the work folder, with its memory."""
    path = work / "20261126-101500-01" / "iter-1" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    kept = memory.ProjectMemory()
    for field, value in content.items():
        setattr(kept, field, value)
    kept.bind("logix" if name.lower().endswith(".acd") else "tia", str(path))
    kept.save()
    return path


# ================================================================ story 1


def test_story1_scenario1_the_memory_is_created_with_the_project(tmp_path: Path) -> None:
    output, tools, _ = console(tmp_path, [PROJECT, "s", "s"])

    path = created_path(tools)
    kept = saved(path)
    assert kept["description"] == PROJECT
    assert kept["io_request"] == REQUEST
    assert kept["project"]["platform"] == "logix"
    assert kept["project"]["path"] == str(path)
    assert kept["project"]["origin_path"] is None
    assert "DI_000" in kept["tags"]["inputs"]
    assert "Memoria del proyecto creada" in output
    assert str(memory.memory_file(path)) in output


def test_story1_scenario1_nothing_is_written_while_there_is_no_project(tmp_path: Path) -> None:
    console(tmp_path, [PROJECT, "n", ""])

    assert list(tmp_path.rglob("*.plc-agent.json")) == []


def test_story1_scenario2_every_request_is_recorded_with_its_real_result(tmp_path: Path) -> None:
    _, tools, _ = console(tmp_path, [PROJECT, "s", "s", READ, BLOCK, "s", BLOCK, "n"])

    kept = saved(created_path(tools))
    assert [(item["engineer"], item["intent"], item["result"]) for item in kept["exchanges"]] == [
        (PROJECT, "create_project", "compiled"),
        (READ, "read", "shown"),
        (BLOCK, "create_block", "compiled"),
        (BLOCK, "create_block", "cancelled"),
    ]
    (block,) = kept["blocks"]
    assert block["name"] == "Motor_Retardo"
    assert block["action"] == "created"
    assert block["description"]


def test_story1_scenario2_an_edited_block_is_in_the_list_of_blocks(tmp_path: Path) -> None:
    from fakes import block_fixture

    tools = FakeTools(project_blocks=[block_fixture("temporizador")])

    console(
        tmp_path,
        [PROJECT, "s", "s", "Cambia el retardo de Motor_Retardo a 8 segundos", "s"],
        tools=tools,
    )

    kept = saved(created_path(tools))
    assert kept["exchanges"][-1]["intent"] == "edit"
    assert kept["exchanges"][-1]["result"] == "compiled"
    assert [(block["name"], block["action"]) for block in kept["blocks"]] == [
        ("Motor_Retardo", "edited")
    ]


def test_story1_scenario2_only_the_configured_number_of_exchanges_is_kept(tmp_path: Path) -> None:
    _, tools, _ = console(tmp_path, [PROJECT, "s", "s", READ, READ, READ], memory_exchanges=2)

    assert len(saved(created_path(tools))["exchanges"]) == 2


def test_story1_scenario3_a_damaged_memory_is_said_kept_and_replaced(tmp_path: Path) -> None:
    path = own_project(tmp_path)
    memory.memory_file(path).write_text("{ dañado", encoding="utf-8")

    output, tools, _ = console(tmp_path, [f"Lee el proyecto {path}", READ])

    assert "La memoria del proyecto no se pudo leer" in output
    kept_aside = [
        item
        for item in path.parent.iterdir()
        if item.name.startswith("Linea_3.plc-agent") and item != memory.memory_file(path)
    ]
    assert len(kept_aside) == 1
    assert kept_aside[0].read_text(encoding="utf-8") == "{ dañado"
    assert kept_aside[0].name in output
    # The session goes on with an empty memory that is written again.
    assert tools.flow_names("logix").count("read_project") == 2
    assert [item["intent"] for item in saved(path)["exchanges"]] == ["read", "read"]


def test_story1_scenario4_the_memory_has_no_secret(tmp_path: Path) -> None:
    secret = "Planta#2026"

    _, tools, _ = console(
        tmp_path,
        [PROJECT + f", la contraseña de la CPU es {secret}", "s", "s"],
        secrets=[secret],
    )

    text = memory.memory_file(created_path(tools)).read_text(encoding="utf-8")
    assert secret not in text
    assert "24 DI" in text


def test_story1_scenario5_a_memory_that_cannot_be_written_does_not_end_the_session(
    tmp_path: Path,
) -> None:
    # The scripted server leaves no file: the folder of the project does not exist.
    tools = FakeTools(write_files=False)

    output, tools, _ = console(tmp_path, [PROJECT, "s", "s", READ], tools=tools)

    assert "[error] No se pudo guardar la memoria del proyecto" in output
    assert "Compiló en 1 iteración" in output
    # The request was not lost and the next one works on the project.
    assert "Controlador" in output
    assert output.rstrip().endswith("Sesión terminada.")


# ================================================================ story 2


def test_story2_the_welcome_says_a_session_works_on_one_project(tmp_path: Path) -> None:
    output, _, _ = console(tmp_path, [])

    assert "un solo proyecto" in output.splitlines()[0]


def test_story2_scenario1_reading_a_project_by_its_path_binds_the_session(tmp_path: Path) -> None:
    work = tmp_path / "work"
    origin = tmp_path / "planta" / "Linea_3.ACD"
    origin.parent.mkdir()
    origin.touch()
    past = memory.ProjectMemory()
    past.description = "Línea 3 con dos bombas"
    past.bind("logix", str(origin))
    past.save()

    output, tools, model = console(
        work, [f"Lee el proyecto {origin}", "muéstrame la lógica de MainRoutine"]
    )

    # One copy, and the second request works on it without asking again.
    assert tools.flow_names("logix") == [
        "open_project_copy",
        "read_project",
        "read_project",
        "export_block",
    ]
    assert "Indique la carpeta del proyecto" not in output
    opened = next(arguments for _, tool, arguments in tools.calls if tool == "read_project")
    copied = Path(opened["project_path"])
    # The memory of the origin came with the copy and keeps being written there.
    assert "Memoria del proyecto cargada" in output
    kept = saved(copied)
    assert kept["description"] == "Línea 3 con dos bombas"
    assert kept["project"]["path"] == str(copied)
    assert kept["project"]["origin_path"] == str(origin)
    assert len(kept["exchanges"]) == 2
    # The original keeps its own file untouched.
    assert saved(origin)["exchanges"] == []
    # The model is told what the project is about from the second request on.
    assert model.route_calls[1]["memory"]["description"] == "Línea 3 con dos bombas"


def test_story2_scenario2_without_a_project_the_agent_asks_for_its_path(tmp_path: Path) -> None:
    work = tmp_path / "work"
    origin = tmp_path / "planta" / "Linea_3.ACD"
    origin.parent.mkdir()
    origin.touch()

    output, tools, _ = console(work, [READ, f'"{origin}"', READ])

    assert "Indique la carpeta del proyecto o la ruta de su archivo" in output
    assert output.count("Indique la carpeta del proyecto") == 1
    assert tools.flow_names("logix") == ["open_project_copy", "read_project", "read_project"]
    assert tools.calls[0][2]["source_path"] == str(origin)


def test_story2_scenario2_an_empty_answer_offers_the_last_project_of_the_work_folder(
    tmp_path: Path,
) -> None:
    path = own_project(tmp_path, description="Línea 3")

    output, tools, _ = console(tmp_path, [READ, "", "s"])

    assert "El último de la carpeta de trabajo es" in output
    assert tools.flow_names("logix") == ["read_project"]
    assert tools.calls[0][2]["project_path"] == str(path)


def test_story2_scenario2_an_empty_answer_without_any_project_cancels(tmp_path: Path) -> None:
    for request in (READ, BLOCK, "Cambia el retardo de Motor_Retardo a 8 segundos"):
        output, tools, _ = console(tmp_path, [request, ""])

        assert "No hay ningún proyecto en la carpeta de trabajo" in output
        assert tools.calls == []


def test_story2_scenario3_a_project_of_the_agent_with_memory_is_opened_in_place(
    tmp_path: Path,
) -> None:
    path = own_project(
        tmp_path, description="Línea 3", tags={"inputs": ["DI_000"], "outputs": ["DO_000"]}
    )

    output, tools, _ = console(tmp_path, [f"Lee el proyecto {path}"])

    assert "open_project_copy" not in tools.names()
    assert tools.calls[0][:2] == ("logix", "read_project")
    assert tools.calls[0][2]["project_path"] == str(path)
    assert "sin copia" in output
    assert "Memoria del proyecto cargada" in output
    kept = saved(path)
    assert kept["description"] == "Línea 3"
    assert [item["intent"] for item in kept["exchanges"]] == ["read"]
    assert list(tmp_path.rglob("*.plc-agent.json")) == [memory.memory_file(path)]


def test_story2_scenario3_a_project_of_the_work_folder_without_memory_is_still_copied(
    tmp_path: Path,
) -> None:
    path = tmp_path / "20261126-101500-01" / "iter-1" / "Linea_3.ACD"
    path.parent.mkdir(parents=True)
    path.touch()

    _, tools, _ = console(tmp_path, [f"Lee el proyecto {path}"])

    assert tools.flow_names("logix") == ["open_project_copy", "read_project"]


def test_story2_scenario4_a_second_new_project_is_refused(tmp_path: Path) -> None:
    output, tools, model = console(tmp_path, [PROJECT, "s", "s", "Siemens, 8 DI y 4 DO"])

    assert tools.names().count("create_project") == 1
    assert len(model.interpret_calls) == 1
    assert "Esta sesión trabaja sobre el proyecto Mezcladora_01" in output
    assert str(created_path(tools)) in output
    assert "escriba «salir» y ejecute el agente de nuevo" in output
    assert saved(created_path(tools))["exchanges"][-1]["result"] == "rejected"


def test_story2_scenario4_the_path_of_another_project_is_refused(tmp_path: Path) -> None:
    output, tools, _ = console(
        tmp_path, [PROJECT, "s", "s", r"Lee el proyecto D:\Planta\Linea_3.ap20"]
    )

    assert "open_project_copy" not in tools.names()
    assert "read_project" not in tools.names()
    assert "Esta sesión trabaja sobre el proyecto Mezcladora_01" in output


def test_story2_scenario4_naming_the_project_of_the_session_again_is_not_a_second_project(
    tmp_path: Path,
) -> None:
    source = r"D:\Planta\Linea_3.ACD"

    output, tools, _ = console(
        tmp_path, [f"Lee el proyecto {source}", f"muéstrame otra vez el proyecto {source}"]
    )

    assert tools.flow_names("logix") == ["open_project_copy", "read_project", "read_project"]
    assert "Esta sesión trabaja sobre" not in output


def test_story2_scenario5_a_path_that_cannot_be_used_is_asked_again(tmp_path: Path) -> None:
    work = tmp_path / "work"
    notes = tmp_path / "notas.txt"
    notes.touch()
    missing = tmp_path / "planta" / "No_Existe.ap20"

    output, tools, _ = console(work, [READ, str(missing), str(notes), ""])

    assert f"No existe la carpeta ni el archivo {missing}." in output
    assert "no es un proyecto" in output and ".ap20" in output and ".ACD" in output
    assert output.count("Indique la carpeta del proyecto o la ruta de su archivo") == 3
    assert "vacío para cancelar" in output
    assert "Solicitud cancelada" in output
    assert tools.calls == []


def test_story2_scenario6_a_cancelled_creation_leaves_the_session_without_a_project(
    tmp_path: Path,
) -> None:
    output, tools, _ = console(tmp_path, [PROJECT, "n", "", PROJECT, "s", "s"])

    assert "No se creó nada" in output
    assert "Esta sesión trabaja sobre" not in output
    assert tools.names().count("create_project") == 1
    assert "Compiló en 1 iteración" in output


# ================================================================ story 3


def test_story3_scenario1_a_short_request_for_a_block_carries_the_description_and_the_tags(
    tmp_path: Path,
) -> None:
    model = FakeModel(interpretations=[interpretation(blocks=[STAR_DELTA])])

    _, _, model = console(
        tmp_path, [WITH_LOGIC, "s", "s", "crea el bloque del arranque", "s"], model
    )

    request = model.block_calls[0]
    assert request["description"] == "crea el bloque del arranque"
    context = request["project_context"]
    assert context["project_description"] == WITH_LOGIC
    assert "DI_000" in context["tags"]["inputs"]
    assert "DO_000" in context["tags"]["outputs"]
    assert context["pending"] == [STAR_DELTA]
    assert context["blocks"] == []


def test_story3_scenario1_the_classifier_gets_the_summary_of_the_memory(tmp_path: Path) -> None:
    model = FakeModel(interpretations=[interpretation(blocks=[STAR_DELTA])])

    _, _, model = console(tmp_path, [WITH_LOGIC, "s", "s", BLOCK, "s", READ], model)

    first, second, third = model.route_calls
    assert "memory" not in first
    assert second["memory"] == {"description": WITH_LOGIC, "blocks": [], "pending": [STAR_DELTA]}
    assert [block["name"] for block in third["memory"]["blocks"]] == ["Motor_Retardo"]


def test_story3_scenario1_the_next_block_knows_the_blocks_already_created(tmp_path: Path) -> None:
    _, _, model = console(tmp_path, [PROJECT, "s", "s", BLOCK, "s", BLOCK, "n"])

    first, second = model.block_calls[0], model.block_calls[-1]
    assert first["project_context"]["blocks"] == []
    assert [block["name"] for block in second["project_context"]["blocks"]] == ["Motor_Retardo"]


def _two_pending() -> FakeModel:
    return FakeModel(
        interpretations=[interpretation(blocks=[STAR_DELTA, SCALING])],
        routes=[to("create_project"), to("create_block", "unspecified")],
    )


def test_story3_scenario2_several_pending_blocks_are_listed_and_none_is_guessed(
    tmp_path: Path,
) -> None:
    output, tools, model = console(
        tmp_path, [WITH_LOGIC, "s", "s", "crea los bloques que faltan", ""], _two_pending()
    )

    assert f"1. {STAR_DELTA}" in output
    assert f"2. {SCALING}" in output
    assert "¿Cuál creo?" in output
    assert model.block_calls == []
    assert "import_block" not in tools.names()
    assert saved(created_path(tools))["exchanges"][-1]["result"] == "cancelled"


def test_story3_scenario2_the_pending_block_the_engineer_chooses_is_the_one_asked_for(
    tmp_path: Path,
) -> None:
    _, tools, model = console(
        tmp_path, [WITH_LOGIC, "s", "s", "crea los bloques que faltan", "2", "s"], _two_pending()
    )

    assert model.block_calls[0]["project_context"]["requested"] == SCALING
    # Once it compiled it is no longer pending.
    assert saved(created_path(tools))["pending"] == [STAR_DELTA]


def test_story3_scenario2_a_pending_block_the_message_names_is_not_asked_about(
    tmp_path: Path,
) -> None:
    model = FakeModel(
        interpretations=[interpretation(blocks=[STAR_DELTA, SCALING])],
        routes=[to("create_project"), to("create_block", STAR_DELTA)],
    )

    output, tools, model = console(
        tmp_path, [WITH_LOGIC, "s", "s", "crea el bloque del arranque", "s"], model
    )

    assert "¿Cuál creo?" not in output
    assert model.block_calls[0]["project_context"]["requested"] == STAR_DELTA
    assert saved(created_path(tools))["pending"] == [SCALING]


def test_story3_scenario2_a_name_that_is_not_pending_is_not_taken_from_the_model(
    tmp_path: Path,
) -> None:
    model = FakeModel(
        interpretations=[interpretation(blocks=[STAR_DELTA, SCALING])],
        routes=[to("create_project"), to("create_block", "Bloque inventado")],
    )

    _, _, model = console(tmp_path, [WITH_LOGIC, "s", "s", BLOCK, "s"], model)

    assert model.block_calls[0]["project_context"]["requested"] == ""


def test_story3_scenario3_a_correction_after_rejecting_the_hardware_keeps_what_was_understood(
    tmp_path: Path,
) -> None:
    tia = {
        **copy.deepcopy(REQUEST),
        "platform": "tia",
        "controller_family": "s7-1500",
        "signals": {"DI": 8, "DO": 4, "AI": 0, "AO": 0},
    }
    changed = {**tia, "controller_family": "s7-1200"}
    model = FakeModel(
        interpretations=[
            {"io_request": tia, "missing": []},
            {"io_request": changed, "missing": []},
        ]
    )

    output, tools, model = console(
        tmp_path,
        ["Siemens, 24 DI, 10 DO", "s", "n", "debes utilizar una arquitectura S7-1200", "s", "n"],
        model,
    )

    first, second = model.interpret_calls
    assert first == ("Siemens, 24 DI, 10 DO", None)
    assert second == ("debes utilizar una arquitectura S7-1200", tia)
    assert "S7-1200" in output
    assert output.count("¿Es correcto?") == 2
    assert "create_project" not in tools.names()
    # The model knows there is a draft when it classifies the short message.
    assert model.route_calls[1]["memory"]["draft"] == tia


# ================================================================ story 4


def test_story4_scenario1_the_logic_that_was_described_and_not_created_is_said(
    tmp_path: Path,
) -> None:
    model = FakeModel(interpretations=[interpretation(blocks=[STAR_DELTA, SCALING])])

    output, tools, _ = console(tmp_path, [WITH_LOGIC, "s", "s"], model)

    assert "no se crearon" in output
    assert f"  - {STAR_DELTA}" in output
    assert f"  - {SCALING}" in output
    assert "«crea el bloque " in output
    assert output.index("Compiló en 1 iteración") < output.index("no se crearon")
    assert saved(created_path(tools))["pending"] == [STAR_DELTA, SCALING]


def test_story4_scenario2_a_project_without_described_logic_says_nothing_about_it(
    tmp_path: Path,
) -> None:
    output, tools, _ = console(tmp_path, [PROJECT, "s", "s"])

    assert "no se crearon" not in output
    assert saved(created_path(tools))["pending"] == []


def test_story4_scenario4_the_console_asks_for_the_interpretation_with_its_detail(
    tmp_path: Path,
) -> None:
    signals = [
        {"kind": "DI", "name": "marcha"},
        {"kind": "DI", "name": "paro"},
        {"kind": "DI", "name": "térmico"},
        {"kind": "AI", "name": "nivel bajo"},
        {"kind": "AI", "name": "nivel alto"},
    ]
    request = {**copy.deepcopy(REQUEST), "signals": {"DI": 3, "DO": 0, "AI": 2, "AO": 0}}
    model = FakeModel(
        interpretations=[
            {
                "io_request": request,
                "missing": [],
                "signal_list": signals,
                "confirm": ["se asumió reserva de 20 %"],
            }
        ]
    )

    output, _, model = console(tmp_path, ["marcha, paro, térmico y dos niveles", "n", ""], model)

    assert len(model.detailed_calls) == 1
    # One line per signal (TESIS-TASK-CONSOLA-INTERACTIVA).
    for line in ("  DI 1: marcha", "  DI 2: paro", "  DI 3: térmico", "  AI 2: nivel alto"):
        assert line in output
    assert "Por confirmar:\n  1. se asumió reserva de 20 %" in output
    assert "Falta un dato" not in output
    # The detail comes before the question, so that the engineer can correct a signal.
    assert output.index("DI 3: térmico") < output.index("¿Es correcto?")


# ================================================================ e2e: the real model

E2E_PROJECT = (
    "Siemens, proyecto Bomba_01, sin reserva. Entradas digitales: pulsador de marcha, pulsador de "
    "paro, térmico del motor, nivel bajo y nivel alto. Salidas digitales: contactor de línea, "
    "contactor estrella y contactor triángulo. La lógica es un arranque estrella-triángulo del "
    "motor con 6 s en estrella."
)


@pytest.mark.e2e
def test_e2e_the_real_model_uses_the_memory_of_the_project(tmp_path: Path) -> None:
    """Stories 3 and 4 with the real model; the platform servers are scripted.

    The engineer describes a project with its logic, rejects the hardware, corrects the family
    with a short message (story 3, scenario 3), accepts, and asks for the block with a short
    message (story 3, scenario 1). Run by hand, with the key of the model:
    ``uv run pytest -m e2e agent/tests/test_session_project.py -s``.
    """
    from plc_agent import config as agent_config
    from plc_agent import model as model_module

    root = Path(__file__).resolve().parents[2]
    model = model_module.from_config(agent_config.load_config(root))
    routes: list[dict[str, Any]] = []
    route = model.route

    def recorded(request: dict[str, Any]) -> dict[str, Any]:
        answer = route(request)
        routes.append({"message": request["message"], **answer})
        return answer

    model.route = recorded  # type: ignore[method-assign]
    tools = FakeTools()
    pending = [
        E2E_PROJECT,
        "s",  # what was understood
        "n",  # the hardware (S7-1500 by default)
        "debes utilizar una arquitectura S7-1200",
        "s",
        "s",
        "crea el bloque del arranque",
        "n",  # the block is shown; nothing is imported
    ]
    printed: list[str] = []

    def read(prompt: str) -> str:
        line = pending.pop(0) if pending else "salir"
        printed.append(prompt + line)
        return line

    settings = Settings(work_dir=tmp_path, max_iterations=3, color=False)
    asyncio.run(app.run_console(model, tools, settings, read=read, write=printed.append))
    output = "\n".join(printed)
    print(output)
    print(json.dumps(routes, ensure_ascii=False, indent=2))

    # Story 4: the signals are named by type, one per line (TESIS-TASK-CONSOLA-INTERACTIVA),
    # and nothing is asked as missing data.
    assert "  DI 5: " in output and "  DO 3: " in output
    assert "Falta un dato" not in output
    # Story 3, scenario 3: the short correction is a new project that keeps the signals.
    assert [item["intent"] for item in routes[:3]] == [
        "create_project",
        "create_project",
        "create_block",
    ]
    summaries = [line for line in printed if line.startswith("Entendí:")]
    assert len(summaries) == 2
    assert "S7-1200" in summaries[1] and "S7-1200" not in summaries[0]
    assert "5 DI, 3 DO" in summaries[0] and "5 DI, 3 DO" in summaries[1]
    # Story 4, scenario 1: the logic that was described is said and kept as pending.
    assert "no se crearon" in output
    kept = saved(created_path(tools))
    assert len(kept["pending"]) >= 1
    assert kept["description"] == E2E_PROJECT
    # Story 3, scenario 1: the short request gives a block of the star-delta start.
    shown = output[output.index("crea el bloque del arranque") :].lower()
    assert "¿importo este bloque en el proyecto?" in shown
    assert "estrella" in shown and "tri" in shown
