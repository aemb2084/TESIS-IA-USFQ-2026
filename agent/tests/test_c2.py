"""TESIS-TASK-C2-AGENTE: reading the structure and the logic of a project from the console.

The servers are scripted with the fixtures of the contract (``read_project.output`` and
``export_block.output``). Nothing the console prints comes from the language model: the flow
never calls it, so it cannot invent a tag or a network.
"""

import asyncio
import copy
import json
from pathlib import Path
from typing import Any

import plc_contract
from fakes import FakeModel, FakeTools, FakeUi
from plc_agent.c2 import ReadFlow, named_block
from plc_agent.c5 import BlockTarget
from plc_agent.console import app
from plc_agent.core import Settings

FIXTURES = Path(plc_contract.SCHEMAS_DIR) / "fixtures"
PROTECTION = {
    "platform": "tia",
    "location": {},
    "kind": "other",
    "message": (
        "TIA Portal no pudo leer el proyecto (puede ser de otra versión). No se cambió nada."
    ),
    "original_message": "The project was created with a newer version.",
}


def fixture(schema: str, name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / schema / "valid" / f"{name}.json").read_text(encoding="utf-8"))


def settings(tmp_path: Path) -> Settings:
    return Settings(work_dir=tmp_path, max_iterations=3, color=False)


def target(platform: str = "tia") -> BlockTarget:
    extension = ".ap20" if platform == "tia" else ".ACD"
    return BlockTarget(platform=platform, project_path=f"D:/trabajo/Mezcladora_01{extension}")


def read(
    text: str, tools: FakeTools, tmp_path: Path, platform: str = "tia", existing: bool = False
) -> FakeUi:
    ui = FakeUi()
    where = target(platform)
    where.existing = existing
    asyncio.run(ReadFlow(tools, ui, settings(tmp_path)).run(text, where))
    return ui


# ---------------------------------------------------------------- the block of the request


def test_the_block_of_a_request_is_one_the_project_has() -> None:
    blocks = [{"name": "Main"}, {"name": "Motor_Arranque_Paro"}, {"name": "Motor"}]
    assert named_block("muéstrame la lógica de motor_arranque_paro", blocks) == blocks[1]
    assert named_block("muéstrame la lógica de Motor.", blocks) == blocks[2]
    assert named_block("¿qué tiene el proyecto?", blocks) is None
    # A name inside another word is not that block.
    assert named_block("muestra Motorizado", blocks) is None


def test_a_folder_of_a_posix_path_is_not_taken_for_a_block() -> None:
    # TESIS-BUGFIX-RUTAS-POSIX: as with a Windows path, the folders of the path are not blocks.
    blocks = [{"name": "Main"}, {"name": "Motor"}]
    assert named_block("lee el proyecto /srv/Motor/Linea_3.ACD", blocks) is None
    assert named_block(r"lee el proyecto D:\Motor\Linea_3.ACD", blocks) is None


# ---------------------------------------------------------------- scenario 1: structure


def test_scenario1_the_structure_of_the_session_project_is_shown(tmp_path: Path) -> None:
    tools = FakeTools()

    ui = read("¿Qué tiene el proyecto?", tools, tmp_path)

    assert tools.names("tia") == ["read_project"]
    text = ui.text
    assert "[conectando…] Leyendo el proyecto en TIA Portal" in text
    assert "Controlador PLC_1: 6ES7 511-1AK02-0AB0, firmware V2.9, IP 192.168.1.10" in text
    assert "Módulos (2):" in text
    assert "  Ranura 2: 6ES7 521-1BH00-0AB0 (DI_Slot02)" in text
    assert "Tags (3):" in text
    assert "  DI_000: Bool, %I0.0" in text
    assert "Bloques (2):" in text
    assert "  FB Motor_Arranque_Paro [LAD]" in text
    assert "    Entradas: Arranque Bool, Paro Bool" in text
    assert "    Salidas: Motor Bool" in text
    assert "  OB Main [LAD]" in text


