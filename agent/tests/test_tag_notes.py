"""TESIS-TASK-C5-DOCUMENTAR-TAGS: agree the name and the comment of the tags wired to a block.

Story 1 (``label_tags``: tag by tag, as a manual instruction; nothing is written to the project):
  1. the whole walk of the log: 20 tags, their pin and instance, the table and the instruction;
  2. keep the name, skip a tag and cancel; 3. a name that is not valid or is in use;
  4. a tag that already had a note; 5. no calls, or calls read from the main block;
  6. Studio 5000 and a redirected output.
Story 2 (the memory follows the names the engineer applied by hand, when the project is read):
  1. the rename was applied; 2. it was not applied, or it is ambiguous; 3. the free signals
  after it.
"""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from typing import Any

import pytest

import plc_contract
from fakes import FakeModel, FakeTools, FakeUi
from plc_agent import memory, messages, router, tag_notes
from plc_agent.c5 import BlockTarget
from plc_agent.console import app
from plc_agent.console.views import Table
from plc_agent.core import Settings
from plc_agent.model import ROUTE_SYSTEM

FB = "Arranque_Estrella_Triangulo"
SENTENCE = "crea los comentarios de cada tag asignado al bloque"
REPO = Path(__file__).resolve().parents[2]


def tags(kind: str, first: int, count: int) -> list[str]:
    return [f"{kind}_{index:03d}" for index in range(first, first + count)]


def recorded(instance: str, first: int, platform: str = "tia", block: str = FB) -> dict[str, Any]:
    """A call the memory holds: five inputs and five outputs from ``first``."""
    operands = tags("DI", first, 5) + tags("DO", first, 5)
    names = [f"Entrada_{n}" for n in range(1, 6)] + [f"Salida_{n}" for n in range(1, 6)]
    return {
        "block": block,
        "instance": instance,
        "target_block": "Main" if platform == "tia" else "MainRoutine",
        "arguments": [
            {"parameter": name, "operand": operand}
            for name, operand in zip(names, operands, strict=True)
        ],
    }


def deduced(first: int, platform: str = "tia") -> dict[str, Any]:
    """A call read from the text of the main block: only its operands are known."""
    return {
        "block": FB,
        "instance": "",
        "target_block": "Main" if platform == "tia" else "MainRoutine",
        "arguments": [
            {"parameter": "", "operand": tag} for tag in tags("DI", first, 2) + tags("DO", first, 2)
        ],
        "deduced": True,
    }


def kept_memory(platform: str = "tia", calls: list[dict[str, Any]] | None = None) -> Any:
    """The project of the log: 12 DI, 12 DO, the FB and its two calls."""
    kept = memory.ProjectMemory()
    kept.description = "Siemens S7-1500, 12 DI y 12 DO"
    kept.tags = {"inputs": tags("DI", 0, 12), "outputs": tags("DO", 0, 12)}
    kept.record_block(FB, "Arranque estrella-triángulo de un motor", "created")
    if calls is None:
        calls = [recorded(f"{FB}_01", 0, platform), recorded("Bomba_Acido", 5, platform)]
    kept.mark_calls_recorded()
    for call in calls:
        kept.record_call(
            call["block"],
            call["instance"],
            call["target_block"],
            call["arguments"],
            call.get("deduced", False),
        )
    return kept


def target_of(kept: Any, platform: str = "tia") -> BlockTarget:
    extension = ".ap20" if platform == "tia" else ".ACD"
    return BlockTarget(
        platform=platform,
        project_path=f"D:/trabajo/ProyectoTest_1{extension}",
        input_tags=list(kept.tags["inputs"]),
        output_tags=list(kept.tags["outputs"]),
        used_tags=kept.used_operands(),
    )


def write_walk(
    kept: Any,
    answers: list[str],
    confirms: list[bool] | None = None,
    platform: str = "tia",
    block: str = FB,
    tools: FakeTools | None = None,
    pre: tuple[str, ...] = (),
    select: str = "",
    write: bool = True,
) -> tuple[tag_notes.TagNotesOutcome, FakeUi, FakeTools, BlockTarget]:
    """One walk of the engineer.

    ``pre`` answers what comes before the signals are chosen (which block), ``select`` chooses
    the signals (empty: all of them), ``answers`` are the names and comments, and the last
    answer says whether the result is written to the project. ``confirms`` answers the
    replacements of earlier notes.
    """
    ui = FakeUi(confirms=confirms or [], answers=[*pre, select, *answers, "1" if write else "2"])
    tools = tools or FakeTools()
    target = target_of(kept, platform)
    flow = tag_notes.TagNotesFlow(tools, ui, Settings(work_dir=Path("."), color=False))
    return asyncio.run(flow.run(target, block, kept)), ui, tools, target


def walk(
    kept: Any,
    answers: list[str],
    confirms: list[bool] | None = None,
    platform: str = "tia",
    block: str = FB,
    pre: tuple[str, ...] = (),
    select: str = "",
) -> tuple[tag_notes.TagNotesOutcome, FakeUi]:
    """A walk whose result the engineer does not want written to the project."""
    outcome, ui, tools, _ = write_walk(
        kept, answers, confirms, platform, block, pre=pre, select=select, write=False
    )
    assert tools.calls == []
    return outcome, ui


def result_table(ui: FakeUi) -> Table:
    return next(
        view
        for view in ui.views
        if isinstance(view, Table) and view.columns == messages.TAG_NOTES_COLUMNS
    )


# ================================================================ story 1: the memory


