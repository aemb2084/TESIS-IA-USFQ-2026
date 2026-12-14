"""TESIS-TASK-C5-AGENTE: the C5 flow and its correction loop, with a fake model and fake servers.

One iteration is one proposal of the model. The first stage that finds an error rejects it:
contract, verifier, import, compiler and, when there is a test, simulation.
"""

import asyncio
import copy
from pathlib import Path
from typing import Any

import pytest

from fakes import (
    COMPILER_ERROR,
    PROTECTION_ERROR,
    FakeModel,
    FakeTools,
    FakeUi,
    block_fixture,
    test_case_fixture,
)
from plc_agent.c5 import BlockTarget, C5Flow, call_arguments, render_block
from plc_agent.core import ModelError, Outcome, Settings

TEXT = "Crea un bloque de arranque y paro de un motor con retardo de 5 s"


def target(platform: str = "tia", inputs: int = 4, outputs: int = 4) -> BlockTarget:
    return BlockTarget(
        platform=platform,
        project_path="D:/trabajo/Mezcladora_01.ap20",
        input_tags=[f"DI_{index:03d}" for index in range(inputs)],
        output_tags=[f"DO_{index:03d}" for index in range(outputs)],
    )


def run(
    tmp_path: Path,
    model: FakeModel | None = None,
    tools: FakeTools | None = None,
    ui: FakeUi | None = None,
    max_iterations: int = 5,
    where: BlockTarget | None = None,
    **options: Any,
) -> tuple[Outcome, FakeModel, FakeTools, FakeUi]:
    model = model or FakeModel()
    tools = tools or FakeTools()
    ui = ui or FakeUi()
    settings = Settings(work_dir=tmp_path, max_iterations=max_iterations, color=False)
    flow = C5Flow(model, tools, ui, settings)
    outcome = asyncio.run(flow.run(TEXT, where or target(), **options))
    return outcome, model, tools, ui


def broken(block: dict[str, Any], operand: str = "Emergencia") -> dict[str, Any]:
    """A block the verifier rejects: a contact on something that is not declared."""
    changed = copy.deepcopy(block)
    changed["networks"][0]["conditions"][1]["operand"] = operand
    return changed


def retitled(block: dict[str, Any], title: str) -> dict[str, Any]:
    """The same logic with another title: a different proposal that behaves the same."""
    changed = copy.deepcopy(block)
    changed["networks"][0]["title"] = title
    return changed


# ---------------------------------------------------------------- scenario 1


def test_scenario1_given_a_correct_block_then_it_is_imported_called_and_compiled_in_one_iteration(
    tmp_path: Path,
) -> None:
    outcome, model, tools, ui = run(tmp_path)

    assert outcome.status == "compiled"
    assert outcome.iterations == 1
    assert outcome.rejections == []
    assert outcome.block["name"] == "Motor_Retardo"
    assert "Compiló en 1 iteración" in ui.text
    assert tools.names() == [
        "verify_ladder_block",
        "list_blocks",
        "import_block",
        "compile_project",
        "add_block_call",
        "compile_project",
    ]
    assert len(model.block_calls) == 1


def test_the_engineer_sees_the_block_and_confirms_before_anything_is_imported(
    tmp_path: Path,
) -> None:
    _, _, tools, ui = run(tmp_path)

    assert any("Motor_Retardo" in line and "Entradas" in ui.text for line in ui.said)
    assert "Red 2" in ui.text and "TON" in ui.text
    assert ui.questions == ["¿Importo este bloque en el proyecto?"]
    shown = next(index for index, line in enumerate(ui.said) if "Red 2" in line)
    assert shown < next(index for index, line in enumerate(ui.said) if "Importando" in line)
    assert tools.platform_calls[0][1] == "list_blocks"


