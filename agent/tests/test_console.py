"""TESIS-TASK-C1-AGENTE: the console style module, the message format and the console loop."""

import asyncio
import io
from pathlib import Path

import pytest

from fakes import FakeModel, FakeTools
from plc_agent.console import app, theme
from plc_agent.core import Settings

# ---------------------------------------------------------------- style module (§2.2, §2.3)


@pytest.mark.parametrize(
    ("state", "label"),
    [
        ("disconnected", "[desconectado]"),
        ("connecting", "[conectando…]"),
        ("connected", "[conectado]"),
        ("compiling", "[compilando…]"),
        ("simulating", "[simulando…]"),
        ("error", "[error]"),
    ],
)
def test_every_session_state_has_its_text_label(state: str, label: str) -> None:
    assert theme.label(state, color=False) == label


def test_with_color_the_label_keeps_its_text_and_uses_the_design_token() -> None:
    painted = theme.label("error", color=True)
    assert "[error]" in painted
    # Painted by rich (TESIS-TASK-CONSOLA-INTERACTIVA): the background is --status-error-bg.
    assert "48;2;220;38;38" in painted
    assert painted.endswith("\x1b[0m")


def test_no_color_and_a_redirected_output_print_text_only(monkeypatch: pytest.MonkeyPatch) -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.delenv("NO_COLOR", raising=False)
    assert theme.use_color(Terminal()) is True
    assert theme.use_color(io.StringIO()) is False  # redirected: not a terminal
    monkeypatch.setenv("NO_COLOR", "1")
    assert theme.use_color(Terminal()) is False


# ---------------------------------------------------------------- compiler errors (§2.4)


def test_an_error_is_one_line_with_the_fields_in_the_order_of_the_common_format() -> None:
    error = {
        "platform": "tia",
        "location": {"block": "Motor_FC", "network": 2},
        "kind": "syntax",
        "message": "Operando no definido",
        "original_message": 'Operand "Arranque" is not defined',
    }
    assert theme.error_line(error, color=False) == (
        "[error] TIA Portal · Bloque Motor_FC · Red 2 · Sintaxis · "
        'Operando no definido "Operand "Arranque" is not defined"'
    )


def test_logix_uses_its_own_terms_and_a_missing_location_is_left_out() -> None:
    located = {
        "platform": "logix",
        "location": {"block": "MainRoutine", "network": 0},
        "kind": "syntax",
        "message": "m",
        "original_message": "",
    }
    assert theme.error_line(located, color=False) == (
        "[error] Studio 5000 · Rutina MainRoutine · Escalón 0 · Sintaxis · m"
    )
    bare = {**located, "location": {}, "kind": "other"}
    assert theme.error_line(bare, color=False) == "[error] Studio 5000 · Otro · m"


# ---------------------------------------------------------------- console loop


def console(
    tmp_path: Path, lines: list[str], tools: FakeTools | None = None
) -> tuple[str, FakeTools]:
    tools = tools or FakeTools()
    typed = iter(lines)
    printed: list[str] = []

    def read(_prompt: str) -> str:
        try:
            return next(typed)
        except StopIteration as end:
            raise EOFError from end

    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    asyncio.run(app.run_console(FakeModel(), tools, settings, read=read, write=printed.append))
    return "\n".join(printed), tools


def test_a_whole_conversation_creates_and_compiles_the_project(tmp_path: Path) -> None:
    output, tools = console(
        tmp_path, ["Rockwell, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva", "s", "sí", "salir"]
    )

    assert "Compiló en 1 iteración" in output
    assert "create_project" in tools.names()
    assert output.rstrip().endswith("Sesión terminada.")


def test_answering_no_and_then_nothing_creates_nothing(tmp_path: Path) -> None:
    output, tools = console(tmp_path, ["Rockwell, 24 DI", "n", "", "salir"])

    assert "No se creó nada" in output
    assert tools.calls == []


def test_each_request_gets_its_own_work_folder(tmp_path: Path) -> None:
    # TESIS-TASK-MEMORIA-PROYECTO: one project per session, so the second folder is the one
    # of a copy that a later session would open; here, the folder of the only project.
    _, tools = console(tmp_path, ["uno", "s", "s", "dos"])

    folders = [
        Path(call[2]["work_dir"]).parent
        for call in tools.platform_calls
        if call[1] == "create_project"
    ]
    assert len(folders) == 1
    assert folders[0].parent == tmp_path
    assert folders[0].name.endswith("-01")


