"""TESIS-TASK-C4-EDITAR-RED: editing one network of an OB, a routine or a block that has
networks outside the neutral Ladder.

The whole block cannot be rebuilt, so the model edits one converted network and returns one
network; ``replace_network`` puts it in its place. A network outside the model is never sent as
something to edit, and it must come back exactly as it was.
"""

import asyncio
import copy
from pathlib import Path
from typing import Any

from fakes import COMPILER_ERROR, FakeModel, FakeTools, FakeUi, block_fixture
from plc_agent.c4 import EditFlow
from plc_agent.c5 import BlockTarget
from plc_agent.core import Outcome, Settings


def logic(contact: str = "DI_000", coil: str = "DO_000", title: str = "Permiso de marcha") -> dict:
    return {
        "title": title,
        "conditions": [{"instruction": "NO", "operand": contact}],
        "outputs": [{"instruction": "COIL", "operand": coil}],
    }


CALL = {
    "index": 2,
    "status": "unsupported",
    "reason": "La red llama a un bloque.",
    "source": "<Call Name='Motor_Retardo'/>",
}


def main_block(*networks: dict[str, Any], kind: str = "program") -> dict[str, Any]:
    """What export_block returns for a block that cannot be rebuilt whole."""
    return {
        "name": "Main",
        "kind": kind,
        "language": "LAD",
        "interface": None,
        "block": None,
        "networks": list(networks)
        or [{"index": 1, "status": "converted", "network": logic()}, copy.deepcopy(CALL)],
        "errors": [],
    }


def proposal(network: dict[str, Any] | None = None, possible: bool = True) -> dict[str, Any]:
    return {
        "possible": possible,
        "explanation": "El permiso pasa a depender de DI_001.",
        "network": network if network is not None else logic("DI_001"),
    }


def run(
    tmp_path: Path,
    text: str = "En Main, la red 1 debe depender de DI_001",
    model: FakeModel | None = None,
    tools: FakeTools | None = None,
    ui: FakeUi | None = None,
    max_iterations: int = 5,
    platform: str = "tia",
) -> tuple[Outcome, FakeModel, FakeTools, FakeUi]:
    model = model or FakeModel(network_edits=[proposal()])
    tools = tools or FakeTools(export_results={"Main": main_block()})
    ui = ui or FakeUi()
    settings = Settings(work_dir=tmp_path, max_iterations=max_iterations, color=False)
    target = BlockTarget(platform=platform, project_path="D:/trabajo/Mezcladora_01.ap20")
    outcome = asyncio.run(EditFlow(model, tools, ui, settings).run(text, target))
    return outcome, model, tools, ui


def replaced(tools: FakeTools) -> list[dict[str, Any]]:
    return [arguments for _, tool, arguments in tools.platform_calls if tool == "replace_network"]


# ---------------------------------------------------------------- scenario 1


def test_scenario1_given_a_block_with_a_call_when_its_logic_network_is_edited_then_only_it_changes(
    tmp_path: Path,
) -> None:
    outcome, model, tools, ui = run(tmp_path)

    assert outcome.status == "compiled"
    assert outcome.iterations == 1
    sent = replaced(tools)
    assert len(sent) == 1
    assert (sent[0]["block_name"], sent[0]["index"]) == ("Main", 1)
    assert sent[0]["network"] == logic("DI_001")
    names = tools.names("tia")
    assert names.index("replace_network") < names.index("compile_project")
    assert "import_block" not in names
    # The network outside the model is exactly as it was.
    assert tools.exported("Main")["networks"][1] == CALL
    assert "Red 1" in ui.text and "antes" in ui.text and "después" in ui.text
    assert "Edición aplicada en 1 iteración" in ui.text
    assert len(ui.questions) == 1


def test_scenario1_the_model_gets_one_network_and_the_tags_of_the_project_never_the_call(
    tmp_path: Path,
) -> None:
    _, model, _, _ = run(tmp_path)

    assert model.edit_calls == []
    request = model.network_calls[0]
    assert request["network"] == logic()
    assert request["network_number"] == 1
    assert request["block_name"] == "Main"
    assert request["operands"] == ["DI_000", "DI_001", "DO_000"]
    assert "Call" not in str(request)
    assert request["previous_network"] is None and request["errors"] == []


def test_a_block_that_comes_back_whole_is_still_edited_as_a_whole_block(tmp_path: Path) -> None:
    tools = FakeTools(project_blocks=[block_fixture("temporizador")])
    model = FakeModel()

    outcome, model, tools, _ = run(
        tmp_path,
        text="En Motor_Retardo, el retardo debe ser de 8 segundos",
        model=model,
        tools=tools,
    )

    assert outcome.status == "compiled"
    assert len(model.edit_calls) == 1 and model.network_calls == []
    assert replaced(tools) == []