def test_the_request_to_the_model_carries_the_platform_and_the_text(tmp_path: Path) -> None:
    _, model, _, _ = run(tmp_path)

    request = model.block_calls[0]
    assert request["platform"] == "tia"
    assert request["description"] == TEXT
    assert request["previous_block"] is None
    assert request["errors"] == []


def test_the_block_is_imported_and_called_with_the_tags_of_the_project(tmp_path: Path) -> None:
    _, _, tools, ui = run(tmp_path)

    imported = next(arguments for _, tool, arguments in tools.calls if tool == "import_block")
    assert imported["platform"] == "tia"
    assert imported["project_path"] == "D:/trabajo/Mezcladora_01.ap20"
    assert imported["overwrite"] is False
    call = next(arguments for _, tool, arguments in tools.calls if tool == "add_block_call")
    assert call["target_block"] == "Main"
    assert call["block_name"] == "Motor_Retardo"
    assert call["instance_name"] == "Motor_Retardo_01"
    assert call["arguments"] == [
        {"parameter": "Arranque", "operand": "DI_000"},
        {"parameter": "Paro", "operand": "DI_001"},
        {"parameter": "Motor", "operand": "DO_000"},
    ]
    assert "Arranque <- DI_000" in ui.text and "Motor -> DO_000" in ui.text


def test_in_studio_5000_the_call_goes_to_the_main_routine(tmp_path: Path) -> None:
    _, _, tools, _ = run(tmp_path, where=target("logix"))

    call = next(arguments for _, tool, arguments in tools.calls if tool == "add_block_call")
    assert call["platform"] == "logix"
    assert call["target_block"] == "MainRoutine"


# ---------------------------------------------------------------- scenario 2


def test_scenario2_given_a_compiler_error_then_the_model_corrects_it_with_the_structured_error(
    tmp_path: Path,
) -> None:
    first = block_fixture("temporizador")
    second = retitled(first, "Enclavamiento corregido")
    model = FakeModel(blocks=[first, second])
    tools = FakeTools(compile_results=[[COMPILER_ERROR], []])

    outcome, model, tools, ui = run(tmp_path, model=model, tools=tools)

    assert outcome.status == "compiled"
    assert outcome.iterations == 2
    assert [item["source"] for item in outcome.rejections] == ["compiler"]
    assert outcome.rejections[0]["iteration"] == 1
    assert outcome.rejections[0]["errors"] == [COMPILER_ERROR]
    assert "Compiló en 2 iteraciones" in ui.text
    assert "Iteración 1/5: 1 error (compilador)" in ui.text
    # The model receives the structured error and the block it proposed, not XML.
    again = model.block_calls[1]
    assert again["previous_block"] == first
    assert again["errors"] == [{**COMPILER_ERROR, "source": "compiler"}]
    # The second proposal replaces the agent's own block without asking again.
    imports = [arguments for _, tool, arguments in tools.calls if tool == "import_block"]
    assert [item["overwrite"] for item in imports] == [False, True]
    assert ui.questions == ["¿Importo este bloque en el proyecto?"]


def test_a_block_the_verifier_rejects_never_reaches_the_engineering_software(
    tmp_path: Path,
) -> None:
    good = block_fixture("temporizador")
    model = FakeModel(blocks=[broken(good), good])

    outcome, model, tools, ui = run(tmp_path, model=model)

    assert outcome.status == "compiled"
    assert outcome.iterations == 2
    assert [item["source"] for item in outcome.rejections] == ["verifier"]
    assert "Emergencia" in outcome.rejections[0]["errors"][0]["message"]
    assert "(verificador)" in ui.text
    assert tools.names().count("verify_ladder_block") == 2
    assert tools.names().count("import_block") == 1
    assert model.block_calls[1]["errors"][0]["source"] == "verifier"