def test_a_tool_failure_is_reported_and_the_console_keeps_running(tmp_path: Path) -> None:
    class Broken(FakeTools):
        async def call(self, server: str, tool: str, arguments: dict) -> dict:
            if server != "dominio":
                from plc_agent.core import ToolError

                raise ToolError("mcp-logix se cerró")
            return await super().call(server, tool, arguments)

    output, _ = console(tmp_path, ["uno", "s", "s", "salir"], tools=Broken())

    assert "[error]" in output and "mcp-logix se cerró" in output
    assert output.rstrip().endswith("Sesión terminada.")


def test_the_console_never_prints_ansi_codes_when_color_is_off(tmp_path: Path) -> None:
    output, _ = console(tmp_path, ["uno", "s", "s", "salir"])
    assert "\x1b[" not in output


# ---------------------------------------------------------------- TESIS-TASK-C5-AGENTE


def test_c5_after_a_project_a_request_for_a_block_runs_the_block_flow(tmp_path: Path) -> None:
    output, tools = console(
        tmp_path,
        [
            "Rockwell, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva",
            "s",
            "s",
            "Crea un bloque de arranque y paro de un motor con retardo de 5 s",
            "s",
            "salir",
        ],
    )

    assert output.count("Compiló en 1 iteración") == 2
    assert "Bloque Motor_Retardo" in output
    assert tools.flow_names("logix") == [
        "create_project",
        "compile_project",
        "list_blocks",
        "import_block",
        "compile_project",
        "add_block_call",
        "compile_project",
    ]
    call = next(arguments for _, tool, arguments in tools.calls if tool == "add_block_call")
    assert call["arguments"][0] == {"parameter": "Arranque", "operand": "DI_000"}


def test_c5_a_block_without_a_project_asks_for_one_or_for_the_path_of_an_existing_one(
    tmp_path: Path,
) -> None:
    output, tools = console(tmp_path, ["Crea un FB que arranque un motor", "", "salir"])

    # TESIS-TASK-MEMORIA-PROYECTO: the agent asks for the path instead of ending the request.
    assert "cree un proyecto o indique la ruta de uno existente" in output
    assert tools.calls == []


# ---------------------------------------------------------------- TESIS-TASK-C5-PROYECTO-EXISTENTE


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            r"Agrega un bloque de arranque y paro al proyecto D:\Planta\Linea 3\Linea_3.ap20",
            ("tia", r"D:\Planta\Linea 3\Linea_3.ap20"),
        ),
        (
            'Crea un AOI de conteo en "C:/Proyectos/Linea_3.ACD" por favor',
            ("logix", "C:/Proyectos/Linea_3.ACD"),
        ),
        ("pon un bloque en D:\\x\\Vieja.ap19", ("tia", "D:\\x\\Vieja.ap19")),
        ("Crea un bloque de arranque y paro", None),
        # TESIS-BUGFIX-RUTAS-POSIX: absolute POSIX paths (macOS, Linux) are found too.
        (
            "Lee el proyecto /Users/autor/Mis proyectos/Linea_3.ACD",
            ("logix", "/Users/autor/Mis proyectos/Linea_3.ACD"),
        ),
        ('Edita "/tmp/planta/Linea_3.ap20" por favor', ("tia", "/tmp/planta/Linea_3.ap20")),
        # A slash inside a word does not start a path.
        ("Lee el proyecto de TIA/Siemens en /srv/x.ap20", ("tia", "/srv/x.ap20")),
        ("Compara TIA/Studio 5000 en Linea_3.ap20", None),
    ],
)
def test_c5_the_console_finds_the_path_of_an_existing_project_in_the_request(
    text: str, expected: tuple[str, str] | None
) -> None:
    assert app.existing_project(text) == expected