def test_scenario1_in_studio_5000_the_terms_and_the_tag_scopes_are_its_own(
    tmp_path: Path,
) -> None:
    ui = read("¿Qué tiene el proyecto?", FakeTools(), tmp_path, platform="logix")

    text = ui.text
    assert "Leyendo el proyecto en Studio 5000" in text
    assert "Controlador Mezcladora_01: 1756-L85E, firmware 38, IP 192.168.1.10" in text
    assert "  DI_000: alias de Local:1:I.Data.0" in text
    assert "  Motor_01: Motor_Arranque_Paro" in text
    assert "  Contador_Piezas: DINT (programa MainProgram)" in text
    assert "  Programa MainProgram" in text
    assert "  Rutina MainRoutine [RLL] (programa MainProgram)" in text
    assert "  AOI Motor_Arranque_Paro [RLL]" in text


def test_a_project_without_modules_ip_or_interface_says_so(tmp_path: Path) -> None:
    tools = FakeTools(read_result=fixture("read_project.output", "tia_proyecto_existente"))

    text = read("¿Qué tiene el proyecto?", tools, tmp_path).text

    assert "Módulos: ninguno" in text
    assert '  CONTROL: "ON_OFF", %I0.0' in text
    assert "    No se pudo leer la interfaz: el bloque no compila." in text
    without_ip = FakeTools(read_result=fixture("read_project.output", "logix_sin_ip"))
    text = read("¿Qué tiene el proyecto?", without_ip, tmp_path, platform="logix").text
    assert "Controlador PRUEBA: 1756-L81E, firmware 38, sin IP" in text
    assert "Tags: ninguno" in text
    assert "Bloques: ninguno" in text


# ---------------------------------------------------------------- scenario 2: logic


def test_scenario2_the_logic_of_a_block_is_shown_with_networks_in_tia_portal(
    tmp_path: Path,
) -> None:
    tools = FakeTools()

    ui = read("Muéstrame la lógica de Motor_Arranque_Paro", tools, tmp_path)

    assert tools.names("tia") == ["read_project", "export_block"]
    arguments = tools.calls[-1][2]
    assert arguments["block_name"] == "Motor_Arranque_Paro"
    assert "program" not in arguments
    text = ui.text
    assert "Lógica de FB Motor_Arranque_Paro [LAD]" in text
    assert "  Entradas: Arranque BOOL, Paro BOOL" in text
    line = "  Red 1 · Enclavamiento del motor: (Arranque O Motor) Y NO Paro -> COIL Motor"
    assert line in text
    assert "  Red 2: vacía" in text
    # The structure is not printed when a block was asked for.
    assert "Controlador" not in text


def test_scenario2_in_studio_5000_a_network_is_a_rung_and_a_routine_names_its_program(
    tmp_path: Path,
) -> None:
    tools = FakeTools(
        export_results={"MainRoutine": fixture("export_block.output", "red_fuera_del_modelo")}
    )

    ui = read("muestra la lógica de MainRoutine", tools, tmp_path, platform="logix")

    arguments = tools.calls[-1][2]
    assert (arguments["block_name"], arguments["program"]) == ("MainRoutine", "MainProgram")
    assert "Lógica de Rutina MainRoutine [RLL]" in ui.text
    assert "  Escalón 0 · Enclavamiento del motor:" in ui.text


# ---------------------------------------------------------------- scenario 3: unsupported


def test_scenario3_what_was_not_converted_is_counted_explained_and_shown(tmp_path: Path) -> None:
    tools = FakeTools(
        export_results={"MainRoutine": fixture("export_block.output", "red_fuera_del_modelo")}
    )

    text = read("muestra la lógica de MainRoutine", tools, tmp_path, platform="logix").text

    assert "1 de 2 escalones no se pudo convertir al Ladder neutral" in text
    assert "  Escalón 1: no convertible. La instrucción ON_OFF_AOI no está en el Ladder" in text
    assert "      ON_OFF_AOI(AOI1,CONTROL.ON,CONTROL.OFF,CONTROL.OUT);" in text