def test_story1_the_memory_keeps_the_notes_and_reads_a_file_without_them(tmp_path: Path) -> None:
    project = tmp_path / "ProyectoTest_1.ap20"
    project.touch()
    kept = kept_memory()
    kept.bind("tia", str(project))
    kept.save()
    file = memory.memory_file(project)
    old = json.loads(file.read_text(encoding="utf-8"))
    del old["tag_notes"]
    file.write_text(json.dumps(old), encoding="utf-8")

    loaded, _ = memory.load(str(project))
    assert loaded is not None and loaded.tag_notes == []

    loaded.record_tag_note(
        "DI_005", "Marcha_Bomba_Acido", "Marcha bomba de ácido", FB, "Bomba_Acido", "Entrada_1"
    )
    loaded.record_tag_note("DI_005", "Marcha_Bomba_Acido", "Otro", FB, "Bomba_Acido", "Entrada_1")
    loaded.save()

    notes = json.loads(file.read_text(encoding="utf-8"))["tag_notes"]
    assert len(notes) == 1
    assert {key: notes[0][key] for key in ("tag", "name", "comment", "block")} == {
        "tag": "DI_005",
        "name": "Marcha_Bomba_Acido",
        "comment": "Otro",
        "block": FB,
    }
    assert notes[0]["instance"] == "Bomba_Acido" and notes[0]["parameter"] == "Entrada_1"
    assert notes[0]["at"]


# ================================================================ story 1: the walk


def test_story1_scenario1_given_two_calls_then_the_twenty_tags_are_asked_in_order() -> None:
    kept = kept_memory()
    order = tags("DI", 0, 5) + tags("DO", 0, 5) + tags("DI", 5, 5) + tags("DO", 5, 5)
    answers = [text for tag in order for text in (f"Nombre_{tag}", f"Comentario de {tag}")]

    outcome, ui = walk(kept, answers)

    assert outcome.status == "agreed"
    assert [note["tag"] for note in kept.tag_notes] == order
    assert kept.tag_notes[5]["name"] == "Nombre_DO_000"
    assert kept.tag_notes[10] == {
        **kept.tag_notes[10],
        "tag": "DI_005",
        "comment": "Comentario de DI_005",
        "block": FB,
        "instance": "Bomba_Acido",
        "parameter": "Entrada_1",
    }
    # Before each tag: its instance, its pin and whether it is an input or an output.
    assert f"DI_005 · Bomba_Acido.Entrada_1 · entrada de {FB}" in ui.said
    assert f"DO_004 · {FB}_01.Salida_5 · salida de {FB}" in ui.said
    assert len(ui.questions) == 42
    assert ui.questions[-1] == messages.TAG_CONFIRM_WRITE
    table = result_table(ui)
    assert table.columns == ("Tag", "Nombre nuevo", "Comentario", "Conectado a")
    assert len(table.rows) == 20
    assert table.rows[10] == (
        "DI_005",
        "Nombre_DI_005",
        "Comentario de DI_005",
        "Bomba_Acido.Entrada_1",
    )
    assert ui.said[-1] == messages.TAG_NOTES_MANUAL["tia"]
    assert "Senales" in ui.said[-1] and "Comentario" in ui.said[-1]


def test_story1_a_tag_of_two_calls_is_asked_once_and_a_literal_is_not_a_tag() -> None:
    first = recorded("Uno", 0)
    second = recorded("Dos", 0)
    second["arguments"][1]["operand"] = "false"
    kept = kept_memory(calls=[first, second])

    outcome, ui = walk(kept, [""] * 20)

    assert outcome.status == "agreed"
    assert len(ui.questions) == 22
    # Enter takes the name the use of the signal gives: the instance and the pin.
    assert [note["name"] for note in kept.tag_notes[:2]] == ["Uno_Entrada_1", "Uno_Entrada_2"]


def test_story1_scenario2_keep_the_name_skip_and_cancel() -> None:
    kept = kept_memory()
    answers = [
        "Marcha",
        "Pulsador de marcha",
        "Paro",
        "Pulsador de paro",
        "DI_002",
        "Térmico del motor",
        "saltar",
        "cancelar",
    ]

    outcome, ui = walk(kept, answers)

    assert outcome.status == "cancelled"
    assert [(note["tag"], note["name"]) for note in kept.tag_notes] == [
        ("DI_000", "Marcha"),
        ("DI_001", "Paro"),
        ("DI_002", "DI_002"),
    ]
    assert kept.tag_notes[2]["comment"] == "Térmico del motor"
    table = result_table(ui)
    assert [row[0] for row in table.rows] == ["DI_000", "DI_001", "DI_002"]
    # A name that does not change is an empty cell.
    assert table.rows[2][1] == ""
    assert f"  DI_002 · — · Térmico del motor · {FB}_01.Entrada_3" in table.as_lines()
    # Nothing was written: the instruction to do it by hand closes the walk.
    assert ui.said[-1] == messages.TAG_NOTES_MANUAL["tia"]
    assert messages.TAG_NOTES_CANCELLED in ui.said


def test_story1_skip_also_works_in_the_comment_and_an_untouched_tag_is_not_a_note() -> None:
    kept = kept_memory(calls=[deduced(0)])

    outcome, _ = walk(kept, ["Marcha", "saltar", "", "", "Paro", "cancelar"])

    assert outcome.status == "cancelled"
    assert kept.tag_notes == []


def test_story1_scenario3_a_name_that_is_not_valid_or_in_use_is_asked_again() -> None:
    kept = kept_memory()

    outcome, ui = walk(
        kept, ["1Bomba", "DO_000", "Bomba_Acido_Marcha", "Marcha", "bomba_acido_marcha", "cancelar"]
    )

    assert messages.TAG_NAME_INVALID.format(name="1Bomba") in ui.said
    assert messages.TAG_NAME_IN_USE.format(name="DO_000") in ui.said
    # A name agreed in this walk is in use too, whatever its case.
    assert messages.TAG_NAME_IN_USE.format(name="bomba_acido_marcha") in ui.said
    assert [(note["tag"], note["name"]) for note in kept.tag_notes] == [
        ("DI_000", "Bomba_Acido_Marcha")
    ]
    assert outcome.status == "cancelled"