def test_c5_scenario1_a_block_for_an_existing_project_goes_into_a_copy(tmp_path: Path) -> None:
    source = r"D:\Planta\Linea_3.ap20"
    output, tools = console(
        tmp_path,
        [f"Agrega un bloque de arranque y paro con retardo al proyecto {source}", "s", "salir"],
    )

    opened = next(arguments for _, tool, arguments in tools.calls if tool == "open_project_copy")
    assert opened["platform"] == "tia"
    assert opened["source_path"] == source
    assert str(tmp_path) in opened["work_dir"]
    # The engineer is told where the copy is and that the original was not touched.
    assert "copia" in output and "original no se modifica" in output
    # Every later call works on the copy, never on the original.
    later = [arguments for _, tool, arguments in tools.calls if tool != "open_project_copy"]
    paths = {arguments["project_path"] for arguments in later if "project_path" in arguments}
    assert len(paths) == 1 and source not in paths and "copia" in paths.pop()
    assert "create_project" not in tools.names()
    assert "Compiló en 1 iteración" in output


def test_c5_scenario3_an_existing_project_that_cannot_be_used_stops_with_the_instruction(
    tmp_path: Path,
) -> None:
    refused = {
        "platform": "tia",
        "location": {},
        "kind": "other",
        "message": "El proyecto es de otra versión de TIA Portal (.ap19); se trabaja con V20.",
        "original_message": "",
    }
    printed: list[str] = []
    lines = iter(["Crea un bloque en D:\\x\\Vieja.ap19", "salir"])
    tools = FakeTools(open_errors=[refused])
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)

    asyncio.run(
        app.run_console(
            FakeModel(), tools, settings, read=lambda _: next(lines), write=printed.append
        )
    )

    output = "\n".join(printed)
    assert "otra versión" in output
    assert tools.flow_names() == ["open_project_copy"]


# ---------------------------------------------------------------- TESIS-TASK-C4-EDITAR-BLOQUE

EDIT_REQUEST = "Cambia el retardo de Motor_Retardo a 8 segundos"


def _project_with_the_timer() -> FakeTools:
    from fakes import block_fixture

    return FakeTools(project_blocks=[block_fixture("temporizador")])


def test_c4_after_a_project_a_request_to_change_a_block_runs_the_edit_flow(tmp_path: Path) -> None:
    output, tools = console(
        tmp_path,
        [
            "Rockwell, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva",
            "s",
            "s",
            EDIT_REQUEST,
            "s",
            "salir",
        ],
        tools=_project_with_the_timer(),
    )

    assert "Edición aplicada en 1 iteración" in output
    assert "Escalón 1" in output
    sent = next(arguments for _, tool, arguments in tools.calls if tool == "import_block")
    assert sent["overwrite"] is True
    assert "add_block_call" not in tools.names()


def test_c4_an_edit_without_a_project_asks_for_one(tmp_path: Path) -> None:
    output, tools = console(tmp_path, [EDIT_REQUEST, "", "salir"])

    assert "No hay ningún proyecto en la carpeta de trabajo" in output
    assert tools.calls == []


def test_c4_an_edit_of_an_existing_project_is_made_on_a_copy(tmp_path: Path) -> None:
    output, tools = console(
        tmp_path,
        [EDIT_REQUEST + r" en D:\Planta\Linea_3.ap20", "s", "salir"],
        tools=_project_with_the_timer(),
    )

    assert "Trabajo sobre una copia del proyecto" in output
    assert "Edición aplicada" in output
    names = tools.names("tia")
    assert names[0] == "open_project_copy"
    copied = next(arguments for _, tool, arguments in tools.calls if tool == "import_block")
    assert copied["project_path"].endswith("Linea_3-copia.ap20")
    assert all(
        "Planta" not in arguments.get("project_path", "")
        for _, _, arguments in tools.platform_calls
    )


def test_c4_after_a_copy_was_read_an_edit_works_on_that_copy(tmp_path: Path) -> None:
    output, tools = console(
        tmp_path,
        [r"¿Qué tiene el proyecto D:\Planta\Linea_3.ACD?", EDIT_REQUEST, "s", "salir"],
        tools=_project_with_the_timer(),
    )

    assert "Edición aplicada" in output
    assert tools.names("logix").count("open_project_copy") == 1


def test_c4_the_welcome_names_the_edit(tmp_path: Path) -> None:
    output, _ = console(tmp_path, ["salir"])

    assert "cambio" in output.splitlines()[0]