def test_a_block_that_breaks_the_contract_is_rejected_before_the_verifier(tmp_path: Path) -> None:
    good = block_fixture("temporizador")
    wrong = copy.deepcopy(good)
    wrong["networks"][0]["outputs"] = []
    model = FakeModel(blocks=[wrong, good])

    outcome, _, tools, _ = run(tmp_path, model=model)

    assert [item["source"] for item in outcome.rejections] == ["contract"]
    assert "/networks/0/outputs" in outcome.rejections[0]["errors"][0]["message"]
    assert tools.names().count("verify_ladder_block") == 1


def test_an_import_the_platform_rejects_is_a_rejection_of_source_import(tmp_path: Path) -> None:
    rejected = {
        "platform": "tia",
        "location": {"block": "Motor_Retardo"},
        "kind": "other",
        "message": "TIA Portal rechazó la importación del bloque Motor_Retardo.",
        "original_message": "Wire with UId '32' references a connection that does not exist.",
    }
    first = block_fixture("temporizador")
    model = FakeModel(blocks=[first, retitled(first, "Otra")])
    tools = FakeTools(import_results=[[rejected], []])

    outcome, _, _, _ = run(tmp_path, model=model, tools=tools)

    assert outcome.status == "compiled"
    assert [item["source"] for item in outcome.rejections] == ["import"]


# ---------------------------------------------------------------- scenario 3


def test_scenario3_given_every_proposal_fails_then_the_limit_is_reached_and_said(
    tmp_path: Path,
) -> None:
    base = block_fixture("temporizador")
    model = FakeModel(blocks=[retitled(base, f"Intento {index}") for index in range(1, 7)])
    tools = FakeTools(compile_results=[[COMPILER_ERROR]])

    outcome, model, tools, ui = run(tmp_path, model=model, tools=tools)

    assert outcome.status == "not_compiled"
    assert outcome.iterations == 5
    assert len(model.block_calls) == 5
    assert len(outcome.rejections) == 5
    assert outcome.errors == [COMPILER_ERROR]
    assert "se agotó el límite de 5 iteraciones" in ui.text
    assert ui.said[-1].startswith("[error] TIA Portal · Bloque Motor_Retardo · Red 2")
    assert "add_block_call" not in tools.names()


def test_given_the_model_repeats_the_same_block_then_the_loop_stops_and_says_so(
    tmp_path: Path,
) -> None:
    tools = FakeTools(compile_results=[[COMPILER_ERROR]])

    outcome, model, _, ui = run(tmp_path, tools=tools)  # the fake model repeats its only block

    assert outcome.status == "not_compiled"
    assert outcome.iterations == 2
    assert len(model.block_calls) == 2
    assert "repitió la misma propuesta" in ui.text


def test_configuration_a_is_a_single_attempt(tmp_path: Path) -> None:
    tools = FakeTools(compile_results=[[COMPILER_ERROR]])

    outcome, model, _, ui = run(tmp_path, tools=tools, max_iterations=1)

    assert outcome.status == "not_compiled"
    assert outcome.iterations == 1
    assert len(model.block_calls) == 1
    assert "se agotó el límite de 1 iteración" in ui.text


# ---------------------------------------------------------------- scenario 4


def test_scenario4_given_only_protection_errors_then_it_stops_without_spending_iterations(
    tmp_path: Path,
) -> None:
    tools = FakeTools(compile_results=[[PROTECTION_ERROR]])

    outcome, model, _, ui = run(tmp_path, tools=tools)

    assert outcome.status == "needs_engineer"
    assert outcome.iterations == 1
    assert len(model.block_calls) == 1
    assert "requiere una acción del ingeniero" in ui.text


def test_given_the_call_cannot_be_added_then_the_engineer_is_told_and_the_loop_stops(
    tmp_path: Path,
) -> None:
    refused = {
        "platform": "tia",
        "location": {"block": "Main"},
        "kind": "other",
        "message": "TIA Portal rechazó la llamada en Main.",
        "original_message": "The block is know-how protected.",
    }
    tools = FakeTools(call_errors=[refused])

    outcome, model, _, ui = run(tmp_path, tools=tools)

    assert outcome.status == "needs_engineer"
    assert len(model.block_calls) == 1
    assert "know-how protected" in ui.text


