"""TESIS-TASK-C1-AGENTE and TESIS-TASK-C5-AGENTE: the agent against the real servers and, in
``e2e``, the real model.

``platform``: the real MCP servers over stdio (mcp-dominio, mcp-tia, mcp-logix) and the real
engineering software, with a scripted model. ``e2e``: the same with Claude. Both run by hand on
the author's machine:

    dotnet build PlcMcp.slnx
    uv run pytest -m platform agent/tests/test_platform_chain.py -s
    uv run pytest -m e2e agent/tests/test_platform_chain.py -s
"""

import asyncio
import os
import uuid
from datetime import datetime
from pathlib import Path

import pytest

from fakes import FakeModel, FakeUi, block_fixture, edit_fixture, test_case_fixture
from plc_agent import config as agent_config
from plc_agent.c4 import EditFlow
from plc_agent.c5 import BlockTarget, C5Flow
from plc_agent.core import C1Flow, Outcome, Settings
from plc_agent.model import AnthropicModel
from plc_agent.tools import McpToolBox, default_servers

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "eval" / "work" / "platform" / ("agent-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
PROMPTS = {
    "tia": "Siemens, proyecto Mezcladora_01, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva",
    "logix": "Rockwell, proyecto Mezcladora_01, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva",
}


def request(platform: str) -> dict:
    return {
        "platform": platform,
        "project_name": "Mezcladora_01",
        "signals": {"DI": 24, "DO": 10, "AI": 4, "AO": 2},
        "reserve_percent": 20,
    }


def run(platform: str, model: object, folder: str) -> tuple[Outcome, FakeUi]:
    if not os.environ.get("PLC_TIA_CPU_PASSWORD"):
        # A throwaway password for a project only this test uses; it is never written anywhere.
        os.environ["PLC_TIA_CPU_PASSWORD"] = "Tp." + uuid.uuid4().hex[:8] + "Zq7"
    config = agent_config.load_config(ROOT)
    ui = FakeUi()
    settings = Settings(work_dir=WORK / folder, max_iterations=3, color=False)

    async def go() -> Outcome:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            return await C1Flow(model, tools, ui, settings).run(PROMPTS[platform])

    outcome = asyncio.run(go())
    print("\n".join(ui.said))
    return outcome, ui


def check(outcome: Outcome, ui: FakeUi, platform: str) -> None:
    assert outcome.status == "compiled", ui.text
    assert outcome.iterations == 1
    assert outcome.project_path and Path(outcome.project_path).is_file()
    assert outcome.not_created == []
    assert "Compiló en 1 iteración" in ui.text
    assert os.environ["PLC_TIA_CPU_PASSWORD"] not in ui.text
    assert len(outcome.project_model["tags"]) == 29 + 12 + 5 + 3
    assert outcome.project_model["platform"] == platform


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_the_agent_creates_and_compiles_through_the_real_servers(platform: str) -> None:
    model = FakeModel(interpretations=[{"io_request": request(platform), "missing": []}])

    outcome, ui = run(platform, model, f"platform-{platform}")

    check(outcome, ui, platform)


@pytest.mark.e2e
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_e2e_from_the_engineers_text_to_a_compiled_project(platform: str) -> None:
    model = AnthropicModel.from_config(agent_config.load_config(ROOT))

    outcome, ui = run(platform, model, f"e2e-{platform}")

    check(outcome, ui, platform)
    assert outcome.io_request == request(platform)
    print(f"model usage: {model.usage}; cost USD {model.cost_usd:.4f}")


# ---------------------------------------------------------------- TESIS-TASK-C1-S7-1200-PROTECCION


@pytest.mark.platform
def test_platform_an_s7_1200_without_a_cpu_password_is_created_and_compiles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The request that started the task: an S7-1200, and no password TIA Portal accepts."""
    monkeypatch.delenv("PLC_TIA_CPU_PASSWORD", raising=False)
    config = agent_config.load_config(ROOT)
    secrets = {
        key: value
        for key, value in config.get("secrets", {}).items()
        if key != "plc_tia_cpu_password"
    }
    config = {**config, "secrets": secrets}
    io_request = {
        "platform": "tia",
        "project_name": "Proyecto_PLC",
        "controller_family": "s7-1200",
        "signals": {"DI": 10, "DO": 10, "AI": 1, "AO": 2},
        "reserve_percent": 20,
    }
    model = FakeModel(interpretations=[{"io_request": io_request, "missing": []}])
    ui = FakeUi()
    settings = Settings(work_dir=WORK / "platform-s7-1200", max_iterations=3, color=False)

    async def go() -> Outcome:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            return await C1Flow(model, tools, ui, settings).run("un S7-1200")

    outcome = asyncio.run(go())
    print("\n".join(ui.said))

    assert outcome.status == "compiled", ui.text
    assert outcome.iterations == 1
    assert outcome.project_path and Path(outcome.project_path).is_file()
    assert outcome.project_model["controller"]["catalog_ref"] == "6ES7 214-1AG40-0XB0"
    assert len(outcome.project_model["tags"]) == 12 + 12 + 2 + 3
    # The only thing left to the engineer is the protection, which is off by default.
    assert [item["item"] for item in outcome.not_created] == ["protection:cpu"]
    assert "sin protección de la CPU" in ui.text


# ---------------------------------------------------------------- TESIS-TASK-C5-AGENTE

BLOCK_PROMPT = "Crea un bloque de arranque y paro de un motor con retardo de 5 s a la conexión"


class _TwoModels:
    """The request of the project from a script, the block from the model under test."""

    def __init__(self, project: FakeModel, block: object) -> None:
        self._project = project
        self._block = block

    def interpret(self, text: str, previous: dict | None = None) -> dict:
        return self._project.interpret(text, previous)

    def propose_fix(self, io_request: dict, project_model: dict, errors: list) -> dict:
        return self._project.propose_fix(io_request, project_model, errors)

    def generate_block(self, block_request: dict) -> dict:
        return self._block.generate_block(block_request)  # type: ignore[attr-defined]


def run_block(
    platform: str, block_model: object, folder: str, **options: object
) -> tuple[Outcome, FakeUi]:
    """Create the project with C1 and then run C5 on it, in one session of the real servers."""
    if not os.environ.get("PLC_TIA_CPU_PASSWORD"):
        os.environ["PLC_TIA_CPU_PASSWORD"] = "Tp." + uuid.uuid4().hex[:8] + "Zq7"
    config = agent_config.load_config(ROOT)
    ui = FakeUi()
    settings = Settings(work_dir=WORK / folder, max_iterations=5, color=False)
    project = FakeModel(interpretations=[{"io_request": request(platform), "missing": []}])
    model = _TwoModels(project, block_model)

    async def go() -> Outcome:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            created = await C1Flow(model, tools, ui, settings).run(PROMPTS[platform])
            assert created.status == "compiled", ui.text
            target = BlockTarget.from_outcome(created)
            return await C5Flow(model, tools, ui, settings).run(BLOCK_PROMPT, target, **options)

    outcome = asyncio.run(go())
    print("\n".join(ui.said))
    return outcome, ui


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_c5_a_block_is_imported_called_compiled_and_simulated(platform: str) -> None:
    model = FakeModel(blocks=[block_fixture("temporizador")])

    outcome, ui = run_block(
        platform, model, f"platform-c5-{platform}", test=test_case_fixture("temporizador")
    )

    assert outcome.status == "compiled", ui.text
    assert outcome.iterations == 1
    assert outcome.rejections == []
    assert outcome.functional_passed is True
    assert "Arranque <- DI_000" in ui.text
    assert os.environ["PLC_TIA_CPU_PASSWORD"] not in ui.text


@pytest.mark.e2e
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_e2e_c5_scenario5_from_the_engineers_text_to_a_compiled_and_called_block(
    platform: str,
) -> None:
    model = AnthropicModel.from_config(agent_config.load_config(ROOT))

    outcome, ui = run_block(platform, model, f"e2e-c5-{platform}")

    print(f"iterations {outcome.iterations}; rejections: {outcome.rejections}")
    print(f"model usage: {model.usage}; cost USD {model.cost_usd:.4f}")
    assert outcome.status == "compiled", ui.text
    assert outcome.block is not None
    assert "Llamada agregada" in ui.text


# ------------------------------------------------- C2: reading (TESIS-TASK-C2-AGENTE)

# The existing project of each platform (read through a copy) and one block to show.
C2_PROJECTS = {
    "tia": ("PLC_C2_TIA_PROJECT", "CONTROL_BLOCK"),
    "logix": ("PLC_C2_LOGIX_PROJECT", "ON_OFF_AOI"),
}


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_c2_the_console_reads_an_existing_project_through_the_real_servers(
    platform: str,
) -> None:
    """Scenarios 1 to 4 of TESIS-TASK-C2-AGENTE with the real servers and software.

    The reading flow never calls the language model, so this run is also the end-to-end one:
    there is no model answer to wait for.
    """
    from plc_agent.console import app

    variable, block = C2_PROJECTS[platform]
    source = os.environ.get(variable, "")
    if not Path(source).is_file():
        pytest.skip(f"{variable} does not point to a project")
    before = Path(source).stat().st_mtime_ns
    config = agent_config.load_config(ROOT)
    settings = Settings(work_dir=WORK / f"c2-{platform}", max_iterations=3, color=False)
    pending = [f"¿Qué tiene el proyecto {source}?", f"Muéstrame la lógica de {block}", "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        line = pending.pop(0)
        printed.append(prompt + line)
        return line

    model = FakeModel()

    async def go() -> None:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            await app.run_console(model, tools, settings, read=read, write=printed.append)

    asyncio.run(go())
    text = "\n".join(printed)
    print(text)

    assert "Trabajo sobre una copia del proyecto" in text
    assert "Controlador " in text
    assert f"Lógica de {'FB' if platform == 'tia' else 'AOI'} {block}" in text
    assert ("Red 1" if platform == "tia" else "Escalón 0") in text
    assert "[error]" not in text
    assert model.interpret_calls == [] and model.block_calls == []
    assert Path(source).stat().st_mtime_ns == before


# ------------------------------------------------- the folder (TESIS-TASK-ABRIR-CARPETA)


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_the_console_opens_a_project_from_its_folder(platform: str) -> None:
    """Story 1, scenarios 1 and 2, with the real servers: the engineer names only the folder.

    The folder is the one of the project of ``PLC_C2_*_PROJECT``; it must hold that project
    alone (the backups of Studio 5000 do not count). The original is not changed.
    """
    import hashlib

    from plc_agent import projects
    from plc_agent.console import app

    variable, _ = C2_PROJECTS[platform]
    source = Path(os.environ.get(variable, ""))
    if not source.is_file():
        pytest.skip(f"{variable} does not point to a project")
    folder = source.parent
    print(f"folder: {sorted(entry.name for entry in folder.iterdir())}")
    assert projects.find_projects(folder) == [(platform, str(source))]
    before = (source.stat().st_mtime_ns, hashlib.sha256(source.read_bytes()).hexdigest())
    config = agent_config.load_config(ROOT)
    settings = Settings(work_dir=WORK / f"dir-{platform}", max_iterations=3, color=False)
    pending = ["¿Qué tiene el proyecto?", str(folder), "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        line = pending.pop(0)
        printed.append(prompt + line)
        return line

    model = FakeModel()

    async def go() -> None:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            await app.run_console(model, tools, settings, read=read, write=printed.append)

    asyncio.run(go())
    text = "\n".join(printed)
    print(text)

    assert f"Proyecto encontrado en la carpeta: {source}" in text
    assert "Trabajo sobre una copia del proyecto" in text
    assert "Controlador " in text
    assert "[error]" not in text
    after = (source.stat().st_mtime_ns, hashlib.sha256(source.read_bytes()).hexdigest())
    assert after == before
    print(f"original unchanged: sha256 {after[1]}, mtime_ns {after[0]}")


# ------------------------------------------------- C4: editing (TESIS-TASK-C4-EDITAR-BLOQUE)

EDIT_PROMPT = "En Motor_Retardo, el retardo debe ser de 8 segundos"
# The behaviour after the edit: the motor starts 8 s after the start button, not 5 s.
EDIT_TEST = {
    "scan_ms": 10,
    "steps": [
        {"advance_ms": 100, "inputs": {"Arranque": True}, "expected": {"Motor": False}},
        {"advance_ms": 7800, "inputs": {"Arranque": False}, "expected": {"Motor": False}},
        {"advance_ms": 200, "inputs": {}, "expected": {"Motor": True}},
        {"advance_ms": 100, "inputs": {"Paro": True}, "expected": {"Motor": False}},
    ],
}


def _fingerprint(project: str) -> dict[str, tuple[int, int]]:
    """Size and date of every file of a project: of the .ACD, or of the folder of the .ap20."""
    path = Path(project)
    files = [path] if path.suffix.lower() == ".acd" else sorted(path.parent.rglob("*"))
    return {
        str(item): (item.stat().st_size, item.stat().st_mtime_ns)
        for item in files
        if item.is_file()
    }


def run_edit(platform: str, edit_model: object, folder: str) -> tuple[Outcome, FakeUi, dict]:
    """A project with a called block is created and closed; then it is edited as an existing
    project of the engineer: on a copy, in another session of the real servers."""
    if not os.environ.get("PLC_TIA_CPU_PASSWORD"):
        os.environ["PLC_TIA_CPU_PASSWORD"] = "Tp." + uuid.uuid4().hex[:8] + "Zq7"
    config = agent_config.load_config(ROOT)
    ui = FakeUi()
    settings = Settings(work_dir=WORK / folder, max_iterations=5, color=False)
    project = FakeModel(
        interpretations=[{"io_request": request(platform), "missing": []}],
        blocks=[block_fixture("temporizador")],
    )

    async def create() -> str:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            created = await C1Flow(project, tools, ui, settings).run(PROMPTS[platform])
            assert created.status == "compiled", ui.text
            target = BlockTarget.from_outcome(created)
            called = await C5Flow(project, tools, ui, settings).run(BLOCK_PROMPT, target)
            assert called.status == "compiled", ui.text
            return created.project_path or ""

    source = asyncio.run(create())
    before = _fingerprint(source)
    program = "Main" if platform == "tia" else "MainRoutine"
    facts: dict = {"source": source}

    async def edit() -> Outcome:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            opened = await tools.call(
                platform,
                "open_project_copy",
                {
                    "platform": platform,
                    "source_path": source,
                    "work_dir": str(WORK / folder / "copia"),
                },
            )
            assert opened["opened"], opened
            copy_path = opened["project_path"]
            where = {"platform": platform, "project_path": copy_path}
            compiled: set[str] = set()
            if platform == "tia":
                await tools.call(platform, "compile_project", {"project_path": copy_path})
                compiled.add(copy_path)
            facts["blocks_before"] = (await tools.call(platform, "list_blocks", where))["blocks"]
            facts["program_before"] = await tools.call(
                platform, "export_block", {**where, "block_name": program}
            )
            target = BlockTarget(platform=platform, project_path=copy_path, existing=True)
            outcome = await EditFlow(edit_model, tools, ui, settings, compiled).run(
                EDIT_PROMPT, target, test=EDIT_TEST
            )
            facts["blocks_after"] = (await tools.call(platform, "list_blocks", where))["blocks"]
            facts["program_after"] = await tools.call(
                platform, "export_block", {**where, "block_name": program}
            )
            facts["block_after"] = await tools.call(
                platform, "export_block", {**where, "block_name": "Motor_Retardo"}
            )
            return outcome

    outcome = asyncio.run(edit())
    facts["original_untouched"] = _fingerprint(source) == before
    print("\n".join(ui.said))
    return outcome, ui, facts


def check_edit(outcome: Outcome, ui: FakeUi, facts: dict) -> None:
    assert outcome.status == "compiled", ui.text
    assert outcome.edit is not None and outcome.edit["changed"] == [2]
    assert outcome.edit["added"] == [] and outcome.edit["removed"] == []
    assert outcome.functional_passed is True
    assert "Edición aplicada" in ui.text

    # Scenario 6: nothing else changed, and the engineer's project was never touched.
    # The same blocks; TIA Portal lists the reimported block after the others (measured).
    def by_name(blocks: list) -> list:
        return sorted(blocks, key=lambda item: item["name"])

    assert by_name(facts["blocks_after"]) == by_name(facts["blocks_before"])
    assert facts["program_after"]["networks"] == facts["program_before"]["networks"]
    assert facts["original_untouched"] is True
    networks = facts["block_after"]["block"]["networks"]
    assert networks[1]["outputs"][0]["preset_ms"] == 8000
    assert networks[0] == block_fixture("temporizador")["networks"][0]
    assert networks[2] == block_fixture("temporizador")["networks"][2]
    assert os.environ["PLC_TIA_CPU_PASSWORD"] not in ui.text


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_c4_a_called_block_of_an_existing_project_is_edited_on_a_copy(
    platform: str,
) -> None:
    # Scenario 2 on the way: the first proposal also rewrites a network it does not declare.
    collateral = edit_fixture("cambiar_preajuste")
    collateral["block"]["networks"][2]["conditions"].append(
        {"instruction": "NC", "operand": "Paro"}
    )
    model = FakeModel(edits=[collateral, edit_fixture("cambiar_preajuste")])

    outcome, ui, facts = run_edit(platform, model, f"platform-c4-{platform}")

    check_edit(outcome, ui, facts)
    assert outcome.iterations == 2
    assert [item["source"] for item in outcome.rejections] == ["collateral"]


@pytest.mark.e2e
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_e2e_c4_from_the_engineers_text_to_an_edited_block_without_collateral_changes(
    platform: str,
) -> None:
    model = AnthropicModel.from_config(agent_config.load_config(ROOT))

    outcome, ui, facts = run_edit(platform, model, f"e2e-c4-{platform}")

    print(f"iterations {outcome.iterations}; rejections: {outcome.rejections}")
    print(f"edit: {outcome.edit}")
    print(f"model usage: {model.usage}; cost USD {model.cost_usd:.4f}")
    check_edit(outcome, ui, facts)


# ------------------------------------------------- C4, one network (TESIS-TASK-C4-EDITAR-RED)

PROGRAM = {"tia": ("Main", 1), "logix": ("MainRoutine", 0)}


def _tag_logic(contact: str, instruction: str = "NO") -> dict:
    return {
        "title": "Permiso",
        "conditions": [{"instruction": instruction, "operand": contact}],
        "outputs": [{"instruction": "COIL", "operand": "DO_001"}],
    }


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_c4_one_network_of_the_program_is_edited_and_the_call_stays_as_it_was(
    platform: str,
) -> None:
    """Scenarios 1, 2 and 3 of TESIS-TASK-C4-EDITAR-RED with the real servers and software."""
    if not os.environ.get("PLC_TIA_CPU_PASSWORD"):
        os.environ["PLC_TIA_CPU_PASSWORD"] = "Tp." + uuid.uuid4().hex[:8] + "Zq7"
    config = agent_config.load_config(ROOT)
    ui = FakeUi()
    settings = Settings(
        work_dir=WORK / f"platform-c4-red-{platform}", max_iterations=5, color=False
    )
    program, first = PROGRAM[platform]
    term = "la red" if platform == "tia" else "el escalón"
    project = FakeModel(
        interpretations=[{"io_request": request(platform), "missing": []}],
        blocks=[block_fixture("temporizador")],
    )
    # The first proposal uses a tag the project does not have (scenario 3); the second is right.
    edits = FakeModel(
        network_edits=[
            {
                "possible": True,
                "explanation": "Con paro.",
                "network": _tag_logic("Emergencia", "NC"),
            },
            {"possible": True, "explanation": "Con paro.", "network": _tag_logic("DI_003", "NC")},
        ]
    )
    facts: dict = {}

    async def go() -> Outcome:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            created = await C1Flow(project, tools, ui, settings).run(PROMPTS[platform])
            assert created.status == "compiled", ui.text
            target = BlockTarget.from_outcome(created)
            called = await C5Flow(project, tools, ui, settings).run(BLOCK_PROMPT, target)
            assert called.status == "compiled", ui.text
            where = {"platform": platform, "project_path": target.project_path}
            # The program has a network without logic and the call: the first one gets logic.
            prepared = await tools.call(
                platform,
                "replace_network",
                {**where, "block_name": program, "index": first, "network": _tag_logic("DI_002")},
            )
            assert prepared["replaced"], prepared
            compiled = await tools.call(
                platform, "compile_project", {"project_path": where["project_path"]}
            )
            assert compiled["success"], compiled
            facts["before"] = await tools.call(
                platform, "export_block", {**where, "block_name": program}
            )

            refused = await EditFlow(edits, tools, ui, settings).run(
                f"Cambia {term} {first + 1} de {program}", target
            )
            facts["refused"] = (refused.status, len(edits.network_calls))

            outcome = await EditFlow(edits, tools, ui, settings).run(
                f"En {program}, {term} {first} debe usar el paro DI_003 negado", target
            )
            facts["after"] = await tools.call(
                platform, "export_block", {**where, "block_name": program}
            )
            return outcome

    outcome = asyncio.run(go())
    print("\n".join(ui.said))

    # Scenario 2: the call is outside the model; the model was not asked.
    assert facts["refused"] == ("not_editable", 0)
    # Scenario 3 and then scenario 1.
    assert outcome.status == "compiled", ui.text
    assert outcome.iterations == 2
    assert [item["source"] for item in outcome.rejections] == ["verifier"]
    before, after = facts["before"]["networks"], facts["after"]["networks"]
    assert [item["status"] for item in before] == ["converted", "unsupported"]
    assert after[0]["network"] == _tag_logic("DI_003", "NC")
    assert after[1] == before[1]
    assert "Edición aplicada en 2 iteraciones" in ui.text
    assert os.environ["PLC_TIA_CPU_PASSWORD"] not in ui.text


# ------------------------------------- the release of the project (TESIS-TASK-CONSOLA-CONVERSACION)


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_the_console_releases_the_project_after_each_request(platform: str) -> None:
    """A new project and then its reading, through the console and the real servers.

    Each request ends with ``close_project``; the second one opens the project again and reads
    it. The model is scripted: this run measures the servers, not the routing.
    """
    from plc_agent.console import app, theme

    config = agent_config.load_config(ROOT)
    settings = Settings(work_dir=WORK / f"release-{platform}", max_iterations=3, color=False)
    pending = [PROMPTS[platform], "s", "s", "¿Qué tiene el proyecto?", "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        line = pending.pop(0)
        printed.append(prompt + line)
        return line

    model = FakeModel(interpretations=[{"io_request": request(platform), "missing": []}])

    async def go() -> None:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            await app.run_console(model, tools, settings, read=read, write=printed.append)

    asyncio.run(go())
    text = "\n".join(printed)
    print(text)

    released = [line for line in printed if "ya puede abrirlo" in line]
    assert len(released) == 2
    assert all(theme.PLATFORM_NAMES[platform] in line for line in released)
    assert "Compiló en 1 iteración" in text
    assert "Controlador " in text
    assert "[error]" not in text


# ------------------------------------- the memory of the project (TESIS-TASK-MEMORIA-PROYECTO)


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_the_project_opens_compiles_and_saves_with_its_memory_file(platform: str) -> None:
    """Story 1: the engineering software works with a file of the agent in the project folder.

    A new project (the memory file is written next to it), its reading (the project is opened
    again with the file present), a new block (imported and compiled twice with the file
    present) and a second session that opens the same project in place, without a copy, and
    finds its memory. Every request ends with ``close_project``, which saves the project. The
    model is scripted: this run measures the software and the servers.
    """
    import json

    from plc_agent import memory
    from plc_agent.console import app

    config = agent_config.load_config(ROOT)
    settings = Settings(work_dir=WORK / f"memory-{platform}", max_iterations=3, color=False)
    block_request = "Crea un bloque de arranque y paro de un motor con retardo de 5 s"

    def session(lines: list[str]) -> str:
        pending = [*lines, "salir"]
        printed: list[str] = []

        def read(prompt: str) -> str:
            line = pending.pop(0)
            printed.append(prompt + line)
            return line

        model = FakeModel(interpretations=[{"io_request": request(platform), "missing": []}])

        async def go() -> None:
            async with McpToolBox(default_servers(config, ROOT)) as tools:
                await app.run_console(model, tools, settings, read=read, write=printed.append)

        asyncio.run(go())
        text = "\n".join(printed)
        print(text)
        return text

    first = session([PROMPTS[platform], "s", "s", "¿Qué tiene el proyecto?", block_request, "s"])

    assert "[error]" not in first
    assert "Memoria del proyecto creada" in first
    assert first.count("Compiló en 1 iteración") == 2
    assert "Controlador " in first
    (file,) = settings.work_dir.rglob("*" + memory.FILE_SUFFIX)
    kept = json.loads(file.read_text(encoding="utf-8"))
    project = Path(kept["project"]["path"])
    assert project.is_file() and file.parent == project.parent
    assert [item["result"] for item in kept["exchanges"]] == ["compiled", "shown", "compiled"]
    assert [block["name"] for block in kept["blocks"]] == ["Motor_Retardo"]

    second = session([f"¿Qué tiene el proyecto {project}?"])

    assert "[error]" not in second
    assert "sin copia" in second
    assert "Memoria del proyecto cargada" in second
    assert "Motor_Retardo" in second
    assert "Trabajo sobre una copia" not in second
    again = json.loads(file.read_text(encoding="utf-8"))
    assert len(again["exchanges"]) == 4
    assert list(settings.work_dir.rglob("*" + memory.FILE_SUFFIX)) == [file]


# ------------------------------------- calling an existing block (TESIS-TASK-C5-LLAMAR-EXISTENTE)

CALL_PROMPT = (
    "ahora integra el arranque estrella triángulo de dos motores, "
    "uno de soda caustica y otro de ácido"
)


@pytest.mark.platform
@pytest.mark.parametrize("platform", ["logix", "tia"])
def test_platform_an_existing_block_is_called_once_per_equipment_with_free_signals(
    platform: str,
) -> None:
    """Stories 1 and 2 with the real servers, on a project the agent creates.

    C1 creates the project and C5 a block with its call. Then the text ``export_block`` returns
    for the main block must hold the operands of that call (the way a memory from before 0.32.0
    learns which signals are in use), and a request for two pieces of equipment adds one call,
    wired to other signals, and the project compiles.
    """
    from plc_agent import calls
    from plc_agent.c5 import MAIN_TARGET

    if not os.environ.get("PLC_TIA_CPU_PASSWORD"):
        os.environ["PLC_TIA_CPU_PASSWORD"] = "Tp." + uuid.uuid4().hex[:8] + "Zq7"
    config = agent_config.load_config(ROOT)
    ui = FakeUi()
    settings = Settings(work_dir=WORK / f"platform-call-{platform}", max_iterations=3, color=False)
    project = FakeModel(interpretations=[{"io_request": request(platform), "missing": []}])
    model = _TwoModels(project, FakeModel(blocks=[block_fixture("temporizador")]))
    main = MAIN_TARGET[platform]

    async def go() -> tuple[calls.CallOutcome, list[dict], list[dict], dict]:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            created = await C1Flow(model, tools, ui, settings).run(PROMPTS[platform])
            assert created.status == "compiled", ui.text
            target = BlockTarget.from_outcome(created)
            where = {"platform": platform, "project_path": target.project_path}
            flow = C5Flow(model, tools, ui, settings)
            placed = await flow.run(BLOCK_PROMPT, target)
            assert placed.status == "compiled" and flow.call is not None, ui.text
            known = [*target.input_tags, *target.output_tags]

            exported = await tools.call(platform, "export_block", {**where, "block_name": main})
            for network in exported.get("networks", []):
                print(f"{main} {network['index']} {network['status']}:")
                print(network.get("source", "")[:1500])
            before = calls.deduce_calls(exported, main, ["Motor_Retardo"], known)

            target.used_tags = [argument["operand"] for argument in flow.call["arguments"]]
            outcome = await calls.CallFlow(tools, ui, settings).run(
                CALL_PROMPT, target, "Motor_Retardo", ("soda cáustica", "ácido"), [flow.call]
            )
            exported = await tools.call(platform, "export_block", {**where, "block_name": main})
            after = calls.deduce_calls(exported, main, ["Motor_Retardo"], known)
            return outcome, before, after, flow.call

    outcome, before, after, first = asyncio.run(go())
    print("\n".join(ui.said))
    print(f"deduced before: {before}")
    print(f"deduced after: {after}")

    first_operands = [argument["operand"] for argument in first["arguments"]]
    assert first_operands == ["DI_000", "DI_001", "DO_000"]
    # The text of the main block holds the operands of the call (risk «Memorias anteriores»).
    assert len(before) == 1 and before[0]["block"] == "Motor_Retardo"
    assert [argument["operand"] for argument in before[0]["arguments"]] == first_operands
    assert outcome.status == "compiled", ui.text
    assert len(outcome.calls) == 1 and outcome.calls[0]["instance"] == "Motor_Acido"
    added_operands = [argument["operand"] for argument in outcome.calls[0]["arguments"]]
    assert added_operands == ["DI_002", "DI_003", "DO_001"]
    assert len(after) == 2
    assert [argument["operand"] for argument in after[1]["arguments"]] == added_operands
    assert "[error]" not in ui.text


@pytest.mark.platform
def test_platform_the_request_of_the_log_on_a_copy_of_the_project_of_the_engineer() -> None:
    """The case of the log with TIA Portal, on a copy of the project it happened in.

    ``PLC_CALL_TIA_PROJECT`` is the ``.ap20`` the console left in its work folder, with its
    memory from before 0.32.0 (no ``calls``) and one call in ``Main``. Its folder is copied to
    a work folder of this test, the console opens the copy in place and the original is not
    changed. The model is replaced: the routing of the sentence is the ``e2e`` test.
    """
    import hashlib
    import json
    import shutil

    from plc_agent import memory
    from plc_agent.console import app

    source = Path(os.environ.get("PLC_CALL_TIA_PROJECT", ""))
    if not source.is_file():
        pytest.skip("PLC_CALL_TIA_PROJECT does not point to a project")
    before = (source.stat().st_mtime_ns, hashlib.sha256(source.read_bytes()).hexdigest())
    work = WORK / "call-log"
    copy = work / "20261127-000000-01" / "iter-1" / source.parent.name
    shutil.copytree(source.parent, copy)
    project = copy / source.name
    kept_before = json.loads(memory.memory_file(project).read_text(encoding="utf-8"))
    assert "calls" not in kept_before
    block = kept_before["blocks"][0]["name"]
    config = agent_config.load_config(ROOT)
    settings = Settings(work_dir=work, max_iterations=3, color=False)
    pending = [CALL_PROMPT, str(project), "s", "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        line = pending.pop(0)
        printed.append(prompt + line)
        return line

    route = {
        "intent": "call_block",
        "answer": "",
        "block": block,
        "equipment": ["soda cáustica", "ácido"],
    }
    model = FakeModel(routes=[route])

    async def go() -> None:
        async with McpToolBox(default_servers(config, ROOT)) as tools:
            await app.run_console(model, tools, settings, read=read, write=printed.append)

    asyncio.run(go())
    text = "\n".join(printed)
    print(text)
    kept = json.loads(memory.memory_file(project).read_text(encoding="utf-8"))
    print(json.dumps(kept["calls"], ensure_ascii=False, indent=1))

    assert "Señales que ya usa Main, leídas del proyecto: DI_000" in text
    assert len(kept["calls"]) == 2 and kept["calls"][0]["deduced"] is True
    used = [argument["operand"] for argument in kept["calls"][0]["arguments"]]
    added = [argument["operand"] for argument in kept["calls"][1]["arguments"]]
    assert used and added and not set(used) & set(added)
    assert "Acido" in kept["calls"][1]["instance"]
    assert kept["exchanges"][-1]["intent"] == "call_block"
    assert kept["exchanges"][-1]["result"] == "compiled", text
    after = (source.stat().st_mtime_ns, hashlib.sha256(source.read_bytes()).hexdigest())
    assert after == before
    print(f"original unchanged: sha256 {after[1]}, mtime_ns {after[0]}")
