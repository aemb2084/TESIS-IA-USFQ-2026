"""TESIS-TASK-C4-EDITAR-BLOQUE: the edit flow (C4) with a fake model and fake platform servers.

One iteration is one edit proposal of the model. The first stage that finds an error rejects
it, in this order: contract, collateral changes, verifier, import, compiler and simulation.
Code decides what changed: the block that was read is compared with the proposed one, and a
difference outside the networks the model declared is a rejection of its own.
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
    edit_fixture,
    test_case_fixture,
)
from plc_agent.c4 import EditFlow, render_differences
from plc_agent.c5 import BlockTarget
from plc_agent.core import Outcome, Settings

TEXT = "En Motor_Retardo, el retardo debe ser de 8 segundos"


def target(platform: str = "tia", existing: bool = False) -> BlockTarget:
    extension = ".ap20" if platform == "tia" else ".ACD"
    return BlockTarget(
        platform=platform, project_path=f"D:/trabajo/Mezcladora_01{extension}", existing=existing
    )


def project(**options: Any) -> FakeTools:
    """A project that holds Motor_Retardo (three networks) and Motor_Arranque_Paro."""
    blocks = [block_fixture("temporizador"), block_fixture("arranque_paro")]
    return FakeTools(project_blocks=blocks, **options)


def run(
    tmp_path: Path,
    model: FakeModel | None = None,
    tools: FakeTools | None = None,
    ui: FakeUi | None = None,
    max_iterations: int = 5,
    where: BlockTarget | None = None,
    text: str = TEXT,
    **options: Any,
) -> tuple[Outcome, FakeModel, FakeTools, FakeUi]:
    model = model or FakeModel()
    tools = tools or project()
    ui = ui or FakeUi()
    settings = Settings(work_dir=tmp_path, max_iterations=max_iterations, color=False)
    outcome = asyncio.run(
        EditFlow(model, tools, ui, settings).run(text, where or target(), **options)
    )
    return outcome, model, tools, ui


def edit(
    block: dict[str, Any],
    changed: list[int] | None = None,
    added: list[int] | None = None,
    removed: list[int] | None = None,
) -> dict[str, Any]:
    return {
        "possible": True,
        "explanation": "Cambio propuesto.",
        "changed_networks": changed or [],
        "added_networks": added or [],
        "removed_networks": removed or [],
        "block": block,
    }


def preset_edit() -> dict[str, Any]:
    return edit_fixture("cambiar_preajuste")


def collateral_edit() -> dict[str, Any]:
    """Declares network 2 and also rewrites network 3."""
    proposal = preset_edit()
    proposal["block"]["networks"][2]["conditions"].append({"instruction": "NC", "operand": "Paro"})
    return proposal


def imports(tools: FakeTools) -> list[dict[str, Any]]:
    return [arguments for _, tool, arguments in tools.platform_calls if tool == "import_block"]


# ---------------------------------------------------------------- scenario 1


def test_scenario1_given_a_called_block_when_the_edit_is_confirmed_then_it_is_replaced_and_compiles(
    tmp_path: Path,
) -> None:
    outcome, model, tools, ui = run(tmp_path)

    assert outcome.status == "compiled"
    assert outcome.iterations == 1
    assert outcome.rejections == []
    assert outcome.edit == {"changed": [2], "added": [], "removed": [], "statics": []}
    assert outcome.restored is False
    sent = imports(tools)
    assert len(sent) == 1
    assert sent[0]["overwrite"] is True
    assert sent[0]["block"]["networks"][1]["outputs"][0]["preset_ms"] == 8000
    # The stages run in order and the block is read back at the end.
    names = tools.names()
    assert names.index("diff_ladder_blocks") < names.index("verify_ladder_block")
    assert names.index("verify_ladder_block") < names.index("import_block")
    assert names.index("import_block") < names.index("compile_project")
    assert names[-2:] == ["export_block", "list_blocks"] or "export_block" in names[-2:]
    # The console says which networks changed and in how many iterations.
    assert "Red 2" in ui.text
    assert "1 iteración" in ui.text
    assert "Motor_Retardo" in ui.text


def test_scenario1_the_model_gets_the_block_that_was_read_and_the_request(tmp_path: Path) -> None:
    _, model, _, _ = run(tmp_path)

    request = model.edit_calls[0]
    assert request["platform"] == "tia"
    assert request["request"] == TEXT
    assert request["block"] == block_fixture("temporizador")
    assert request["first_network_number"] == 1
    assert request["previous_edit"] is None and request["errors"] == []


def test_scenario1_the_engineer_sees_the_networks_before_and_after_and_is_asked(
    tmp_path: Path,
) -> None:
    _, _, _, ui = run(tmp_path)

    before_import = ui.text.split("Importando")[0]
    assert "5000 ms" in before_import and "8000 ms" in before_import
    assert "antes" in before_import and "después" in before_import
    # Only the network that changes is shown.
    assert "Retardo.Q" not in before_import
    assert len(ui.questions) == 1 and "Motor_Retardo" in ui.questions[0]


def test_scenario1_in_studio_5000_the_engineer_reads_rungs_numbered_from_zero(
    tmp_path: Path,
) -> None:
    outcome, model, _, ui = run(tmp_path, where=target("logix"))

    assert outcome.status == "compiled"
    assert model.edit_calls[0]["first_network_number"] == 0
    assert "Escalón 1" in ui.text and "Red 2" not in ui.text


def test_a_new_internal_variable_and_a_new_network_are_accepted(tmp_path: Path) -> None:
    # Measured in TESIS-TASK-C4-FACTIBILIDAD: internals may change in a block that is called.
    block = block_fixture("temporizador")
    block["interface"]["statics"].append({"name": "Aviso", "type": "BOOL"})
    block["networks"].append(
        {
            "title": "Aviso",
            "conditions": [{"instruction": "NO", "operand": "Motor"}],
            "outputs": [{"instruction": "COIL", "operand": "Aviso"}],
        }
    )

    outcome, _, _, ui = run(tmp_path, model=FakeModel(edits=[edit(block, added=[4])]))

    assert outcome.status == "compiled"
    assert outcome.edit == {"changed": [], "added": [4], "removed": [], "statics": ["Aviso"]}
    assert "Aviso" in ui.text and "nueva" in ui.text


# ---------------------------------------------------------------- scenario 2


def test_scenario2_given_a_change_in_an_undeclared_network_then_it_is_rejected_as_collateral(
    tmp_path: Path,
) -> None:
    model = FakeModel(edits=[collateral_edit(), preset_edit()])

    outcome, model, tools, ui = run(tmp_path, model=model)

    rejection = outcome.rejections[0]
    assert rejection["source"] == "collateral"
    assert rejection["iteration"] == 1
    assert rejection["errors"][0]["location"] == {"block": "Motor_Retardo", "network": 3}
    # The error goes back to the model with its source and the proposal it made.
    second = model.edit_calls[1]
    assert second["errors"][0]["source"] == "collateral"
    assert second["previous_edit"]["changed_networks"] == [2]
    # Nothing was imported for the rejected proposal.
    assert len(imports(tools)) == 1
    assert outcome.status == "compiled" and outcome.iterations == 2
    assert "cambios colaterales" in ui.text


def test_scenario2_when_every_proposal_has_collateral_changes_nothing_is_ever_imported(
    tmp_path: Path,
) -> None:
    edits = [collateral_edit(), collateral_edit()]
    edits[1]["explanation"] = "Otra vez."

    outcome, _, tools, ui = run(tmp_path, model=FakeModel(edits=edits), max_iterations=2)

    assert outcome.status == "not_compiled"
    assert [item["source"] for item in outcome.rejections] == ["collateral", "collateral"]
    assert imports(tools) == []
    assert outcome.restored is False
    assert ui.questions == []
    assert "límite de 2 iteraciones" in ui.text


@pytest.mark.parametrize(
    ("change", "word"),
    [
        (
            lambda block: block["interface"]["inputs"].append({"name": "Extra", "type": "BOOL"}),
            "Extra",
        ),
        (lambda block: block["interface"]["outputs"][0].update(type="INT"), "Motor"),
        (lambda block: block["interface"]["inputs"].reverse(), "orden"),
        (lambda block: block.update(name="Motor_Retardo_V2"), "nombre"),
    ],
)
def test_scenario2_inputs_outputs_and_the_name_of_the_block_never_change(
    tmp_path: Path, change: Any, word: str
) -> None:
    proposal = preset_edit()
    change(proposal["block"])

    outcome, _, tools, _ = run(tmp_path, model=FakeModel(edits=[proposal]), max_iterations=1)

    assert outcome.rejections[0]["source"] == "collateral"
    assert word in " ".join(error["message"] for error in outcome.rejections[0]["errors"])
    assert imports(tools) == []


def test_scenario2_an_added_or_a_removed_network_that_was_not_declared_is_collateral(
    tmp_path: Path,
) -> None:
    removed = edit_fixture("quitar_red")
    removed["removed_networks"] = []

    outcome, _, tools, _ = run(tmp_path, model=FakeModel(edits=[removed]), max_iterations=1)

    assert outcome.rejections[0]["source"] == "collateral"
    assert outcome.rejections[0]["errors"][0]["location"]["network"] == 3
    assert imports(tools) == []


def test_a_proposal_that_changes_nothing_is_rejected_by_the_contract_stage(tmp_path: Path) -> None:
    same = edit(block_fixture("temporizador"), changed=[2])

    outcome, _, tools, _ = run(tmp_path, model=FakeModel(edits=[same]), max_iterations=1)

    assert outcome.rejections[0]["source"] == "contract"
    assert imports(tools) == []


def test_a_proposal_outside_the_contract_is_rejected_before_anything_else(tmp_path: Path) -> None:
    broken = preset_edit()
    broken["block"]["networks"][0]["outputs"] = []

    outcome, _, tools, _ = run(tmp_path, model=FakeModel(edits=[broken]), max_iterations=1)

    assert outcome.rejections[0]["source"] == "contract"
    assert "diff_ladder_blocks" not in tools.names()


def test_a_proposal_the_verifier_rejects_is_not_shown_to_the_engineer(tmp_path: Path) -> None:
    undeclared = preset_edit()
    undeclared["block"]["networks"][1]["conditions"][0]["operand"] = "Emergencia"

    outcome, _, tools, ui = run(tmp_path, model=FakeModel(edits=[undeclared]), max_iterations=1)

    assert outcome.rejections[0]["source"] == "verifier"
    assert ui.questions == [] and imports(tools) == []


# ---------------------------------------------------------------- scenario 3


def test_scenario3_given_the_differences_when_the_engineer_says_no_then_nothing_is_imported(
    tmp_path: Path,
) -> None:
    outcome, _, tools, ui = run(tmp_path, ui=FakeUi(confirms=[False]))

    assert outcome.status == "cancelled"
    assert imports(tools) == []
    assert "compile_project" not in tools.names()
    assert tools.store["Motor_Retardo"] == block_fixture("temporizador")
    assert "No se cambió nada" in ui.text


# ---------------------------------------------------------------- scenario 4


def test_scenario4_given_a_block_without_any_network_inside_the_model_then_it_is_not_editable(
    tmp_path: Path,
) -> None:
    # A block with some network inside the model is edited network by network (test_c4_network).
    unsupported = {
        "name": "Escalar",
        "kind": "function",
        "language": "SCL",
        "interface": None,
        "block": None,
        "networks": [
            {
                "index": 1,
                "status": "unsupported",
                "reason": "El bloque está en SCL; solo se convierte Ladder.",
                "source": "IF x THEN",
            },
        ],
        "errors": [],
    }
    tools = project(export_results={"Escalar": unsupported})

    outcome, model, tools, ui = run(tmp_path, tools=tools, text="Cambia el cálculo de Escalar")

    assert outcome.status == "not_editable"
    assert model.edit_calls == []
    assert "Red 1" in ui.text and "SCL" in ui.text
    assert imports(tools) == []


def test_scenario4_given_a_block_that_does_not_exist_then_the_console_lists_the_ones_that_do(
    tmp_path: Path,
) -> None:
    outcome, model, tools, ui = run(tmp_path, text="Cambia el retardo de Bomba_Agua a 8 s")

    assert outcome.status == "not_editable"
    assert model.edit_calls == []
    assert "Motor_Retardo" in ui.text and "Motor_Arranque_Paro" in ui.text
    assert "export_block" not in tools.names()


def test_scenario4_an_error_of_export_block_is_shown_and_the_model_is_not_called(
    tmp_path: Path,
) -> None:
    failed = {
        "name": "Motor_Retardo",
        "kind": "function_block",
        "language": "LAD",
        "interface": None,
        "block": None,
        "networks": [],
        "errors": [{**COMPILER_ERROR, "message": "El bloque no compila y no se puede leer."}],
    }
    tools = FakeTools(existing_blocks=["Motor_Retardo"], export_results={"Motor_Retardo": failed})

    outcome, model, _, ui = run(tmp_path, tools=tools)

    assert outcome.status == "not_editable"
    assert model.edit_calls == []
    assert "no se puede leer" in ui.text


def test_when_the_model_says_the_edit_is_not_possible_nothing_changes(tmp_path: Path) -> None:
    outcome, _, tools, ui = run(tmp_path, model=FakeModel(edits=[edit_fixture("no_posible")]))

    assert outcome.status == "not_compiled"
    assert imports(tools) == []
    assert "PID" in ui.text


# ---------------------------------------------------------------- scenario 5


def test_scenario5_given_proposals_that_never_compile_then_the_original_block_is_restored(
    tmp_path: Path,
) -> None:
    second = preset_edit()
    second["block"]["networks"][1]["outputs"][0]["preset_ms"] = 8001
    # Two proposals fail to compile; the restored original compiles.
    tools = project(compile_results=[[COMPILER_ERROR], [COMPILER_ERROR], []])

    outcome, model, tools, ui = run(
        tmp_path, model=FakeModel(edits=[preset_edit(), second]), tools=tools, max_iterations=2
    )

    assert outcome.status == "not_compiled"
    assert outcome.iterations == 2
    assert [item["source"] for item in outcome.rejections] == ["compiler", "compiler"]
    assert model.edit_calls[1]["errors"][0]["source"] == "compiler"
    sent = imports(tools)
    assert len(sent) == 3
    assert sent[-1]["block"] == block_fixture("temporizador") and sent[-1]["overwrite"] is True
    assert tools.store["Motor_Retardo"] == block_fixture("temporizador")
    assert outcome.restored is True
    # The limit is never hidden, and the last errors are shown.
    assert "límite de 2 iteraciones" in ui.text
    assert "bloque original" in ui.text
    assert COMPILER_ERROR["original_message"] in ui.text


def test_scenario5_when_the_original_cannot_be_restored_the_console_says_so(tmp_path: Path) -> None:
    tools = project(compile_results=[[COMPILER_ERROR]], import_results=[[], [COMPILER_ERROR]])

    outcome, _, _, ui = run(tmp_path, tools=tools, max_iterations=1)

    assert outcome.restored is False
    assert "no se pudo restaurar" in ui.text


def test_an_error_only_the_engineer_can_fix_stops_the_loop_and_restores_the_block(
    tmp_path: Path,
) -> None:
    tools = project(compile_results=[[PROTECTION_ERROR], []])

    outcome, model, tools, ui = run(tmp_path, tools=tools)

    assert outcome.status == "needs_engineer"
    assert len(model.edit_calls) == 1
    assert outcome.rejections == []
    assert outcome.restored is True
    assert tools.store["Motor_Retardo"] == block_fixture("temporizador")


def test_the_same_proposal_twice_stops_the_loop(tmp_path: Path) -> None:
    tools = project(compile_results=[[COMPILER_ERROR], []])

    outcome, model, tools, ui = run(tmp_path, tools=tools)

    assert len(model.edit_calls) == 2
    assert outcome.status == "not_compiled"
    assert outcome.restored is True
    assert "misma propuesta" in ui.text


def test_a_second_proposal_is_shown_and_confirmed_again(tmp_path: Path) -> None:
    second = preset_edit()
    second["block"]["networks"][1]["outputs"][0]["preset_ms"] = 8001
    tools = project(compile_results=[[COMPILER_ERROR], []])

    outcome, _, _, ui = run(tmp_path, model=FakeModel(edits=[preset_edit(), second]), tools=tools)

    assert outcome.status == "compiled" and outcome.iterations == 2
    assert len(ui.questions) == 2
    assert "8001 ms" in ui.text


def test_saying_no_to_a_second_proposal_restores_the_original(tmp_path: Path) -> None:
    second = preset_edit()
    second["block"]["networks"][1]["outputs"][0]["preset_ms"] = 8001
    tools = project(compile_results=[[COMPILER_ERROR], []])
    ui = FakeUi(confirms=[True, False])

    outcome, _, tools, ui = run(
        tmp_path, model=FakeModel(edits=[preset_edit(), second]), tools=tools, ui=ui
    )

    assert outcome.status == "cancelled"
    assert outcome.restored is True
    assert tools.store["Motor_Retardo"] == block_fixture("temporizador")


# ---------------------------------------------------------------- simulation


def test_given_a_test_then_a_block_that_compiles_and_fails_it_goes_back_to_the_model(
    tmp_path: Path,
) -> None:
    # The test still expects the delay of 5 s: the edit to 8 s compiles and fails it.
    test = test_case_fixture("temporizador")
    tools = project()

    outcome, model, tools, ui = run(tmp_path, tools=tools, max_iterations=1, test=test)

    assert outcome.block_compiled is True
    assert outcome.functional_passed is False
    assert outcome.status == "not_correct"
    assert outcome.rejections[0]["source"] == "simulation"
    assert outcome.restored is True


def test_given_a_test_the_edited_block_passes_then_the_edit_is_applied(tmp_path: Path) -> None:
    proposal = edit(block_fixture("temporizador"), changed=[1])
    proposal["block"]["networks"][0]["title"] = "Enclavamiento del motor"

    outcome, _, _, _ = run(
        tmp_path, model=FakeModel(edits=[proposal]), test=test_case_fixture("temporizador")
    )

    assert outcome.status == "compiled"
    assert outcome.functional_passed is True


# ---------------------------------------------------------------- scenario 6 and read back


def test_scenario6_the_list_of_blocks_is_the_same_before_and_after_the_edit(tmp_path: Path) -> None:
    outcome, _, tools, ui = run(tmp_path)

    listed = [index for index, name in enumerate(tools.names()) if name == "list_blocks"]
    assert len(listed) == 2
    assert listed[0] < tools.names().index("import_block") < listed[1]
    assert outcome.status == "compiled"
    assert "no cambió" in ui.text


def test_when_the_block_read_back_is_not_the_proposed_one_the_edit_is_not_reported_as_applied(
    tmp_path: Path,
) -> None:
    tools = project(read_back=block_fixture("temporizador"))

    outcome, _, _, ui = run(tmp_path, tools=tools)

    assert outcome.status == "not_verified"
    assert "no quedó como se propuso" in ui.text
    assert "Edición aplicada" not in ui.text


def test_an_existing_project_in_tia_portal_is_compiled_before_it_is_read(tmp_path: Path) -> None:
    compiled: set[str] = set()
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    tools = project()
    flow = EditFlow(FakeModel(), tools, FakeUi(), settings, compiled)

    outcome = asyncio.run(flow.run(TEXT, target(existing=True)))

    assert outcome.status == "compiled"
    assert tools.names().index("compile_project") < tools.names().index("export_block")
    assert compiled == {target().project_path}


def test_the_block_can_be_given_by_name_instead_of_being_found_in_the_text(tmp_path: Path) -> None:
    outcome, _, _, _ = run(
        tmp_path, text="El retardo debe ser de 8 segundos", block_name="Motor_Retardo"
    )

    assert outcome.status == "compiled"


# ---------------------------------------------------------------- rendering and recognition


def test_the_differences_show_changed_added_and_removed_networks_and_new_variables() -> None:
    before = block_fixture("temporizador")
    after = copy.deepcopy(edit_fixture("quitar_red")["block"])
    after["interface"]["statics"].append({"name": "Aviso", "type": "BOOL"})
    after["networks"].append(
        {
            "title": "Aviso",
            "conditions": [{"instruction": "NO", "operand": "Motor"}],
            "outputs": [{"instruction": "COIL", "operand": "Aviso"}],
        }
    )
    diff = {
        "changed": [{"index": 2, "new_index": 2}],
        "added": [3],
        "removed": [3],
        "interface_changes": [
            {
                "section": "statics",
                "name": "Aviso",
                "change": "added",
                "before": None,
                "after": {"name": "Aviso", "type": "BOOL"},
            }
        ],
    }

    text = "\n".join(render_differences("tia", before, after, diff, "Se simplificó."))

    assert "Se simplificó." in text
    assert "Red 2" in text and "antes" in text and "después" in text
    assert "se quita" in text and "Retardo.Q" in text
    assert "nueva" in text and "COIL Aviso" in text
    assert "Aviso BOOL" in text
    # Only characters a redirected Windows console can print.
    text.encode("cp1252")


def test_scenario6_the_same_blocks_in_another_order_are_the_same_list(tmp_path: Path) -> None:
    # Measured: TIA Portal lists a block that was imported again after the others.
    class Reordering(FakeTools):
        async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
            result = await super().call(server, tool, arguments)
            if tool == "list_blocks" and "import_block" in self.names():
                result["blocks"].reverse()
            return result

    tools = Reordering(
        project_blocks=[block_fixture("temporizador"), block_fixture("arranque_paro")]
    )

    outcome, _, _, ui = run(tmp_path, tools=tools)

    assert outcome.status == "compiled", ui.text


def test_scenario6_a_block_that_appears_or_disappears_is_not_the_same_list(tmp_path: Path) -> None:
    class Growing(FakeTools):
        async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
            result = await super().call(server, tool, arguments)
            if tool == "list_blocks" and "import_block" in self.names():
                result["blocks"].append({"name": "Otro", "kind": "data_block", "language": "DB"})
            return result

    outcome, _, _, ui = run(tmp_path, tools=Growing(project_blocks=[block_fixture("temporizador")]))

    assert outcome.status == "not_verified"
    assert "lista de bloques" in ui.text
