"""TESIS-TASK-C1-AGENTE: the C1 flow and its correction loop, with a fake model and fake servers."""

import asyncio
import copy
from pathlib import Path

import pytest

from fakes import HARDWARE_ERROR, PROTECTION_ERROR, REQUEST, FakeModel, FakeTools, FakeUi
from plc_agent.core import C1Flow, Outcome, Settings


def run(
    tmp_path: Path,
    model: FakeModel | None = None,
    tools: FakeTools | None = None,
    ui: FakeUi | None = None,
    max_iterations: int = 5,
    text: str = "Rockwell, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva",
) -> tuple[Outcome, FakeModel, FakeTools, FakeUi]:
    model = model or FakeModel()
    tools = tools or FakeTools()
    ui = ui or FakeUi()
    settings = Settings(work_dir=tmp_path, max_iterations=max_iterations, color=False)
    outcome = asyncio.run(C1Flow(model, tools, ui, settings).run(text))
    return outcome, model, tools, ui


# ---------------------------------------------------------------- scenario 1


def test_scenario1_given_a_valid_request_and_a_first_time_compile_then_one_iteration(
    tmp_path: Path,
) -> None:
    outcome, model, tools, ui = run(tmp_path)

    assert outcome.status == "compiled"
    assert outcome.iterations == 1
    assert outcome.project_path and outcome.project_path in ui.text
    assert "Compiló en 1 iteración" in ui.text
    assert tools.names() == [
        "recommend_hardware",
        "build_project_model",
        "create_project",
        "compile_project",
    ]
    assert model.fix_calls == []


def test_the_engineer_sees_what_was_understood_and_the_hardware_before_anything_is_created(
    tmp_path: Path,
) -> None:
    _, _, _, ui = run(tmp_path)

    assert "Mezcladora_01" in ui.said[0]
    assert "Studio 5000" in ui.said[0]
    assert "24 DI" in ui.said[0] and "20 %" in ui.said[0]
    assert ui.questions == ["¿Es correcto?", "¿Acepta este hardware?"]
    assert any("1756-IB16D" in line for line in ui.said)


def test_the_platform_server_receives_the_model_built_by_the_domain_rules(tmp_path: Path) -> None:
    _, _, tools, _ = run(tmp_path)

    server, tool, arguments = tools.platform_calls[0]
    assert (server, tool) == ("logix", "create_project")
    assert len([t for t in arguments["project_model"]["tags"] if t["kind"] == "DI"]) == 29
    assert Path(arguments["work_dir"]).is_relative_to(tmp_path)


# ---------------------------------------------------------------- scenario 2


def test_scenario2_given_the_compiler_always_fails_when_the_limit_is_reached_then_it_says_so(
    tmp_path: Path,
) -> None:
    tools = FakeTools(compile_results=[[HARDWARE_ERROR]])

    outcome, model, tools, ui = run(tmp_path, tools=tools)

    assert outcome.status == "not_compiled"
    assert outcome.iterations == 5
    assert "Iteración 5/5: 1 error" in ui.text
    assert "Iteración 6/5" not in ui.text
    assert "No compiló" in ui.text
    last = ui.said[-1]
    assert last.startswith(
        "[error] Studio 5000 · Hardware · El perfil del módulo no está instalado"
    )
    assert "RxIOCsE_PROFILE_NOT_FOUND" in last
    assert tools.names("logix").count("create_project") == 5
    assert len(model.fix_calls) == 4  # no correction is asked for after the last attempt


def test_every_attempt_creates_the_project_in_its_own_folder(tmp_path: Path) -> None:
    tools = FakeTools(compile_results=[[HARDWARE_ERROR]])

    run(tmp_path, tools=tools, max_iterations=3)

    folders = [call[2]["work_dir"] for call in tools.platform_calls if call[1] == "create_project"]
    assert len(set(folders)) == 3


def test_it_compiles_after_k_iterations(tmp_path: Path) -> None:
    tools = FakeTools(compile_results=[[HARDWARE_ERROR], [HARDWARE_ERROR], []])

    outcome, model, _, ui = run(tmp_path, tools=tools)

    assert outcome.status == "compiled"
    assert outcome.iterations == 3
    assert "Iteración 1/5: 1 error" in ui.text
    assert "Iteración 2/5: 1 error" in ui.text
    assert "Compiló en 3 iteraciones" in ui.text
    assert len(model.fix_calls) == 2
    assert outcome.io_request["signals"]["DI"] == REQUEST["signals"]["DI"] + 2