def test_in_a_function_block_with_a_network_outside_the_model_the_operands_are_its_variables(
    tmp_path: Path,
) -> None:
    exported = main_block(
        {"index": 1, "status": "converted", "network": logic("Arranque", "Motor")},
        copy.deepcopy(CALL),
        kind="function_block",
    )
    exported["name"] = "Bombeo"
    exported["interface"] = {
        "inputs": [{"name": "Arranque", "type": "Bool"}, {"name": "Paro", "type": "Bool"}],
        "outputs": [{"name": "Motor", "type": "Bool"}],
        "statics": [],
    }
    tools = FakeTools(export_results={"Bombeo": exported})
    model = FakeModel(network_edits=[proposal(logic("Paro", "Motor"))])

    outcome, model, tools, _ = run(
        tmp_path, text="Cambia la red 1 de Bombeo", model=model, tools=tools
    )

    assert outcome.status == "compiled"
    assert model.network_calls[0]["operands"] == ["Arranque", "Paro", "Motor"]
    assert "read_project" not in tools.names()


# ---------------------------------------------------------------- scenario 2


def test_scenario2_given_a_request_for_a_network_outside_the_model_then_the_model_is_not_called(
    tmp_path: Path,
) -> None:
    outcome, model, tools, ui = run(tmp_path, text="Cambia la red 2 de Main")

    assert outcome.status == "not_editable"
    assert model.network_calls == [] and model.edit_calls == []
    assert "La red llama a un bloque." in ui.text
    assert "Red 2" in ui.text
    assert replaced(tools) == []


# ---------------------------------------------------------------- scenario 3


def test_scenario3_given_a_tag_the_project_does_not_have_then_the_error_goes_back_to_the_model(
    tmp_path: Path,
) -> None:
    model = FakeModel(network_edits=[proposal(logic("Emergencia")), proposal()])

    outcome, model, tools, _ = run(tmp_path, model=model)

    assert outcome.rejections[0]["source"] == "verifier"
    assert "Emergencia" in outcome.rejections[0]["errors"][0]["message"]
    assert model.network_calls[1]["errors"][0]["source"] == "verifier"
    assert model.network_calls[1]["previous_network"] == logic("Emergencia")
    assert len(replaced(tools)) == 1
    assert outcome.status == "compiled" and outcome.iterations == 2


def test_a_network_outside_the_contract_and_one_that_changes_nothing_are_rejected(
    tmp_path: Path,
) -> None:
    broken = logic("DI_001")
    broken["outputs"] = []
    model = FakeModel(network_edits=[proposal(broken), proposal(logic())])

    outcome, _, tools, _ = run(tmp_path, model=model, max_iterations=2)

    assert [item["source"] for item in outcome.rejections] == ["contract", "contract"]
    assert replaced(tools) == []


# ---------------------------------------------------------------- scenario 4


def two_networks() -> FakeTools:
    return FakeTools(
        export_results={
            "Main": main_block(
                {"index": 1, "status": "converted", "network": logic()},
                copy.deepcopy(CALL),
                {"index": 3, "status": "converted", "network": logic("DI_001", "DO_000", "Alarma")},
            )
        }
    )


def test_scenario4_given_a_request_that_names_no_network_then_they_are_listed_and_one_is_asked(
    tmp_path: Path,
) -> None:
    ui = FakeUi(answers=["3"])
    model = FakeModel(network_edits=[proposal(logic("DI_000", "DO_000", "Alarma"))])

    outcome, model, tools, ui = run(
        tmp_path, text="Cambia Main para que use DI_000", model=model, tools=two_networks(), ui=ui
    )

    assert "Red 1" in ui.text and "Red 3" in ui.text and "no convertible" in ui.text
    assert any("red" in question.lower() for question in ui.questions)
    assert model.network_calls[0]["network_number"] == 3
    assert replaced(tools)[0]["index"] == 3
    assert outcome.status == "compiled"


def test_scenario4_an_answer_that_is_not_a_network_cancels_without_calling_the_model(
    tmp_path: Path,
) -> None:
    outcome, model, tools, ui = run(
        tmp_path, text="Cambia Main", tools=two_networks(), ui=FakeUi(answers=[""])
    )

    assert outcome.status == "cancelled"
    assert model.network_calls == []
    assert replaced(tools) == []