def test_scenario3_a_block_in_another_language_shows_its_whole_text(tmp_path: Path) -> None:
    result = fixture("export_block.output", "bloque_scl")
    structure = fixture("read_project.output", "tia")
    structure["blocks"].append(
        {"name": "Escalar_FC", "kind": "function", "language": "SCL", "interface": None}
    )
    tools = FakeTools(read_result=structure, export_results={"Escalar_FC": result})

    text = read("ver Escalar_FC", tools, tmp_path).text

    assert "Lógica de FC Escalar_FC [SCL]" in text
    assert "1 de 1 red no se pudo convertir al Ladder neutral" in text
    assert "      IF #Crudo < 0 THEN" in text
    assert "      END_IF;" in text


# ---------------------------------------------------------------- scenario 5: failures


def test_scenario5_a_project_that_cannot_be_read_is_an_error_line_and_nothing_else(
    tmp_path: Path,
) -> None:
    failed = fixture("read_project.output", "no_abre")
    failed["errors"] = [PROTECTION]
    tools = FakeTools(read_result=failed)

    ui = read("¿Qué tiene el proyecto?", tools, tmp_path)

    error = (
        "[error] TIA Portal · Otro · TIA Portal no pudo leer el proyecto (puede ser de otra "
        'versión). No se cambió nada. "The project was created with a newer version."'
    )
    assert ui.said[-1] == error
    assert "Controlador" not in ui.text
    assert "Módulos" not in ui.text


def test_scenario5_a_block_that_cannot_be_exported_is_an_error_line_without_logic(
    tmp_path: Path,
) -> None:
    failed = fixture("export_block.output", "bloque_inexistente")
    failed["name"] = "Motor_Arranque_Paro"
    tools = FakeTools(export_results={"Motor_Arranque_Paro": failed})

    ui = read("muestra la lógica de Motor_Arranque_Paro", tools, tmp_path)

    assert ui.said[-1].startswith("[error] TIA Portal · Otro · El proyecto no tiene un bloque")
    assert "Red 1" not in ui.text
    assert "Lógica de" not in ui.text


def test_scenario5_a_partial_structure_with_errors_is_not_shown_as_complete(
    tmp_path: Path,
) -> None:
    partial = fixture("read_project.output", "tia")
    partial["errors"] = [PROTECTION]
    tools = FakeTools(read_result=partial)

    ui = read("¿Qué tiene el proyecto?", tools, tmp_path)

    assert "Controlador" not in ui.text
    assert ui.said[-1].startswith("[error]")


def test_asking_for_logic_without_naming_a_block_shows_the_structure_and_the_blocks(
    tmp_path: Path,
) -> None:
    """TESIS-TASK-MEMORIA-PROYECTO, story 4, scenario 3: a word like «lógica» is not a block."""
    tools = FakeTools()

    for request in (
        "muéstrame la lógica de Bomba_7",
        "lee el proyecto, ninguna lógica se ha creado",
    ):
        ui = read(request, tools, tmp_path)

        assert "No encontré en la solicitud" not in ui.text
        assert "Controlador" in ui.text
        assert "Tags (" in ui.text and "Bloques (" in ui.text
        # The blocks the engineer can ask for close the reading.
        assert "nombre uno de estos bloques" in ui.said[-1]
        assert "Main, Motor_Arranque_Paro" in ui.said[-1]
    assert tools.names("tia") == ["read_project", "read_project"]


def test_a_reading_that_asks_for_the_structure_does_not_add_the_list_of_blocks(
    tmp_path: Path,
) -> None:
    ui = read("¿Qué tiene el proyecto?", FakeTools(), tmp_path)

    assert "nombre uno de estos bloques" not in ui.text


# ---------------------------------------------------------------- an existing project (TIA)


def test_a_copy_of_an_existing_tia_project_is_compiled_before_it_is_read(tmp_path: Path) -> None:
    tools = FakeTools()

    ui = read("¿Qué tiene el proyecto?", tools, tmp_path, existing=True)

    assert tools.names("tia") == ["compile_project", "read_project"]
    assert "[compilando…] Compilando la copia para poder leer sus bloques" in ui.text