def test_configuration_a_is_a_single_attempt_without_correction(tmp_path: Path) -> None:
    tools = FakeTools(compile_results=[[HARDWARE_ERROR]])

    outcome, model, tools, ui = run(tmp_path, tools=tools, max_iterations=1)

    assert outcome.status == "not_compiled"
    assert "Iteración 1/1: 1 error" in ui.text
    assert model.fix_calls == []
    assert tools.names("logix").count("create_project") == 1


def test_errors_of_create_project_enter_the_loop_like_compiler_errors(tmp_path: Path) -> None:
    tools = FakeTools(create_errors=[HARDWARE_ERROR])

    outcome, _, tools, ui = run(tmp_path, tools=tools, max_iterations=2)

    assert outcome.status == "not_compiled"
    assert "compile_project" not in tools.names()
    assert "Iteración 2/2: 1 error" in ui.text


# ---------------------------------------------------------------- corrections are verified


def test_a_correction_that_breaks_the_assignment_is_rejected_by_the_verifier(
    tmp_path: Path,
) -> None:
    def broken(_request: dict, project_model: dict) -> dict:
        changed = copy.deepcopy(project_model)
        changed["tags"][0]["channel"] = 31
        return {"action": "change_model", "explanation": "Mover el tag.", "project_model": changed}

    tools = FakeTools(compile_results=[[HARDWARE_ERROR], []])
    model = FakeModel()
    model.propose_fix = lambda request, project_model, errors: broken(request, project_model)  # type: ignore[method-assign]

    outcome, _, tools, ui = run(tmp_path, model=model, tools=tools)

    assert "no pasó la verificación" in ui.text
    assert "verify_project_model" in tools.names("dominio")
    # The rejected model is not sent to the platform: the second attempt uses the verified one.
    second = [call for call in tools.platform_calls if call[1] == "create_project"][1]
    assert second[2]["project_model"]["tags"][0]["channel"] == 0
    assert outcome.status == "compiled"


def test_a_verified_change_of_the_model_is_used(tmp_path: Path) -> None:
    def renamed(_request: dict, project_model: dict) -> dict:
        changed = copy.deepcopy(project_model)
        changed["tags"][0]["name"] = "Arranque"
        return {"action": "change_model", "explanation": "Renombrar.", "project_model": changed}

    tools = FakeTools(compile_results=[[HARDWARE_ERROR], []])
    model = FakeModel()
    model.propose_fix = lambda request, project_model, errors: renamed(request, project_model)  # type: ignore[method-assign]

    outcome, _, tools, ui = run(tmp_path, model=model, tools=tools)

    assert outcome.project_model["tags"][0]["name"] == "Arranque"
    assert "Corrección propuesta: Renombrar." in ui.text


def test_when_the_model_gives_up_the_loop_stops_and_says_it_did_not_compile(tmp_path: Path) -> None:
    tools = FakeTools(compile_results=[[HARDWARE_ERROR]])
    model = FakeModel(fixes=[{"action": "give_up", "explanation": "No hay cambio posible."}])

    outcome, _, tools, ui = run(tmp_path, model=model, tools=tools)

    assert outcome.status == "not_compiled"
    assert outcome.iterations == 1
    assert "No hay cambio posible." in ui.text
    assert "No compiló" in ui.text


def test_errors_only_the_engineer_can_fix_stop_the_loop_without_asking_the_model(
    tmp_path: Path,
) -> None:
    request = {**REQUEST, "platform": "tia"}
    tools = FakeTools(
        compile_results=[[PROTECTION_ERROR]],
        not_created=[
            {"item": "protection:cpu", "manual_instruction": "Defina PLC_TIA_CPU_PASSWORD."}
        ],
    )
    model = FakeModel(interpretations=[{"io_request": request, "missing": []}])

    outcome, model, _, ui = run(tmp_path, model=model, tools=tools)

    assert outcome.status == "needs_engineer"
    assert outcome.iterations == 1
    assert model.fix_calls == []
    assert "requiere una acción del ingeniero" in ui.text
    assert "[error] TIA Portal · Protección · Falta la contraseña de acceso total" in ui.text
    assert "Defina PLC_TIA_CPU_PASSWORD." in ui.text