# ---------------------------------------------------------------- simulation (the benchmark)


def test_given_a_test_case_then_a_block_that_compiles_but_is_wrong_is_rejected_by_simulation(
    tmp_path: Path,
) -> None:
    good = block_fixture("arranque_paro")
    no_latch = copy.deepcopy(good)
    no_latch["networks"][0]["conditions"][0] = {"instruction": "NO", "operand": "Arranque"}
    model = FakeModel(blocks=[no_latch, good])

    outcome, model, tools, ui = run(tmp_path, model=model, test=test_case_fixture("arranque_paro"))

    assert outcome.status == "compiled"
    assert outcome.functional_passed is True
    assert outcome.iterations == 2
    assert [item["source"] for item in outcome.rejections] == ["simulation"]
    error = outcome.rejections[0]["errors"][0]
    assert "Motor" in error["message"] and "paso 2" in error["message"].lower()
    assert "(simulación)" in ui.text
    # The call is added once; the corrected block only replaces the first one.
    assert tools.names().count("add_block_call") == 1
    assert model.block_calls[1]["errors"][0]["source"] == "simulation"


def test_given_a_single_attempt_and_a_wrong_block_then_it_compiled_but_did_not_pass(
    tmp_path: Path,
) -> None:
    no_latch = block_fixture("arranque_paro")
    no_latch["networks"][0]["conditions"][0] = {"instruction": "NO", "operand": "Arranque"}

    outcome, _, _, ui = run(
        tmp_path,
        model=FakeModel(blocks=[no_latch]),
        max_iterations=1,
        test=test_case_fixture("arranque_paro"),
    )

    assert outcome.status == "not_correct"
    assert outcome.block_compiled is True
    assert outcome.functional_passed is False
    assert "compiló, pero no pasó la simulación" in ui.text


def test_given_the_model_repeats_a_block_that_compiled_then_it_is_not_correct_not_uncompiled(
    tmp_path: Path,
) -> None:
    """TESIS-BUGFIX-ESTADO-PROPUESTA-REPETIDA: stopping early does not hide that it compiled."""
    no_latch = block_fixture("arranque_paro")
    no_latch["networks"][0]["conditions"][0] = {"instruction": "NO", "operand": "Arranque"}

    outcome, model, _, ui = run(
        tmp_path,
        model=FakeModel(blocks=[no_latch]),  # the fake model repeats its only block
        test=test_case_fixture("arranque_paro"),
    )

    assert outcome.iterations == 2
    assert len(model.block_calls) == 2
    assert "repitió la misma propuesta" in ui.text
    assert outcome.block_compiled is True
    assert outcome.functional_passed is False
    assert outcome.status == "not_correct"
    assert [item["source"] for item in outcome.rejections] == ["simulation"]


def test_given_the_model_stops_proposing_after_a_block_that_compiled_then_it_is_not_correct(
    tmp_path: Path,
) -> None:
    """TESIS-BUGFIX-REGISTRO-CORRIDAS-FALLIDAS: giving up does not hide that it compiled."""
    no_latch = block_fixture("arranque_paro")
    no_latch["networks"][0]["conditions"][0] = {"instruction": "NO", "operand": "Arranque"}

    outcome, model, _, _ = run(
        tmp_path,
        model=FakeModel(blocks=[no_latch, None]),  # the second answer has no block
        test=test_case_fixture("arranque_paro"),
    )

    assert outcome.iterations == 2
    assert len(model.block_calls) == 2
    assert outcome.block_compiled is True
    assert outcome.functional_passed is False
    assert outcome.status == "not_correct"
    assert [item["source"] for item in outcome.rejections] == ["simulation"]