def test_story1_a_name_longer_than_forty_characters_is_not_valid() -> None:
    kept = kept_memory()

    walk(kept, ["A" * 41, "A" * 40, "", "cancelar"])

    assert kept.tag_notes[0]["name"] == "A" * 40


@pytest.mark.parametrize("confirmed", [True, False])
def test_story1_scenario4_a_note_that_exists_is_only_replaced_when_confirmed(
    confirmed: bool,
) -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])
    kept.record_tag_note("DI_005", "DI_005", "Marcha bomba ácido", FB, "Bomba_Acido", "Entrada_1")

    _, ui = walk(kept, ["", "Marcha de la bomba de ácido", "cancelar"], confirms=[confirmed])

    assert ui.questions.count(messages.TAG_CONFIRM_REPLACE) == 1
    said = ui.text
    assert "Marcha bomba ácido" in said and "Marcha de la bomba de ácido" in said
    expected = "Marcha de la bomba de ácido" if confirmed else "Marcha bomba ácido"
    assert [note["comment"] for note in kept.tag_notes] == [expected]
    assert result_table(ui).rows[0][2] == expected


def test_story1_scenario4_the_same_note_again_asks_for_no_confirmation() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])
    kept.record_tag_note("DI_005", "Marcha", "Marcha bomba ácido", FB, "Bomba_Acido", "Entrada_1")

    # Enter keeps the name that was agreed before.
    _, ui = walk(kept, ["", "Marcha bomba ácido", "cancelar"], confirms=[False])

    assert messages.TAG_CONFIRM_REPLACE not in ui.questions
    assert kept.tag_notes[0]["name"] == "Marcha"


def test_story1_scenario5_without_calls_it_is_said_and_the_call_is_suggested() -> None:
    kept = kept_memory(calls=[])

    outcome, ui = walk(kept, [])

    assert outcome.status == "nothing_to_label"
    assert ui.said == [messages.TAG_NOTES_NO_CALLS.format(block=FB, target="Main")]
    assert ui.questions == [] and kept.tag_notes == []


def test_story1_scenario5_a_deduced_call_says_the_parameter_is_not_known() -> None:
    kept = kept_memory(calls=[deduced(0)])

    outcome, ui = walk(kept, ["Marcha", "Pulsador de marcha", "cancelar"])

    assert f"DI_000 · en una llamada de {FB} en Main; parámetro no conocido" in ui.said
    assert kept.tag_notes[0]["instance"] == "" and kept.tag_notes[0]["parameter"] == ""
    assert result_table(ui).rows[0][3] == f"llamada de {FB}"
    assert outcome.status == "cancelled"


def test_story1_scenario6_studio_5000_as_plain_text() -> None:
    kept = kept_memory("logix", calls=[recorded("Bomba_Acido", 5, "logix")])

    _, ui = walk(kept, ["Marcha", "", "di_006", "Paro de la bomba", "cancelar"], platform="logix")

    lines = result_table(ui).as_lines()
    assert lines[1:] == [
        "  DI_005 · Marcha · — · Bomba_Acido.Entrada_1",
        "  DI_006 · — · Paro de la bomba · Bomba_Acido.Entrada_2",
    ]
    assert ui.said[-1] == messages.TAG_NOTES_MANUAL["logix"]
    assert "Controller Tags" in ui.said[-1] and "Description" in ui.said[-1]


def test_story1_the_block_is_the_one_asked_or_the_only_one_or_chosen() -> None:
    other = recorded("Valvula_1", 5, block="Valvula")
    kept = kept_memory(calls=[recorded("Motor_1", 0), other])

    # Named by the model, whatever its case.
    _, ui = walk(kept, ["cancelar"], block="valvula")
    assert any(line.startswith("DI_005 · Valvula_1.Entrada_1") for line in ui.said)

    # Not named and several blocks have calls: the engineer chooses by number.
    _, ui = walk(kept, ["cancelar"], block="", pre=("2",))
    assert ui.questions[0] == messages.ASK_TAG_NOTES_BLOCK
    assert any(line.startswith("DI_005 · Valvula_1.Entrada_1") for line in ui.said)

    # Not named and a single block has calls: that one.
    only = kept_memory(calls=[other])
    _, ui = walk(only, ["cancelar"], block="")
    assert any(line.startswith("DI_005 · Valvula_1.Entrada_1") for line in ui.said)

    # No choice: nothing is walked.
    outcome, ui = walk(kept, [""], block="")
    assert outcome.status == "cancelled" and len(ui.questions) == 1


# ================================================================ story 1: router and console


def test_story1_the_router_knows_the_intent_and_keeps_its_block() -> None:
    model = FakeModel(
        routes=[{"intent": "label_tags", "answer": "x", "block": FB, "equipment": ["a"]}]
    )

    route = router.route_request(model, SENTENCE, None, [])

    assert route == router.Route("label_tags", block=FB)
    assert "label_tags" in router.INTENTS and "label_tags" in messages.HISTORY_FLOWS
    assert '"label_tags"' in ROUTE_SYSTEM and SENTENCE in ROUTE_SYSTEM


def test_story1_the_model_is_told_the_agent_helps_to_agree_names_and_comments() -> None:
    assert "does not create or rename tags" not in ROUTE_SYSTEM
    assert "manual instruction" in ROUTE_SYSTEM


def own_project(work: Path, platform: str = "tia") -> Path:
    """The project of the log as a past session left it, with its two calls."""
    name = "ProyectoTest_1.ap20" if platform == "tia" else "ProyectoTest_1.ACD"
    path = work / "20261127-131500-01" / "iter-1" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    kept = kept_memory(platform)
    kept.bind(platform, str(path))
    kept.save()
    return path