def test_what_the_platform_did_not_create_is_shown_as_a_manual_instruction(tmp_path: Path) -> None:
    tools = FakeTools(
        not_created=[{"item": "module:5:1756-IB99X", "manual_instruction": "Agréguelo a mano."}]
    )

    outcome, _, _, ui = run(tmp_path, tools=tools)

    assert outcome.status == "compiled"
    assert "module:5:1756-IB99X: Agréguelo a mano." in ui.text


# ---------------------------------------------------------------- scenario 3


def test_scenario3_given_does_not_fit_then_it_reports_the_slots_and_creates_nothing(
    tmp_path: Path,
) -> None:
    request = {
        **REQUEST,
        "signals": {"DI": 16 * 17, "DO": 0, "AI": 0, "AO": 0},
        "reserve_percent": 0,
    }
    model = FakeModel(interpretations=[{"io_request": request, "missing": []}])

    outcome, _, tools, ui = run(tmp_path, model=model)

    assert outcome.status == "does_not_fit"
    assert (outcome.slots_required, outcome.slots_available) == (17, 16)
    assert "17" in ui.said[-1] and "16" in ui.said[-1]
    assert tools.platform_calls == []
    assert tools.names() == ["recommend_hardware"]


# ---------------------------------------------------------------- scenario 4


def test_scenario4_given_the_engineer_says_no_then_it_asks_for_the_correction_and_calls_no_tool(
    tmp_path: Path,
) -> None:
    ui = FakeUi(confirms=[False], answers=[""])

    outcome, _, tools, ui = run(tmp_path, ui=ui)

    assert outcome.status == "cancelled"
    assert tools.calls == []
    assert ui.questions[0] == "¿Es correcto?"
    assert "corregir" in ui.questions[1]
    assert "No se creó nada" in ui.text


def test_the_correction_of_the_engineer_goes_back_to_the_model_with_the_previous_request(
    tmp_path: Path,
) -> None:
    corrected = {**REQUEST, "signals": {**REQUEST["signals"], "DI": 30}}
    model = FakeModel(
        interpretations=[
            {"io_request": REQUEST, "missing": []},
            {"io_request": corrected, "missing": []},
        ]
    )
    ui = FakeUi(confirms=[False, True, True], answers=["son 30 DI"])

    outcome, model, _, ui = run(tmp_path, model=model, ui=ui)

    assert model.interpret_calls[1] == ("son 30 DI", REQUEST)
    assert outcome.io_request["signals"]["DI"] == 30
    assert outcome.status == "compiled"


def test_rejecting_the_hardware_cancels_before_any_platform_call(tmp_path: Path) -> None:
    ui = FakeUi(confirms=[True, False])

    outcome, _, tools, _ = run(tmp_path, ui=ui)

    assert outcome.status == "cancelled"
    assert tools.platform_calls == []


def test_missing_data_is_asked_for_instead_of_guessed(tmp_path: Path) -> None:
    model = FakeModel(
        interpretations=[
            {
                "io_request": {**REQUEST, "platform": "unknown"},
                "missing": ["fabricante (Siemens o Rockwell)"],
            },
            {"io_request": REQUEST, "missing": []},
        ]
    )
    ui = FakeUi(confirms=[True, True], answers=["Rockwell"])

    outcome, _, _, ui = run(tmp_path, model=model, ui=ui)

    assert "Falta un dato" in ui.said[0] and "fabricante" in ui.said[0]
    assert outcome.status == "compiled"


def test_a_request_the_contract_rejects_is_not_shown_for_confirmation(tmp_path: Path) -> None:
    bad = {**REQUEST, "reserve_percent": 150}
    model = FakeModel(interpretations=[{"io_request": bad, "missing": []}])
    ui = FakeUi(confirms=[], answers=[""])

    outcome, _, tools, ui = run(tmp_path, model=model, ui=ui)

    assert outcome.status == "cancelled"
    assert "/reserve_percent" in ui.said[0]
    assert "¿Es correcto?" not in ui.questions
    assert tools.calls == []