def test_given_the_model_never_proposes_a_block_then_it_stays_not_compiled(
    tmp_path: Path,
) -> None:
    outcome, _, _, _ = run(tmp_path, model=FakeModel(blocks=[None]))

    assert outcome.iterations == 1
    assert outcome.block_compiled is False
    assert outcome.status == "not_compiled"


def test_the_flow_keeps_the_progress_of_a_run_the_model_interrupts(tmp_path: Path) -> None:
    """The harness reads it when the model fails in the middle of the loop."""
    no_latch = block_fixture("arranque_paro")
    no_latch["networks"][0]["conditions"][0] = {"instruction": "NO", "operand": "Arranque"}

    class Interrupted(FakeModel):
        def generate_block(self, request: dict) -> dict:
            if self.block_calls:
                self.block_calls.append(request)
                raise ModelError("El modelo de lenguaje no respondió: finish_reason length")
            return super().generate_block(request)

    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    flow = C5Flow(Interrupted(blocks=[no_latch]), FakeTools(), FakeUi(), settings)

    with pytest.raises(ModelError):
        asyncio.run(flow.run(TEXT, target(), test=test_case_fixture("arranque_paro")))

    assert flow.progress is not None
    assert flow.progress.iterations == 2
    assert flow.progress.block_compiled is True
    assert [item["source"] for item in flow.progress.rejections] == ["simulation"]


def test_without_a_test_case_the_simulation_is_not_run(tmp_path: Path) -> None:
    outcome, _, tools, _ = run(tmp_path)

    assert outcome.functional_passed is None
    assert "simulate_ladder_block" not in tools.names()


# ---------------------------------------------------------------- required interface


def test_given_a_required_interface_then_a_block_with_another_one_is_rejected(
    tmp_path: Path,
) -> None:
    good = block_fixture("arranque_paro")
    renamed = copy.deepcopy(good)
    renamed["interface"]["inputs"][0]["name"] = "Marcha"
    renamed["networks"][0]["conditions"][0]["branches"][0][0]["operand"] = "Marcha"
    required = {"inputs": good["interface"]["inputs"], "outputs": good["interface"]["outputs"]}
    model = FakeModel(blocks=[renamed, good])

    outcome, model, _, _ = run(tmp_path, model=model, interface=required)

    assert outcome.status == "compiled"
    assert [item["source"] for item in outcome.rejections] == ["contract"]
    assert "Arranque" in outcome.rejections[0]["errors"][0]["message"]
    assert model.block_calls[0]["interface"] == required


def test_once_the_call_exists_the_interface_cannot_change(tmp_path: Path) -> None:
    good = block_fixture("arranque_paro")
    no_latch = copy.deepcopy(good)
    no_latch["networks"][0]["conditions"][0] = {"instruction": "NO", "operand": "Arranque"}
    grown = copy.deepcopy(good)
    grown["interface"]["inputs"].append({"name": "Rearme", "type": "BOOL"})
    grown["networks"][0]["conditions"].append({"instruction": "NC", "operand": "Rearme"})
    model = FakeModel(blocks=[no_latch, grown, good])

    outcome, _, tools, _ = run(tmp_path, model=model, test=test_case_fixture("arranque_paro"))

    assert outcome.status == "compiled"
    assert [item["source"] for item in outcome.rejections] == ["simulation", "contract"]
    assert tools.names().count("import_block") == 2


# ---------------------------------------------------------------- confirmations


def test_given_the_engineer_declines_the_import_then_nothing_is_imported(tmp_path: Path) -> None:
    outcome, _, tools, ui = run(tmp_path, ui=FakeUi(confirms=[False]))

    assert outcome.status == "cancelled"
    assert tools.platform_calls == []
    assert "No se importó nada" in ui.text