def console(
    work: Path, lines: list[str], model: FakeModel, tools: FakeTools
) -> tuple[str, FakeTools]:
    pending = [*lines, "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        printed.append(prompt)
        return pending.pop(0)

    settings = Settings(work_dir=work, max_iterations=5, color=False)
    asyncio.run(app.run_console(model, tools, settings, read=read, write=printed.append))
    return "\n".join(printed), tools


def saved(path: Path) -> dict[str, Any]:
    return json.loads(memory.memory_file(path).read_text(encoding="utf-8"))


def label_route(block: str = FB) -> dict[str, Any]:
    return {"intent": "label_tags", "answer": "", "block": block, "equipment": []}


def test_story1_scenario1_the_sentence_of_the_log_walks_the_tags_without_any_mcp_tool(
    tmp_path: Path,
) -> None:
    path = own_project(tmp_path)
    tools = FakeTools()
    lines = [SENTENCE, str(path), "", "Marcha", "Pulsador de marcha", "cancelar", "2"]

    output, tools = console(tmp_path, lines, FakeModel(routes=[label_route()]), tools)

    assert tools.calls == []
    assert f"DI_000 · {FB}_01.Entrada_1 · entrada de {FB}" in output
    assert f"  DI_000 · Marcha · Pulsador de marcha · {FB}_01.Entrada_1" in output
    assert messages.TAG_NOTES_MANUAL["tia"] in output
    kept = saved(path)
    assert [note["tag"] for note in kept["tag_notes"]] == ["DI_000"]
    assert kept["exchanges"][-1]["intent"] == "label_tags"
    assert kept["exchanges"][-1]["result"] == "cancelled"


def test_story1_the_menu_does_not_change() -> None:
    assert sorted(app.MENU_ACTIONS) == [1, 2, 3, 4]
    assert "label_tags" not in [intent for intent, _ in app.MENU_ACTIONS.values()]


def test_story1_the_evaluation_harness_does_not_use_the_new_flow() -> None:
    sources = sorted((REPO / "eval" / "plc_eval").glob("*.py"))
    assert sources
    for source in sources:
        text = source.read_text(encoding="utf-8")
        assert "tag_notes" not in text and "plc_agent.router" not in text, source.name


# ================================================================ story 2: reconcile


def read_fixture(platform: str = "tia") -> dict[str, Any]:
    path = (
        Path(plc_contract.SCHEMAS_DIR)
        / "fixtures"
        / "read_project.output"
        / "valid"
        / f"{platform}.json"
    )
    return json.loads(path.read_text(encoding="utf-8"))


def structure_with(names: list[str], platform: str = "tia") -> dict[str, Any]:
    """What ``read_project`` returns, with these tags instead of the ones of the fixture."""
    structure = read_fixture(platform)
    sample = structure["tags"][0]
    structure["tags"] = [{**copy.deepcopy(sample), "name": name} for name in names]
    return structure


def renamed_memory() -> Any:
    kept = kept_memory()
    kept.record_tag_note(
        "DI_005", "Marcha_Bomba_Acido", "Marcha bomba de ácido", FB, "Bomba_Acido", "Entrada_1"
    )
    return kept


def project_tags(kept: Any, **renames: str) -> list[str]:
    names = [*kept.tags["inputs"], *kept.tags["outputs"]]
    return [renames.get(name, name) for name in names]


def test_story2_scenario1_given_the_rename_was_applied_then_the_memory_follows_it() -> None:
    kept = renamed_memory()
    structure = structure_with(project_tags(kept, DI_005="Marcha_Bomba_Acido"))

    found = tag_notes.reconcile(kept.data, structure)

    assert [(item.tag, item.name, item.status) for item in found] == [
        ("DI_005", "Marcha_Bomba_Acido", "renamed")
    ]
    assert kept.tags["inputs"][5] == "Marcha_Bomba_Acido" and "DI_005" not in kept.tags["inputs"]
    call = next(call for call in kept.calls if call["instance"] == "Bomba_Acido")
    assert call["arguments"][0] == {"parameter": "Entrada_1", "operand": "Marcha_Bomba_Acido"}
    assert kept.tag_notes[0]["tag"] == "Marcha_Bomba_Acido"
    assert kept.tag_notes[0]["comment"] == "Marcha bomba de ácido"
    # A second reading has nothing left to do.
    assert tag_notes.reconcile(kept.data, structure) == []


@pytest.mark.parametrize(
    ("renames", "extra", "status"),
    [
        ({}, [], "not_applied"),
        ({}, ["Marcha_Bomba_Acido"], "ambiguous"),
        ({"DI_005": "Otro_Nombre"}, [], "missing"),
    ],
)
def test_story2_scenario2_given_it_was_not_applied_or_is_ambiguous_then_nothing_changes(
    renames: dict[str, str], extra: list[str], status: str
) -> None:
    kept = renamed_memory()
    before = copy.deepcopy(kept.data)

    found = tag_notes.reconcile(kept.data, structure_with(project_tags(kept, **renames) + extra))

    assert [(item.tag, item.status) for item in found] == [("DI_005", status)]
    assert kept.data == before


def test_story2_a_note_that_keeps_the_name_or_a_memory_without_notes_is_left_alone() -> None:
    kept = kept_memory()
    kept.record_tag_note("DI_005", "DI_005", "Marcha", FB, "Bomba_Acido", "Entrada_1")
    assert tag_notes.reconcile(kept.data, structure_with(["Otro"])) == []
    assert tag_notes.reconcile(kept_memory().data, structure_with(["Otro"])) == []


def test_story2_scenario3_the_free_signals_after_the_rename_leave_out_the_ones_in_use() -> None:
    kept = renamed_memory()
    tag_notes.reconcile(kept.data, structure_with(project_tags(kept, DI_005="Marcha_Bomba_Acido")))

    target = BlockTarget(
        platform="tia",
        project_path="x.ap20",
        input_tags=list(kept.tags["inputs"]),
        output_tags=list(kept.tags["outputs"]),
        used_tags=kept.used_operands(),
    )

    free = target.free()
    assert free.input_tags == tags("DI", 10, 2) and free.output_tags == tags("DO", 10, 2)


def test_story2_scenario1_reading_the_project_says_the_rename_and_saves_it(tmp_path: Path) -> None:
    path = own_project(tmp_path)
    kept, _ = memory.load(str(path))
    assert kept is not None
    kept.record_tag_note(
        "DI_005", "Marcha_Bomba_Acido", "Marcha bomba de ácido", FB, "Bomba_Acido", "Entrada_1"
    )
    kept.record_tag_note("DI_006", "Paro_Bomba_Acido", "", FB, "Bomba_Acido", "Entrada_2")
    kept.save()
    structure = structure_with(project_tags(kept, DI_005="Marcha_Bomba_Acido"))
    tools = FakeTools(read_result=structure)

    output, tools = console(tmp_path, ["2", "", str(path)], FakeModel(), tools)

    assert messages.TAG_RENAMED.format(tag="DI_005", name="Marcha_Bomba_Acido") in output
    assert messages.TAG_RENAME_NOT_APPLIED.format(tag="DI_006", name="Paro_Bomba_Acido") in output
    after = saved(path)
    assert after["tags"]["inputs"][5] == "Marcha_Bomba_Acido"
    assert after["calls"][1]["arguments"][0]["operand"] == "Marcha_Bomba_Acido"
    assert after["tags"]["inputs"][6] == "DI_006"
    assert [note["tag"] for note in after["tag_notes"]] == ["Marcha_Bomba_Acido", "DI_006"]


def test_story2_scenario3_a_call_after_the_rename_is_wired_to_free_signals_only(
    tmp_path: Path,
) -> None:
    path = own_project(tmp_path)
    kept, _ = memory.load(str(path))
    assert kept is not None
    kept.tags = {"inputs": tags("DI", 0, 15), "outputs": tags("DO", 0, 15)}
    kept.record_tag_note("DI_005", "Marcha_Bomba_Acido", "", FB, "Bomba_Acido", "Entrada_1")
    kept.save()
    structure = structure_with(project_tags(kept, DI_005="Marcha_Bomba_Acido"))
    block = {
        "name": FB,
        "description": "Arranque estrella-triángulo de un motor",
        "interface": {
            "inputs": [{"name": f"Entrada_{n}", "type": "BOOL"} for n in range(1, 6)],
            "outputs": [{"name": f"Salida_{n}", "type": "BOOL"} for n in range(1, 6)],
            "statics": [],
        },
        "networks": [
            {
                "title": "Marcha",
                "conditions": [{"instruction": "NO", "operand": "Entrada_1"}],
                "outputs": [{"instruction": "COIL", "operand": "Salida_1"}],
            }
        ],
    }
    tools = FakeTools(read_result=structure, project_blocks=[block])
    route = {
        "intent": "call_block",
        "answer": "",
        "block": FB,
        "equipment": ["soda", "ácido", "agua"],
    }
    model = FakeModel(routes=[{"intent": "read", "answer": ""}, route])

    _, tools = console(
        tmp_path,
        ["lee el proyecto", str(path), "usa el bloque para tres bombas", "s"],
        model,
        tools,
    )

    added = [arguments for _, tool, arguments in tools.calls if tool == "add_block_call"]
    assert len(added) == 1
    operands = [argument["operand"] for argument in added[0]["arguments"]]
    assert operands == tags("DI", 10, 5) + tags("DO", 10, 5)


# ================================================================ the pin of a deduced call
# Found by the author with TIA Portal (2026-11-27): a project whose call was read from the text
# of the main block only said «parámetro no conocido». The text of the call holds the instance
# and the pin of every operand: they are read from it.

PINS = ["Marcha", "Paro", "Seta_Emergencia", "Termico_OK", "Rearme"]
COILS = ["Contactor_Linea", "Contactor_Estrella", "Contactor_Triangulo", "Motor_En_Marcha", "Fallo"]


def tia_call_source(instance: str, first: int, open_pin: str = "") -> str:
    """A network of our own in the shape TIA Portal exports a call (FlgNet): accesses and wires."""
    operands = dict(zip(PINS + COILS, tags("DI", first, 5) + tags("DO", first, 5), strict=True))
    operands.pop(open_pin, None)
    parts, wires = [], ['<Wire UId="40"><Powerrail/><NameCon UId="33" Name="en"/></Wire>']
    for uid, (pin, tag) in enumerate(operands.items(), start=21):
        parts.append(
            f'<Access Scope="GlobalVariable" UId="{uid}"><Symbol><Component Name="{tag}"/>'
            "</Symbol></Access>"
        )
        ends = [f'<IdentCon UId="{uid}"/>', f'<NameCon UId="33" Name="{pin}"/>']
        if pin in COILS:
            ends.reverse()
        wires.append(f'<Wire UId="{uid + 30}">{"".join(ends)}</Wire>')
    if open_pin:
        wires.append(
            f'<Wire UId="70"><OpenCon UId="71"/><NameCon UId="33" Name="{open_pin}"/></Wire>'
        )
    parameters = "".join(
        '<Parameter Name="{pin}" Section="{section}" Type="Bool"/>'.format(
            pin=pin, section="Input" if pin in PINS else "Output"
        )
        for pin in PINS + COILS
    )
    return (
        '<FlgNet xmlns="http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5">'
        f"<Parts>{''.join(parts)}"
        f'<Call UId="33"><CallInfo Name="{FB}" BlockType="FB">'
        f'<Instance Scope="GlobalVariable" UId="34"><Component Name="{instance}"/></Instance>'
        f"{parameters}</CallInfo></Call></Parts><Wires>{''.join(wires)}</Wires></FlgNet>"
    )


def main_export(platform: str, sources: list[str]) -> dict[str, Any]:
    first = 1 if platform == "tia" else 0
    return {
        "name": "Main" if platform == "tia" else "MainRoutine",
        "kind": "program" if platform == "tia" else "routine",
        "language": "LAD" if platform == "tia" else "RLL",
        "interface": None,
        "block": None,
        "networks": [
            {
                "index": first + position,
                "status": "unsupported",
                "reason": "La llamada a un bloque no está en el Ladder neutral.",
                "source": source,
            }
            for position, source in enumerate(sources)
        ],
        "errors": [],
    }


def star_delta() -> dict[str, Any]:
    return {
        "name": FB,
        "description": "Arranque estrella-triángulo de un motor",
        "interface": {
            "inputs": [{"name": pin, "type": "BOOL"} for pin in PINS],
            "outputs": [{"name": pin, "type": "BOOL"} for pin in COILS],
            "statics": [],
        },
        "networks": [
            {
                "title": "Marcha",
                "conditions": [{"instruction": "NO", "operand": "Marcha"}],
                "outputs": [{"instruction": "COIL", "operand": "Contactor_Linea"}],
            }
        ],
    }


def test_the_text_of_a_tia_portal_call_gives_the_instance_and_the_pin_of_each_operand() -> None:
    from plc_agent import calls

    exported = main_export("tia", ["<FlgNet/>", tia_call_source(f"{FB}_01", 0, open_pin="Rearme")])

    found = calls.read_calls("tia", exported, {})

    assert len(found) == 1
    assert found[0]["block"] == FB and found[0]["instance"] == f"{FB}_01"
    assert found[0]["arguments"][:2] == [
        {"parameter": "Marcha", "operand": "DI_000"},
        {"parameter": "Paro", "operand": "DI_001"},
    ]
    assert {"parameter": "Fallo", "operand": "DO_004"} in found[0]["arguments"]
    # A pin without a tag and the power rail are not arguments.
    assert [argument["parameter"] for argument in found[0]["arguments"]] == PINS[:4] + COILS


def test_the_text_of_a_studio_5000_call_gives_them_by_the_order_of_the_interface() -> None:
    from plc_agent import calls

    rung = f"{FB}(Bomba_Acido," + ",".join(tags("DI", 5, 5) + tags("DO", 5, 5)) + ");"
    interfaces = {FB: star_delta()["interface"]}

    found = calls.read_calls("logix", main_export("logix", ["NOP();", rung]), interfaces)

    assert len(found) == 1 and found[0]["instance"] == "Bomba_Acido"
    assert found[0]["arguments"][0] == {"parameter": "Marcha", "operand": "DI_005"}
    assert found[0]["arguments"][-1] == {"parameter": "Fallo", "operand": "DO_009"}
    # Operands that do not match the interface are never guessed.
    short = f"{FB}(Bomba_Acido,DI_005);"
    assert calls.read_calls("logix", main_export("logix", [short]), interfaces) == []
    assert calls.read_calls("tia", main_export("tia", ["esto no es XML"]), {}) == []


def deduced_project(work: Path, platform: str, recorded_calls: bool = True) -> Path:
    """A project whose memory only knows the operands of its call (read from the main block)."""
    name = "ProyectoTest_1.ap20" if platform == "tia" else "ProyectoTest_1.ACD"
    path = work / "20261127-131500-01" / "iter-1" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    call = {
        "block": FB,
        "instance": "",
        "target_block": "Main" if platform == "tia" else "MainRoutine",
        "arguments": [
            {"parameter": "", "operand": tag} for tag in tags("DI", 0, 5) + tags("DO", 0, 5)
        ],
        "deduced": True,
    }
    kept = kept_memory(platform, calls=[call])
    kept.bind(platform, str(path))
    kept.save()
    if not recorded_calls:
        file = memory.memory_file(path)
        old = json.loads(file.read_text(encoding="utf-8"))
        del old["calls"]
        file.write_text(json.dumps(old), encoding="utf-8")
    return path


@pytest.mark.parametrize("platform", ["tia", "logix"])
@pytest.mark.parametrize("recorded_calls", [True, False])
def test_a_call_read_from_the_main_block_shows_the_pin_of_each_tag(
    tmp_path: Path, platform: str, recorded_calls: bool
) -> None:
    path = deduced_project(tmp_path, platform, recorded_calls)
    main = "Main" if platform == "tia" else "MainRoutine"
    source = (
        tia_call_source(f"{FB}_01", 0)
        if platform == "tia"
        else f"{FB}({FB}_01," + ",".join(tags("DI", 0, 5) + tags("DO", 0, 5)) + ");"
    )
    tools = FakeTools(
        export_results={main: main_export(platform, [source])}, project_blocks=[star_delta()]
    )
    lines = [SENTENCE, str(path), "", "saltar", "DI_001", "Pulsador de paro", "cancelar", "2"]

    output, tools = console(tmp_path, lines, FakeModel(routes=[label_route()]), tools)

    assert f"DI_000 · {FB}_01.Marcha · entrada de {FB}" in output
    assert f"DI_001 · {FB}_01.Paro · entrada de {FB}" in output
    assert "parámetro no conocido" not in output
    assert f"  DI_001 · — · Pulsador de paro · {FB}_01.Paro" in output
    kept = saved(path)
    assert "deduced" not in kept["calls"][0]
    assert kept["calls"][0]["instance"] == f"{FB}_01"
    assert kept["calls"][0]["arguments"][5] == {"parameter": "Contactor_Linea", "operand": "DO_000"}
    assert kept["tag_notes"][0]["parameter"] == "Paro"
    assert set(tools.flow_names()) == {"export_block"}


def test_a_main_block_that_cannot_be_read_keeps_the_parameter_unknown(tmp_path: Path) -> None:
    path = deduced_project(tmp_path, "tia")
    error = {
        "platform": "tia",
        "location": {},
        "kind": "other",
        "message": "No se pudo exportar.",
        "original_message": "x",
    }
    tools = FakeTools(export_results={"Main": {**main_export("tia", []), "errors": [error]}})

    output, _ = console(
        tmp_path, [SENTENCE, str(path), "", "cancelar"], FakeModel(routes=[label_route()]), tools
    )

    assert f"DI_000 · en una llamada de {FB} en Main; parámetro no conocido" in output
    assert saved(path)["calls"][0]["deduced"] is True


# ================================================================ names by context, written
# Order of the author (2026-11-27): the agent proposes the name of each signal from its use
# (the instance and the pin it is wired to) and writes it in the project with ``update_tags``.


@pytest.mark.parametrize(
    ("instance", "parameter", "taken", "expected"),
    [
        ("Bomba_Acido", "Marcha", [], "Bomba_Acido_Marcha"),
        ("Bomba_Acido", "Marcha", ["bomba_acido_marcha"], "Bomba_Acido_Marcha_2"),
        # 40 characters at most: the pin is kept whole and the instance is cut.
        (f"{FB}_01", "Contactor_Triangulo", [], "Arranque_Estrella_Tr_Contactor_Triangulo"),
        ("Bomba Ácido", "Térmico OK", [], "Bomba_Acido_Termico_OK"),
        ("1_Bomba", "Marcha", [], "_1_Bomba_Marcha"),
        # A call read without its pins gives no name.
        ("", "", [], ""),
        ("Bomba_Acido", "", [], ""),
    ],
)
def test_the_name_of_a_signal_comes_from_its_instance_and_its_pin(
    instance: str, parameter: str, taken: list[str], expected: str
) -> None:
    name = tag_notes.suggest_name(instance, parameter, set(taken))

    assert name == expected
    assert not name or tag_notes.NAME_PATTERN.match(name)


def test_enter_takes_the_name_of_the_context_and_the_prompt_says_it() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])

    _, ui = walk(kept, ["", "", "cancelar"])

    assert ui.questions[1] == messages.ASK_TAG_NAME_SUGGESTED.format(
        name="Bomba_Acido_Entrada_1", tag="DI_005"
    )
    assert [(note["tag"], note["name"]) for note in kept.tag_notes] == [
        ("DI_005", "Bomba_Acido_Entrada_1")
    ]