def test_a_signal_type_without_measured_module_ends_the_run_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools = FakeTools()
    monkeypatch.setattr(
        tools,
        "_domain",
        lambda tool, arguments: {
            "status": "unsupported",
            "missing_kinds": ["AI"],
            "reason": "Sin módulo AI.",
        },
    )

    outcome, _, tools, ui = run(tmp_path, tools=tools)

    assert outcome.status == "unsupported"
    assert "Sin módulo AI." in ui.text
    assert tools.platform_calls == []


# ---------------------------------------------------------------- TESIS-TASK-MEMORIA-PROYECTO


def _detailed(tmp_path: Path, answer: dict, ui: FakeUi | None = None) -> tuple[C1Flow, FakeUi]:
    model = FakeModel(interpretations=[answer])
    ui = ui or FakeUi(confirms=[False])
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    flow = C1Flow(model, FakeTools(), ui, settings, interpreter=model.interpret_detailed)
    asyncio.run(flow.run("marcha, paro y dos niveles"))
    return flow, ui


def test_story4_scenario4_the_summary_names_every_signal_that_was_counted(tmp_path: Path) -> None:
    request = {**copy.deepcopy(REQUEST), "signals": {"DI": 4, "DO": 1, "AI": 2, "AO": 0}}
    signals = [
        {"kind": "DI", "name": "marcha"},
        {"kind": "DI", "name": "paro"},
        {"kind": "DO", "name": "contactor"},
        {"kind": "DO", "name": "piloto"},
        {"kind": "AI", "name": "nivel bajo"},
        {"kind": "AI", "name": "nivel alto"},
    ]

    _, ui = _detailed(tmp_path, {"io_request": request, "missing": [], "signal_list": signals})

    assert "4 DI, 1 DO, 2 AI, 0 AO" in ui.said[0]
    # Signals given only as a number are counted, not invented; one line per signal
    # (TESIS-TASK-CONSOLA-INTERACTIVA).
    for line in ("  DI 1: marcha", "  DI 2: paro", "  DI 3: sin nombre", "  DI 4: sin nombre"):
        assert line in ui.said
    assert "  AI 1: nivel bajo" in ui.said
    assert "  AI 2: nivel alto" in ui.said
    # Code checks the detail against the total and says when they disagree.
    assert any(line.startswith("  DO:") and "revise" in line for line in ui.said)
    assert not any(line.startswith("  AO") for line in ui.said)


def test_story4_what_has_to_be_confirmed_is_in_the_summary_and_not_under_missing_data(
    tmp_path: Path,
) -> None:
    answer = {"io_request": REQUEST, "missing": [], "confirm": ["nombre por defecto", " "]}

    _, ui = _detailed(tmp_path, answer)

    assert "Por confirmar:" in ui.said
    assert "  1. nombre por defecto" in ui.said
    assert "Falta un dato" not in ui.text


def test_story4_the_flow_keeps_the_blocks_the_request_describes_and_what_was_understood(
    tmp_path: Path,
) -> None:
    answer = {"io_request": REQUEST, "missing": [], "blocks": ["Arranque", " ", "Arranque"]}

    flow, _ = _detailed(tmp_path, answer)

    assert flow.described_blocks == ["Arranque"]
    assert flow.understood == REQUEST


def test_story3_scenario3_a_run_can_start_from_a_request_understood_before(tmp_path: Path) -> None:
    model = FakeModel()
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)

    asyncio.run(
        C1Flow(model, FakeTools(), FakeUi(), settings).run("usa un S7-1200", previous=REQUEST)
    )

    assert model.interpret_calls[0] == ("usa un S7-1200", REQUEST)


def test_story3_scenario4_without_the_detail_the_engineer_reads_what_version_0_28_0_said(
    tmp_path: Path,
) -> None:
    # The harness drives the flow like this: one line of summary, then the hardware.
    _, model, _, ui = run(tmp_path)

    assert ui.said[0] == (
        "Entendí: proyecto «Mezcladora_01» en Studio 5000; 24 DI, 10 DO, 4 AI, 2 AO; "
        "reserva de 20 %."
    )
    assert ui.said[1].startswith("Hardware propuesto:")
    assert model.detailed_calls == []
    assert model.interpret_calls == [("Rockwell, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva", None)]