def test_given_the_block_exists_then_replacing_it_needs_an_explicit_confirmation(
    tmp_path: Path,
) -> None:
    tools = FakeTools(existing_blocks=["Motor_Retardo"])

    outcome, _, tools, ui = run(tmp_path, tools=tools, ui=FakeUi(confirms=[True, True]))

    assert outcome.status == "compiled"
    assert ui.questions[1] == "El bloque Motor_Retardo ya existe en el proyecto. ¿Lo reemplazo?"
    imported = next(arguments for _, tool, arguments in tools.calls if tool == "import_block")
    assert imported["overwrite"] is True


def test_given_the_engineer_does_not_want_to_replace_then_the_block_is_kept(tmp_path: Path) -> None:
    tools = FakeTools(existing_blocks=["Motor_Retardo"])

    outcome, _, tools, _ = run(tmp_path, tools=tools, ui=FakeUi(confirms=[True, False]))

    assert outcome.status == "cancelled"
    assert "import_block" not in tools.names()


def test_given_the_model_gives_no_block_then_it_is_said_and_nothing_is_done(tmp_path: Path) -> None:
    outcome, _, tools, ui = run(tmp_path, model=FakeModel(blocks=[None]))

    assert outcome.status == "not_compiled"
    assert tools.calls == []
    assert "no propuso un bloque" in ui.text


# ---------------------------------------------------------------- wiring by code


def test_the_arguments_of_the_call_are_assigned_by_code_in_interface_order() -> None:
    block = block_fixture(
        "contador"
    )  # inputs Sensor, Reinicio; outputs Lote_Completo, Piezas (INT)

    arguments, unconnected = call_arguments(block, target(inputs=1, outputs=1))

    assert arguments == [
        {"parameter": "Sensor", "operand": "DI_000"},
        {"parameter": "Reinicio", "operand": "false"},  # no digital input left
        {"parameter": "Lote_Completo", "operand": "DO_000"},
    ]
    assert unconnected == ["Reinicio", "Piezas"]


def test_a_numeric_input_gets_a_zero_and_in_logix_a_bool_literal_is_a_number() -> None:
    block = block_fixture("comparacion")  # inputs Nivel (REAL), Habilitado; output Bomba

    arguments, unconnected = call_arguments(block, target("logix", inputs=0))

    assert arguments == [
        {"parameter": "Nivel", "operand": "0"},
        {"parameter": "Habilitado", "operand": "0"},
        {"parameter": "Bomba", "operand": "DO_000"},
    ]
    assert unconnected == ["Nivel", "Habilitado"]


def test_in_studio_5000_a_bool_output_without_a_free_tag_needs_the_engineer(tmp_path: Path) -> None:
    outcome, _, tools, ui = run(tmp_path, where=target("logix", outputs=0))

    assert outcome.status == "needs_engineer"
    assert "add_block_call" not in tools.names()
    assert "Motor" in ui.text and "salida digital" in ui.text


def test_the_target_of_a_c1_outcome_lists_its_digital_tags_spares_last() -> None:
    project_model = {
        "platform": "logix",
        "tags": [
            {"name": "DI_000", "kind": "DI", "slot": 1, "channel": 0, "reserve": False},
            {"name": "DI_001", "kind": "DI", "slot": 1, "channel": 1, "reserve": True},
            {"name": "DI_002", "kind": "DI", "slot": 1, "channel": 2, "reserve": False},
            {"name": "DO_000", "kind": "DO", "slot": 2, "channel": 0, "reserve": False},
            {"name": "AI_000", "kind": "AI", "slot": 3, "channel": 0, "reserve": False},
        ],
    }
    outcome = Outcome(status="compiled", project_model=project_model, project_path="D:/x/P.ACD")

    where = BlockTarget.from_outcome(outcome)

    assert where.platform == "logix"
    assert where.project_path == "D:/x/P.ACD"
    assert where.input_tags == ["DI_000", "DI_002", "DI_001"]
    assert where.output_tags == ["DO_000"]


# ---------------------------------------------------------------- readable block