def test_given_the_engineer_confirms_then_the_names_are_written_and_the_memory_follows() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])
    answers = ["", "Marcha de la bomba", "DI_006", "Paro de la bomba", "cancelar"]

    outcome, ui, tools, target = write_walk(kept, answers, [True])

    assert outcome.status == "written"
    assert tools.flow_names() == ["update_tags", "compile_project"]
    sent = tools.calls[0][2]
    assert sent["platform"] == "tia" and sent["project_path"] == target.project_path
    assert sent["tags"] == [
        {"name": "DI_005", "new_name": "Bomba_Acido_Entrada_1", "comment": "Marcha de la bomba"},
        {"name": "DI_006", "comment": "Paro de la bomba"},
    ]
    assert plc_contract.validate("update_tags.input", sent) == []
    # The memory and the target of the session use the name the project has now.
    assert kept.tags["inputs"][5] == "Bomba_Acido_Entrada_1"
    assert kept.calls[0]["arguments"][0]["operand"] == "Bomba_Acido_Entrada_1"
    assert [note["tag"] for note in kept.tag_notes] == ["Bomba_Acido_Entrada_1", "DI_006"]
    assert target.input_tags[5] == "Bomba_Acido_Entrada_1"
    assert "Bomba_Acido_Entrada_1" in target.used_tags and "DI_005" not in target.used_tags
    assert messages.TAG_NOTES_WRITTEN.format(renamed=1, commented=2) in ui.said
    assert messages.TAG_NOTES_MANUAL["tia"] not in ui.said