def test_a_network_named_by_its_title_is_found_without_asking(tmp_path: Path) -> None:
    model = FakeModel(network_edits=[proposal(logic("DI_000", "DO_000", "Alarma"))])

    _, model, _, ui = run(
        tmp_path,
        text="En Main, la red de alarma debe usar DI_000",
        model=model,
        tools=two_networks(),
    )

    assert model.network_calls[0]["network_number"] == 3
    assert len(ui.questions) == 1  # only the confirmation


def test_with_one_network_that_can_be_edited_there_is_nothing_to_ask(tmp_path: Path) -> None:
    _, model, _, ui = run(tmp_path, text="Cambia Main para que dependa de DI_001")

    assert model.network_calls[0]["network_number"] == 1
    assert len(ui.questions) == 1


def test_in_studio_5000_the_rung_is_the_number_the_engineer_reads_from_zero(tmp_path: Path) -> None:
    exported = main_block(
        {"index": 0, "status": "converted", "network": logic()},
        {**CALL, "index": 1},
        kind="routine",
    )
    exported["name"] = "MainRoutine"
    tools = FakeTools(export_results={"MainRoutine": exported})

    outcome, model, tools, ui = run(
        tmp_path,
        text="En MainRoutine, el escalón 0 debe depender de DI_001",
        model=FakeModel(network_edits=[proposal(logic("Motor_01"))]),
        tools=tools,
        platform="logix",
    )

    assert outcome.status == "compiled"
    assert replaced(tools)[0]["index"] == 0
    assert "Escalón 0" in ui.text


# ---------------------------------------------------------------- the rest of the flow


def test_when_the_engineer_says_no_nothing_is_replaced(tmp_path: Path) -> None:
    outcome, _, tools, ui = run(tmp_path, ui=FakeUi(confirms=[False]))

    assert outcome.status == "cancelled"
    assert replaced(tools) == []
    assert "No se cambió nada" in ui.text


def test_when_it_never_compiles_the_original_network_is_put_back(tmp_path: Path) -> None:
    tools = FakeTools(export_results={"Main": main_block()}, compile_results=[[COMPILER_ERROR], []])

    outcome, _, tools, ui = run(tmp_path, tools=tools, max_iterations=1)

    assert outcome.status == "not_compiled"
    sent = replaced(tools)
    assert len(sent) == 2
    assert sent[1]["network"] == logic() and sent[1]["index"] == 1
    assert outcome.restored is True
    assert "límite de 1 iteración" in ui.text
    assert "se restauró" in ui.text.lower()


def test_an_error_of_replace_network_goes_back_to_the_model(tmp_path: Path) -> None:
    error = {**COMPILER_ERROR, "kind": "other", "message": "El preajuste no se puede cambiar."}
    tools = FakeTools(export_results={"Main": main_block()}, replace_results=[[error]])

    outcome, model, _, _ = run(tmp_path, tools=tools, max_iterations=1)

    assert outcome.rejections[0]["source"] == "import"
    assert outcome.restored is False  # nothing was replaced


def test_when_another_network_changed_the_edit_is_not_reported_as_applied(tmp_path: Path) -> None:
    class Meddling(FakeTools):
        async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
            result = await super().call(server, tool, arguments)
            if tool == "replace_network":
                self.exported("Main")["networks"][1]["source"] = "<Call Name='Otro'/>"
            return result

    tools = Meddling(export_results={"Main": main_block()})

    outcome, _, _, ui = run(tmp_path, tools=tools)

    assert outcome.status == "not_verified"
    assert "Edición aplicada" not in ui.text


def test_when_the_model_says_it_is_not_possible_nothing_changes(tmp_path: Path) -> None:
    model = FakeModel(network_edits=[proposal(possible=False)])

    outcome, _, tools, ui = run(tmp_path, model=model)

    assert replaced(tools) == []
    assert "no propuso un cambio" in ui.text


def test_in_an_ob_the_operands_are_the_tags_although_the_ob_has_an_interface(
    tmp_path: Path,
) -> None:
    # Measured: TIA Portal exports Main with the inputs of the OB (Initial_Call, Remanence).
    exported = main_block()
    exported["interface"] = {
        "inputs": [{"name": "Initial_Call", "type": "Bool"}, {"name": "Remanence", "type": "Bool"}],
        "outputs": [],
        "statics": [],
    }
    tools = FakeTools(export_results={"Main": exported})

    outcome, model, _, _ = run(tmp_path, tools=tools)

    assert model.network_calls[0]["operands"] == ["DI_000", "DI_001", "DO_000"]
    assert outcome.status == "compiled"
