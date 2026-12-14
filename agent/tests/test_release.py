"""TESIS-TASK-CONSOLA-CONVERSACION: the console releases the project when a request ends.

mcp-tia and mcp-logix keep the project open between calls, and the engineering software does
not let the engineer open a project another session holds. When a request of the console ends,
the servers it used save and close their project (``close_project``); the next request opens it
again. The flows of the core, which the evaluation harness drives, do not change.

Scenarios:

1. Given a request that used a platform, when it ends (well, cancelled or with an error), then
   that platform closes its project and the engineer is told it can be opened.
2. Given a request that used no platform, then nothing is closed.
3. Given a project that could not be closed, then the engineer reads the error and the console
   keeps running.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fakes import FakeModel, FakeTools
from plc_agent.console import app
from plc_agent.core import Settings, ToolError

PROJECT = "Rockwell, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva"
QUESTION = "¿Qué diferencia hay entre un FB y un FC?"


def console(
    tmp_path: Path, lines: list[str], tools: FakeTools, model: FakeModel | None = None
) -> str:
    pending = [*lines, "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        printed.append(prompt)
        return pending.pop(0)

    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    asyncio.run(
        app.run_console(model or FakeModel(), tools, settings, read=read, write=printed.append)
    )
    return "\n".join(printed)


# ---------------------------------------------------------------- scenario 1


def test_scenario1_after_a_new_project_the_platform_closes_it_and_the_engineer_is_told(
    tmp_path: Path,
) -> None:
    tools = FakeTools()

    output = console(tmp_path, [PROJECT, "s", "s"], tools)

    assert tools.calls[-1] == ("logix", "close_project", {"platform": "logix"})
    assert tools.names("logix") == ["create_project", "compile_project", "close_project"]
    created = next(arguments for _, tool, arguments in tools.calls if tool == "compile_project")
    released = [line for line in output.splitlines() if "ya puede abrirlo en Studio 5000" in line]
    assert len(released) == 1
    assert created["project_path"] in released[0]
    # The release is the last thing of the request: after the summary of the flow.
    assert output.index("Compiló en 1 iteración") < output.index(released[0])


def test_scenario1_every_request_releases_and_the_next_one_works_on_the_same_project(
    tmp_path: Path,
) -> None:
    tools = FakeTools()

    output = console(tmp_path, [PROJECT, "s", "s", "¿Qué tiene el proyecto?"], tools)

    assert tools.names("logix") == [
        "create_project",
        "compile_project",
        "close_project",
        "read_project",
        "close_project",
    ]
    assert output.count("ya puede abrirlo en Studio 5000") == 2
    assert "Controlador" in output


def test_scenario1_the_copy_of_an_existing_project_is_released_too(tmp_path: Path) -> None:
    tools = FakeTools()

    output = console(tmp_path, [r"¿Qué tiene el proyecto D:\Planta\Linea_3.ap20?"], tools)

    assert tools.names("tia") == [
        "open_project_copy",
        "compile_project",
        "read_project",
        "close_project",
    ]
    released = next(line for line in output.splitlines() if "ya puede abrirlo" in line)
    assert "TIA Portal" in released
    assert "Linea_3-copia.ap20" in released


def test_scenario1_a_cancelled_request_that_touched_the_platform_releases_it(
    tmp_path: Path,
) -> None:
    tools = FakeTools()

    # The copy is opened and the block is proposed; the engineer does not accept the import.
    console(
        tmp_path,
        [r"Crea un bloque de arranque y paro con retardo en D:\Planta\Linea_3.ap20", "n"],
        tools,
    )

    assert "import_block" not in tools.names()
    assert tools.names("tia")[-1] == "close_project"


def test_scenario1_a_request_that_fails_with_a_tool_error_still_releases(tmp_path: Path) -> None:
    class BrokenCompiler(FakeTools):
        async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
            if tool == "compile_project":
                self.calls.append((server, tool, arguments))
                raise ToolError("mcp-logix no respondió")
            return await super().call(server, tool, arguments)

    tools = BrokenCompiler()

    output = console(tmp_path, [PROJECT, "s", "s"], tools)

    assert "mcp-logix no respondió" in output
    assert tools.names("logix") == ["create_project", "compile_project", "close_project"]


# ---------------------------------------------------------------- scenario 2


def test_scenario2_a_conversation_closes_nothing(tmp_path: Path) -> None:
    tools = FakeTools()
    model = FakeModel(routes=[{"intent": "chat", "answer": "Un FB conserva sus datos."}])

    output = console(tmp_path, [QUESTION], tools, model)

    assert tools.calls == []
    assert "ya puede abrirlo" not in output


def test_scenario2_a_new_project_the_engineer_does_not_confirm_closes_nothing(
    tmp_path: Path,
) -> None:
    tools = FakeTools()

    console(tmp_path, [PROJECT, "n", ""], tools)

    assert tools.names() == []


def test_scenario2_when_the_server_had_nothing_open_the_engineer_is_told_nothing(
    tmp_path: Path,
) -> None:
    tools = FakeTools(close_results=[{"closed": False, "project_path": None, "errors": []}])

    output = console(tmp_path, [PROJECT, "s", "s"], tools)

    assert tools.names("logix")[-1] == "close_project"
    assert "ya puede abrirlo" not in output
    assert "[error]" not in output


# ---------------------------------------------------------------- scenario 3


def test_scenario3_a_project_that_could_not_be_closed_is_an_error_line(tmp_path: Path) -> None:
    refused = {
        "platform": "logix",
        "location": {},
        "kind": "other",
        "message": "No se pudo guardar y cerrar el proyecto; sigue abierto en el agente.",
        "original_message": "LogixSdkException: The project could not be saved.",
    }
    tools = FakeTools(
        close_results=[{"closed": False, "project_path": "D:/x/P.ACD", "errors": [refused]}]
    )
    model = FakeModel(
        routes=[
            {"intent": "create_project", "answer": ""},
            {"intent": "chat", "answer": "Sigo aquí."},
        ]
    )

    output = console(tmp_path, [PROJECT, "s", "s", "¿sigues ahí?"], tools, model)

    assert "[error] Studio 5000 · Otro · No se pudo guardar y cerrar el proyecto" in output
    assert "ya puede abrirlo" not in output
    assert "Sigo aquí." in output


def test_scenario3_a_server_that_does_not_answer_the_release_does_not_end_the_session(
    tmp_path: Path,
) -> None:
    class NoRelease(FakeTools):
        async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
            if tool == "close_project":
                self.calls.append((server, tool, arguments))
                raise ToolError("mcp-logix se cerró")
            return await super().call(server, tool, arguments)

    tools = NoRelease()

    output = console(tmp_path, [PROJECT, "s", "s"], tools)

    assert "[error]" in output and "mcp-logix se cerró" in output
    assert output.rstrip().endswith("Sesión terminada.")