def test_given_nothing_changes_then_nothing_is_offered_to_be_written() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])
    kept.record_tag_note("DI_005", "DI_005", "", FB, "Bomba_Acido", "Entrada_1")

    outcome, ui, tools, _ = write_walk(kept, ["", "", "cancelar"], [True])

    assert messages.TAG_CONFIRM_WRITE not in ui.questions
    assert tools.calls == []


def test_in_studio_5000_the_description_is_written_and_the_name_is_a_manual_instruction() -> None:
    kept = kept_memory("logix", calls=[recorded("Bomba_Acido", 5, "logix")])

    outcome, ui, tools, target = write_walk(
        kept, ["", "Marcha de la bomba", "cancelar"], [True], platform="logix"
    )

    assert outcome.status == "written"
    assert tools.flow_names() == ["update_tags", "compile_project"]
    # The tag keeps its name in the project, and so it does in the memory.
    assert kept.tags["inputs"][5] == "DI_005" and kept.tag_notes[0]["tag"] == "DI_005"
    assert target.input_tags[5] == "DI_005"
    manual = next(
        view
        for view in ui.views
        if isinstance(view, Table) and view.columns == messages.NOT_CREATED_COLUMNS
    )
    assert manual.rows[0][0] == "DI_005" and "Bomba_Acido_Entrada_1" in manual.rows[0][1]
    assert messages.TAG_NOTES_WRITTEN.format(renamed=0, commented=1) in ui.said