def test_the_block_is_shown_as_readable_ladder_text() -> None:
    lines = render_block(block_fixture("temporizador"))

    assert (
        lines[0]
        == "Bloque Motor_Retardo: Arranque y paro de un motor con retardo de 5 s a la conexión."
    )
    assert "  Entradas: Arranque BOOL, Paro BOOL" in lines
    assert "  Salidas: Motor BOOL" in lines
    assert "  Internas: Enclavado BOOL, Retardo TIMER" in lines
    assert "  Red 1 · Enclavamiento: (Arranque O Enclavado) Y NO Paro -> COIL Enclavado" in lines
    assert "  Red 2 · Retardo de 5 s: Enclavado -> TON Retardo 5000 ms" in lines
    assert "  Red 3 · Motor: Retardo.Q -> COIL Motor" in lines


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        ("contador", "  Red 1 · Conteo: Sensor -> CTU Contador hasta 10 (reinicio: Reinicio)"),
        ("contador", "  Red 3 · Piezas contadas: siempre -> MOVE Contador.CV a Piezas"),
        (
            "comparacion",
            "  Red 1 · Arranque bajo el mínimo: Habilitado Y Nivel < Minimo -> SET Bomba",
        ),
        ("aritmetica", "  Red 2 · Promedio: Pulsos > 0 -> Promedio = Total / Pulsos"),
        (
            "aritmetica",
            "  Red 1 · Acumular en el flanco de subida: flanco de subida de Pulso -> "
            "Total = Total + Cantidad; Pulsos = Pulsos + 1",
        ),
    ],
)
def test_every_kind_of_instruction_has_a_readable_form(fixture: str, expected: str) -> None:
    assert expected in render_block(block_fixture(fixture))


def test_everything_the_console_prints_can_be_written_to_a_windows_code_page() -> None:
    # Measured: with the output redirected, Windows uses cp1252 and an arrow made the console fail.
    from plc_agent import messages

    catalog = {name: value for name, value in vars(messages).items() if name.isupper()}
    texts = [value for value in catalog.values() if isinstance(value, str)]
    texts += [
        text
        for value in catalog.values()
        if isinstance(value, dict)
        for text in value.values()
        if isinstance(text, str)
    ]
    for name in (
        "temporizador",
        "contador",
        "comparacion",
        "aritmetica",
        "todas_las_instrucciones",
    ):
        texts += render_block(block_fixture(name))
    for text in texts:
        text.encode("cp1252")


# ---------------------------------------------------------------- TESIS-TASK-C5-PROYECTO-EXISTENTE


def existing(platform: str) -> BlockTarget:
    """An existing project of the engineer: the agent does not know its tags."""
    return BlockTarget(
        platform=platform, project_path="D:/trabajo/Linea_3-copia.ap20", existing=True
    )


def test_in_an_existing_tia_project_the_call_is_added_without_wiring_any_signal(
    tmp_path: Path,
) -> None:
    outcome, _, tools, ui = run(tmp_path, where=existing("tia"))

    assert outcome.status == "compiled"
    call = next(arguments for _, tool, arguments in tools.calls if tool == "add_block_call")
    # No tag is guessed: the engineer wires the call to the signals of the plant.
    assert call["arguments"] == []
    assert "Arranque, Paro, Motor" in ui.text and "a mano" in ui.text


def test_in_an_existing_logix_project_the_block_is_imported_and_the_call_is_left_to_the_engineer(
    tmp_path: Path,
) -> None:
    outcome, _, tools, ui = run(tmp_path, where=existing("logix"))

    # Studio 5000 needs a tag for every operand of the call and the agent does not know the
    # tags of the plant: the AOI is imported and compiled, and the rung is given as text.
    assert outcome.status == "compiled"
    assert outcome.block_compiled is True
    assert "add_block_call" not in tools.names()
    assert "import_block" in tools.names()
    assert "Motor_Retardo(Motor_Retardo_01,<Arranque>,<Paro>,<Motor>)" in ui.text
    assert "a mano" in ui.text
