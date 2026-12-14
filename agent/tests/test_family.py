"""TESIS-TASK-C1-S7-1200-PROTECCION: the agent keeps the controller family the engineer names.

The model reads the family from the text, the engineer confirms it with the rest of the request
and the domain rules choose the hardware of that family. A family that is not available ends the
run with the reason; it is never swapped for another one in silence.
"""

import asyncio
import copy
from pathlib import Path

from fakes import REQUEST, FakeModel, FakeTools, FakeUi
from plc_agent import model as agent_model
from plc_agent.core import C1Flow, Outcome, Settings

S7_1200 = {
    "platform": "tia",
    "project_name": "Proyecto_PLC",
    "controller_family": "s7-1200",
    "signals": {"DI": 10, "DO": 10, "AI": 1, "AO": 2},
    "reserve_percent": 20,
}
CPU_1200 = "6ES7 214-1AG40-0XB0"


def run(tmp_path: Path, request: dict) -> tuple[Outcome, FakeTools, FakeUi]:
    model = FakeModel(interpretations=[{"io_request": copy.deepcopy(request), "missing": []}])
    tools, ui = FakeTools(), FakeUi()
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    outcome = asyncio.run(C1Flow(model, tools, ui, settings).run("un proyecto"))
    return outcome, tools, ui


# ---------------------------------------------------------------- scenario 1: the family asked


def test_scenario1_the_engineer_confirms_the_family_that_was_understood(tmp_path: Path) -> None:
    _, _, ui = run(tmp_path, S7_1200)

    assert "TIA Portal" in ui.said[0]
    assert "S7-1200" in ui.said[0]
    assert ui.questions[0] == "¿Es correcto?"


def test_scenario1_the_project_is_created_with_the_cpu_of_the_family(tmp_path: Path) -> None:
    outcome, tools, ui = run(tmp_path, S7_1200)

    assert outcome.status == "compiled"
    assert any(CPU_1200 in line for line in ui.said)
    server, tool, arguments = tools.platform_calls[0]
    assert (server, tool) == ("tia", "create_project")
    assert arguments["project_model"]["controller"]["catalog_ref"] == CPU_1200
    assert outcome.io_request is not None
    assert outcome.io_request["controller_family"] == "s7-1200"


# ---------------------------------------------------------------- scenario 2: no family


def test_scenario2_without_a_family_the_summary_names_none(tmp_path: Path) -> None:
    outcome, tools, ui = run(tmp_path, REQUEST)

    assert outcome.status == "compiled"
    assert "Studio 5000;" in ui.said[0]
    assert "ControlLogix" not in ui.said[0]
    assert tools.platform_calls[0][2]["project_model"]["controller"]["catalog_ref"] == "1756-L85E"


# ---------------------------------------------------------------- scenario 3: not available


def test_scenario3_a_family_the_platform_does_not_have_ends_the_run_with_the_reason(
    tmp_path: Path,
) -> None:
    outcome, tools, ui = run(tmp_path, {**S7_1200, "platform": "logix"})

    assert outcome.status == "unsupported"
    assert "S7-1200" in ui.text
    assert "No se puede proponer un equipo" in ui.text
    assert tools.platform_calls == []


# ---------------------------------------------------------------- what the model is asked


def test_the_model_is_told_how_to_read_the_family() -> None:
    instructions = agent_model.INTERPRET_SYSTEM

    assert "controller_family" in instructions
    for family in ("s7-1200", "s7-1500", "controllogix"):
        assert family in instructions


def test_the_format_given_to_the_model_offers_the_family_as_an_optional_field() -> None:
    request = agent_model._interpret_format()["properties"]["io_request"]

    assert request["properties"]["controller_family"]["enum"] == [
        "s7-1500",
        "s7-1200",
        "controllogix",
    ]
    assert "controller_family" not in request["required"]