def test_given_the_platform_rejects_a_tag_then_its_error_is_shown_and_it_is_not_renamed() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])
    error = {
        "platform": "tia",
        "location": {},
        "kind": "other",
        "message": "TIA Portal no actualizó el tag DI_005.",
        "original_message": "The name is already used.",
    }
    tools = FakeTools(tag_errors={"DI_005": error})

    outcome, ui, tools, _ = write_walk(kept, ["", "", "cancelar"], [True], tools=tools)

    assert outcome.status == "not_written"
    assert "TIA Portal no actualizó el tag DI_005." in ui.text
    assert kept.tags["inputs"][5] == "DI_005" and kept.tag_notes[0]["tag"] == "DI_005"
    assert tools.flow_names() == ["update_tags"]


def test_given_the_project_does_not_compile_after_writing_then_the_errors_are_shown() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])
    failure = {
        "platform": "tia",
        "location": {"block": "Main", "network": 2},
        "kind": "syntax",
        "message": "El compilador de TIA Portal rechazó la lógica del bloque.",
        "original_message": "Tag DI_005 not defined.",
    }
    tools = FakeTools(compile_results=[[failure]])

    outcome, ui, _, _ = write_walk(kept, ["", "", "cancelar"], [True], tools=tools)

    assert outcome.status == "not_compiled"
    assert "Tag DI_005 not defined." in ui.text


