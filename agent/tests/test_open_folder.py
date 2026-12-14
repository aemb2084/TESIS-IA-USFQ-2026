"""TESIS-TASK-ABRIR-CARPETA: the engineer names the folder of the project, not its file.

Story 1 (a folder with one project):
  1. a folder with a project of TIA Portal is used and said; 2. a folder with a project of
  Studio 5000 and its backups uses the project without asking; 3. a folder without a project is
  said and asked again; 4. the path of the file works as before; 5. a path that does not exist
  is said and asked again.
Story 2 (a folder with several projects):
  1. the projects are listed and one is chosen by its number; 2. the platforms may be mixed;
  3. an empty answer or a number that is not in the list goes back to the question.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from fakes import FakeModel, FakeTools
from plc_agent import memory, projects
from plc_agent.console import app
from plc_agent.core import Settings

READ = "¿Qué tiene el proyecto?"
ASK = "Indique la carpeta del proyecto o la ruta de su archivo"
# A copy of a project of TIA Portal is compiled before it is read.
TIA_READ = ["open_project_copy", "compile_project", "read_project"]
LOGIX_READ = ["open_project_copy", "read_project"]


def console(work: Path, lines: list[str]) -> tuple[str, FakeTools]:
    """Run the console over the typed lines; the output holds the prompts and what was said."""
    tools = FakeTools()
    pending = [*lines, "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        printed.append(prompt)
        return pending.pop(0)

    settings = Settings(work_dir=work, max_iterations=5, color=False)
    asyncio.run(app.run_console(FakeModel(), tools, settings, read=read, write=printed.append))
    return "\n".join(printed), tools


def folder_with(tmp_path: Path, *names: str) -> Path:
    """A folder of the engineer, outside the work folder, with these empty files."""
    folder = tmp_path / "planta" / "Mezcla"
    folder.mkdir(parents=True)
    for name in names:
        (folder / name).touch()
    return folder


# ================================================================ find_projects


def test_find_projects_finds_the_project_of_each_platform_whatever_the_case(
    tmp_path: Path,
) -> None:
    folder = folder_with(tmp_path, "Mezcla.AP20", "Llenado.acd")

    assert projects.find_projects(folder) == [
        ("logix", str(folder / "Llenado.acd")),
        ("tia", str(folder / "Mezcla.AP20")),
    ]


def test_find_projects_ignores_everything_that_is_not_a_project(tmp_path: Path) -> None:
    folder = folder_with(
        tmp_path,
        "Mezcla.ap20",
        "Mezcla.zap20",
        "Vieja.ap19",
        "Nueva.ap21",
        "Rutina.L5X",
        "Llenado.Sem",
        "Llenado.Wrk",
        "Llenado.ACD.BAK",
        "Mezcla.plc-agent.json",
        "notas.txt",
    )
    # What TIA Portal keeps next to the project, and a folder named like a project.
    for name in ("System", "XRef", "Carpeta.ap20"):
        (folder / name).mkdir()

    assert projects.find_projects(folder) == [("tia", str(folder / "Mezcla.ap20"))]


def test_find_projects_does_not_look_into_subfolders(tmp_path: Path) -> None:
    folder = folder_with(tmp_path)
    (folder / "Otro").mkdir()
    (folder / "Otro" / "Otro.ap20").touch()
    (folder / "Otro" / "Otro.ACD").touch()

    assert projects.find_projects(folder) == []


def test_find_projects_leaves_out_the_backups_of_studio_5000(tmp_path: Path) -> None:
    folder = folder_with(
        tmp_path, "Llenado.ACD", "Llenado.BAK000.ACD", "Llenado.bak001.acd", "Llenado.BAK12.ACD"
    )

    assert projects.find_projects(folder) == [("logix", str(folder / "Llenado.ACD"))]


def test_find_projects_keeps_a_project_whose_name_only_looks_like_a_backup(
    tmp_path: Path,
) -> None:
    # Not ``.BAK`` and digits right before the extension: these are projects.
    folder = folder_with(tmp_path, "Tanque.BAK.ACD", "BAK001.ACD", "Linea.BAKx1.ACD")

    assert [Path(path).name for _, path in projects.find_projects(folder)] == [
        "BAK001.ACD",
        "Linea.BAKx1.ACD",
        "Tanque.BAK.ACD",
    ]


def test_find_projects_sorts_by_file_name_whatever_the_case(tmp_path: Path) -> None:
    folder = folder_with(tmp_path, "zeta.ap20", "Beta.ACD", "alfa.ap20")

    assert [Path(path).name for _, path in projects.find_projects(folder)] == [
        "alfa.ap20",
        "Beta.ACD",
        "zeta.ap20",
    ]


def test_find_projects_of_a_folder_that_does_not_exist_is_empty(tmp_path: Path) -> None:
    assert projects.find_projects(tmp_path / "no_existe") == []


# ================================================================ story 1


def test_story1_scenario1_a_folder_with_a_project_of_tia_portal_is_used(tmp_path: Path) -> None:
    work = tmp_path / "work"
    folder = folder_with(tmp_path, "Mezcla.ap20", "Mezcla.plc-agent.txt")
    for name in ("System", "XRef", "UserFiles"):
        (folder / name).mkdir()
    project = folder / "Mezcla.ap20"

    output, tools = console(work, [READ, str(folder)])

    assert f"Proyecto encontrado en la carpeta: {project} (TIA Portal)." in output
    assert tools.flow_names("tia") == TIA_READ
    assert tools.flow_names("logix") == []
    opened = tools.calls[0][2]
    assert opened["platform"] == "tia"
    assert opened["source_path"] == str(project)
    # The session is tied to the project: the header and the menu name it with its platform.
    assert "Mezcla-copia" in output and "TIA Portal" in output
    assert output.count(ASK) == 1


def test_story1_scenario1_the_folder_may_be_typed_between_quotes(tmp_path: Path) -> None:
    folder = folder_with(tmp_path, "Mezcla.ap20")

    _, tools = console(tmp_path / "work", [READ, f'  "{folder}"  '])

    assert tools.calls[0][2]["source_path"] == str(folder / "Mezcla.ap20")


def test_story1_scenario2_a_folder_with_a_project_of_studio_5000_and_its_backups(
    tmp_path: Path,
) -> None:
    folder = folder_with(tmp_path, "Llenado.ACD", "Llenado.BAK000.ACD", "Llenado.BAK001.ACD")

    output, tools = console(tmp_path / "work", [READ, str(folder)])

    assert f"Proyecto encontrado en la carpeta: {folder / 'Llenado.ACD'} (Studio 5000)." in output
    assert tools.flow_names("logix") == LOGIX_READ
    assert tools.calls[0][2]["source_path"] == str(folder / "Llenado.ACD")
    # No choice was offered and the backups are never named.
    assert "BAK" not in output
    assert "¿Cuál abro?" not in output


def test_story1_a_project_of_the_agent_found_in_its_folder_is_opened_in_place(
    tmp_path: Path,
) -> None:
    # ``_is_own`` is decided over the file that was found, as with a path of a file.
    path = tmp_path / "20261126-101500-01" / "iter-1" / "Linea_3.ACD"
    path.parent.mkdir(parents=True)
    path.touch()
    kept = memory.ProjectMemory()
    kept.bind("logix", str(path))
    kept.save()

    output, tools = console(tmp_path, [READ, str(path.parent)])

    assert "open_project_copy" not in tools.names()
    assert tools.calls[0][:2] == ("logix", "read_project")
    assert tools.calls[0][2]["project_path"] == str(path)
    assert "sin copia" in output


def test_story1_scenario3_a_folder_without_a_project_is_said_and_asked_again(
    tmp_path: Path,
) -> None:
    folder = folder_with(tmp_path, "notas.txt")
    (folder / "Otro").mkdir()
    (folder / "Otro" / "Otro.ap20").touch()

    output, tools = console(tmp_path / "work", [READ, str(folder), ""])

    assert (
        f"En la carpeta {folder} no hay un proyecto de TIA Portal V20 (.ap20) ni de "
        "Studio 5000 V38 (.ACD)."
    ) in output
    assert output.count(ASK) == 2
    assert "vacío para cancelar" in output
    assert "Solicitud cancelada" in output
    assert tools.calls == []


def test_story1_scenario3_after_an_empty_folder_another_folder_is_accepted(
    tmp_path: Path,
) -> None:
    folder = folder_with(tmp_path, "Mezcla.ap20")
    empty = tmp_path / "vacia"
    empty.mkdir()

    _, tools = console(tmp_path / "work", [READ, str(empty), str(folder)])

    assert tools.flow_names("tia") == TIA_READ


@pytest.mark.parametrize("name", ["Linea_3.ap20", "Linea_3.ACD"])
def test_story1_scenario4_the_path_of_the_file_works_as_before(tmp_path: Path, name: str) -> None:
    # Another project in the same folder changes nothing: the file was named.
    folder = folder_with(tmp_path, name, "Otro.ap20")
    platform = "logix" if name.endswith(".ACD") else "tia"

    output, tools = console(tmp_path / "work", [READ, str(folder / name)])

    assert tools.flow_names(platform) == (TIA_READ if platform == "tia" else LOGIX_READ)
    assert tools.calls[0][2]["source_path"] == str(folder / name)
    assert "Proyecto encontrado en la carpeta" not in output
    assert "¿Cuál abro?" not in output
    assert output.count(ASK) == 1


@pytest.mark.parametrize("missing", ["no_existe", "no_existe/Mezcla.ap20", "no_existe/x.ACD"])
def test_story1_scenario5_a_folder_or_a_file_that_does_not_exist_is_asked_again(
    tmp_path: Path, missing: str
) -> None:
    path = tmp_path / missing

    output, tools = console(tmp_path / "work", [READ, str(path), ""])

    assert f"No existe la carpeta ni el archivo {path}." in output
    assert output.count(ASK) == 2
    assert tools.calls == []


def test_story1_a_file_that_is_not_a_project_is_still_refused(tmp_path: Path) -> None:
    folder = folder_with(tmp_path, "notas.txt", "Mezcla.ap20")

    output, tools = console(tmp_path / "work", [READ, str(folder / "notas.txt"), ""])

    assert "no es un proyecto" in output
    assert tools.calls == []


def test_story1_the_question_says_a_folder_or_a_file_is_accepted(tmp_path: Path) -> None:
    output, _ = console(tmp_path / "work", [READ, ""])

    assert (
        "Indique la carpeta del proyecto o la ruta de su archivo (.ap20 o .ACD); deje vacío "
        "para usar el último de la carpeta de trabajo"
    ) in output


# ================================================================ story 2


def test_story2_scenario1_several_projects_are_listed_and_one_is_chosen(tmp_path: Path) -> None:
    folder = folder_with(tmp_path, "Linea2.ap20", "Linea1.ap20")

    output, tools = console(tmp_path / "work", [READ, str(folder), "2"])

    assert f"Hay 2 proyectos en la carpeta {folder}:" in output
    assert "1. Linea1.ap20 · TIA Portal" in output
    assert "2. Linea2.ap20 · TIA Portal" in output
    assert "¿Cuál abro? Escriba su número (vacío para cancelar)" in output
    assert tools.flow_names("tia") == TIA_READ
    assert tools.calls[0][2]["source_path"] == str(folder / "Linea2.ap20")


def test_story2_scenario2_the_platforms_may_be_mixed(tmp_path: Path) -> None:
    folder = folder_with(tmp_path, "Celda.ap20", "Celda.ACD", "Celda.BAK000.ACD")

    output, tools = console(tmp_path / "work", [READ, str(folder), "1"])

    assert "1. Celda.ACD · Studio 5000" in output
    assert "2. Celda.ap20 · TIA Portal" in output
    assert "BAK" not in output
    assert tools.flow_names("logix") == LOGIX_READ
    assert tools.flow_names("tia") == []
    assert tools.calls[0][2] == {
        "platform": "logix",
        "source_path": str(folder / "Celda.ACD"),
        "work_dir": tools.calls[0][2]["work_dir"],
    }


@pytest.mark.parametrize("answer", ["", "3", "0", "Linea1"])
def test_story2_scenario3_cancelling_the_choice_goes_back_to_the_question(
    tmp_path: Path, answer: str
) -> None:
    folder = folder_with(tmp_path, "Linea1.ap20", "Linea2.ap20")

    output, tools = console(tmp_path / "work", [READ, str(folder), answer, ""])

    assert "No se eligió un proyecto." in output
    assert output.count(ASK) == 2
    assert "vacío para cancelar" in output
    assert "Solicitud cancelada" in output
    assert tools.calls == []


def test_story2_scenario3_after_cancelling_the_file_can_still_be_named(tmp_path: Path) -> None:
    folder = folder_with(tmp_path, "Linea1.ap20", "Linea2.ap20")

    _, tools = console(tmp_path / "work", [READ, str(folder), "", str(folder / "Linea1.ap20")])

    assert tools.calls[0][2]["source_path"] == str(folder / "Linea1.ap20")