def test_a_copy_that_does_not_compile_is_still_read_and_the_engineer_is_told(
    tmp_path: Path,
) -> None:
    broken = copy.deepcopy(PROTECTION)
    broken["message"] = "Operando no definido"
    tools = FakeTools(
        compile_results=[[broken]],
        read_result=fixture("read_project.output", "tia_proyecto_existente"),
    )

    ui = read("¿Qué tiene el proyecto?", tools, tmp_path, existing=True)

    assert tools.names("tia") == ["compile_project", "read_project"]
    assert "La copia no compila (1 error)" in ui.text
    assert "Controlador G2_PLC_1" in ui.text


def test_a_copy_of_a_studio_5000_project_is_read_without_compiling(tmp_path: Path) -> None:
    tools = FakeTools()

    read("¿Qué tiene el proyecto?", tools, tmp_path, platform="logix", existing=True)

    assert tools.names("logix") == ["read_project"]


# ---------------------------------------------------------------- the console


def run_console(lines: list[str], tools: FakeTools, tmp_path: Path) -> tuple[str, FakeModel]:
    pending = list(lines) + ["salir"]
    printed: list[str] = []
    model = FakeModel()

    def read_line(prompt: str) -> str:
        printed.append(prompt)
        return pending.pop(0)

    asyncio.run(
        app.run_console(model, tools, settings(tmp_path), read=read_line, write=printed.append)
    )
    return "\n".join(printed), model


def test_scenario4_an_existing_project_named_in_the_request_is_read_through_a_copy(
    tmp_path: Path,
) -> None:
    tools = FakeTools()

    text, model = run_console(["¿Qué tiene el proyecto D:\\Planta\\Linea_3.ACD?"], tools, tmp_path)

    assert tools.flow_names("logix") == ["open_project_copy", "read_project"]
    assert tools.calls[0][2]["source_path"] == "D:\\Planta\\Linea_3.ACD"
    assert tools.calls[1][2]["project_path"].endswith("Linea_3-copia.ACD")
    assert "Trabajo sobre una copia del proyecto" in text
    assert "El original no se modifica." in text
    assert "Controlador Mezcladora_01" in text
    # Reading never asks the language model.
    assert model.interpret_calls == []


def test_reading_without_a_project_asks_the_engineer_for_its_path(tmp_path: Path) -> None:
    tools = FakeTools()

    # TESIS-TASK-MEMORIA-PROYECTO: the agent asks; an empty answer with no project cancels.
    text, _ = run_console(["¿Qué tiene el proyecto?", ""], tools, tmp_path)

    assert tools.calls == []
    assert "Indique la carpeta del proyecto o la ruta de su archivo" in text


def test_a_project_that_cannot_be_copied_is_an_error_and_is_not_read(tmp_path: Path) -> None:
    tools = FakeTools(open_errors=[PROTECTION])

    text, _ = run_console(["Lee el proyecto D:\\Planta\\Linea_3.ap20"], tools, tmp_path)

    assert tools.flow_names("tia") == ["open_project_copy"]
    assert "[error] TIA Portal · Otro ·" in text


def test_the_project_read_last_stays_for_the_next_read_request(tmp_path: Path) -> None:
    tools = FakeTools()

    text, _ = run_console(
        ["Lee el proyecto D:\\Planta\\Linea_3.ACD", "muéstrame la lógica de MainRoutine"],
        tools,
        tmp_path,
    )

    assert tools.flow_names("logix") == [
        "open_project_copy",
        "read_project",
        "read_project",
        "export_block",
    ]
    assert "Lógica de Rutina MainRoutine" in text


def test_every_text_of_reading_can_be_printed_by_a_redirected_console() -> None:
    from plc_agent import messages

    for name in dir(messages):
        value = getattr(messages, name)
        if name.startswith("READ_") and isinstance(value, str):
            value.encode("cp1252")