def test_the_console_writes_the_names_and_the_memory_file_keeps_them(tmp_path: Path) -> None:
    path = own_project(tmp_path)
    lines = [SENTENCE, str(path), "", "", "Pulsador de marcha", "cancelar", "1"]

    output, tools = console(tmp_path, lines, FakeModel(routes=[label_route()]), FakeTools())

    assert tools.flow_names() == ["update_tags", "compile_project"]
    name = f"{FB}_01_Entrada_1"
    assert messages.TAG_NOTES_WRITTEN.format(renamed=1, commented=1) in output
    kept = saved(path)
    assert kept["tags"]["inputs"][0] == name
    assert kept["calls"][0]["arguments"][0]["operand"] == name
    assert kept["tag_notes"][0]["tag"] == name
    assert kept["exchanges"][-1]["result"] == "written"


def test_the_model_is_told_the_agent_writes_names_and_comments() -> None:
    assert "update_tags" not in ROUTE_SYSTEM  # the model routes; code calls the tool
    assert "writes them in the project" in ROUTE_SYSTEM


# ================================================================ the session of the author
# Found by the author in a real session (2026-11-27): (1) the folder written after option 2 was
# asked for again; (2) there was no step to leave signals out; (3) an Enter answered «¿Escribo…?»
# as a no and nothing was written.


def selection(ui: FakeUi) -> Table:
    return next(
        view
        for view in ui.views
        if isinstance(view, Table) and view.columns == messages.TAG_SELECT_COLUMNS
    )


def test_the_signals_are_listed_with_their_pin_and_their_name_before_the_walk() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])

    _, ui = walk(kept, ["cancelar"])

    table = selection(ui)
    assert len(table.rows) == 10
    assert table.rows[0] == ("1", "DI_005", "Bomba_Acido.Entrada_1", "Bomba_Acido_Entrada_1")
    assert table.rows[9] == ("10", "DO_009", "Bomba_Acido.Salida_5", "Bomba_Acido_Salida_5")
    assert ui.questions[0] == messages.ASK_TAG_SELECTION


def test_given_some_numbers_then_only_those_signals_are_walked() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])

    outcome, ui, tools, _ = write_walk(kept, [""] * 6, select="1, 3-4")

    # Three notes, and once written each one carries the name its tag has in the project.
    assert [note["parameter"] for note in outcome.notes] == ["Entrada_1", "Entrada_3", "Entrada_4"]
    assert not any(line.startswith("DI_006 ·") for line in ui.said)
    sent = tools.calls[0][2]["tags"]
    assert [tag["name"] for tag in sent] == ["DI_005", "DI_007", "DI_008"]


@pytest.mark.parametrize("wrong", ["0", "11", "3-1", "uno", "1;2"])
def test_a_selection_that_is_not_in_the_list_is_said_and_asked_again(wrong: str) -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])

    outcome, ui = walk(kept, ["2", "cancelar"], select=wrong)

    assert messages.TAG_SELECTION_INVALID.format(answer=wrong, count=10) in ui.said
    assert any(line.startswith("DI_006 ·") for line in ui.said)
    assert not any(line.startswith("DI_005 ·") for line in ui.said)
    assert outcome.status == "cancelled"


def test_the_walk_can_be_cancelled_when_the_signals_are_chosen() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])

    outcome, ui = walk(kept, [], select="cancelar")

    assert outcome.status == "cancelled" and kept.tag_notes == []
    assert len(ui.questions) == 1


def test_an_enter_never_answers_whether_the_project_is_written() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])
    ui = FakeUi(confirms=[], answers=["1", "", "", "", "x", "1"])
    tools = FakeTools()
    flow = tag_notes.TagNotesFlow(tools, ui, Settings(work_dir=Path("."), color=False))

    outcome = asyncio.run(flow.run(target_of(kept), FB, kept))

    # The empty answer and the one that is not an option are asked again; the third one writes.
    assert ui.questions.count(messages.TAG_CONFIRM_WRITE) == 3
    assert outcome.status == "written"
    assert tools.flow_names() == ["update_tags", "compile_project"]


def test_without_an_answer_nothing_is_written_and_it_is_said() -> None:
    kept = kept_memory(calls=[recorded("Bomba_Acido", 5)])
    ui = FakeUi(confirms=[], answers=["1", "", ""])
    tools = FakeTools()
    flow = tag_notes.TagNotesFlow(tools, ui, Settings(work_dir=Path("."), color=False))

    outcome = asyncio.run(flow.run(target_of(kept), FB, kept))

    assert outcome.status == "agreed" and tools.calls == []
    assert messages.TAG_WRITE_NOT_ANSWERED in ui.said
    assert ui.said[-1] == messages.TAG_NOTES_MANUAL["tia"]


@pytest.mark.parametrize("quoted", [False, True])
def test_the_folder_written_after_the_read_option_opens_the_project(
    tmp_path: Path, quoted: bool
) -> None:
    path = own_project(tmp_path)
    folder = f'"{path.parent}"' if quoted else str(path.parent)

    output, tools = console(tmp_path, ["2", folder], FakeModel(), FakeTools())

    assert messages.ASK_PROJECT_PATH not in output
    assert messages.PROJECT_FOUND_IN_FOLDER.format(path=path, platform="TIA Portal") in output
    assert tools.flow_names() == ["read_project"]
