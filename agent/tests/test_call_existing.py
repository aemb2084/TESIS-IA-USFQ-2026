"""TESIS-TASK-C5-LLAMAR-EXISTENTE: call a block that exists from the main block, once per equipment.

Story 1 (call an existing FB/AOI, ``call_block``):
  1. the case of the log: one call exists, two pieces of equipment, one call is added;
  2. no call exists: two calls, two instances, no input twice; 3. the block does not exist or is
  not an FB/AOI; 4. the engineer does not confirm; 5. not enough signals; 6. Studio 5000 with a
  project of the engineer: the rungs are given as text.
Story 2 (a new call is only wired to free signals):
  1. a second block in the same session; 2. a project opened again with its memory; 3. a memory
  from before 0.32.0, without ``calls``; 4. the evaluation harness does not change.
Story 3 (what can be done when the block is not found):
  1. «bloque principal» is the main block; 2. the message lists the blocks, the main block and
  how to ask; 3. the correction of the log is offered as a call.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from fakes import COMPILER_ERROR, FakeModel, FakeTools, FakeUi, block_fixture
from plc_agent import calls, memory, messages, router
from plc_agent.c2 import main_block
from plc_agent.c4 import EditFlow
from plc_agent.c5 import BlockTarget, C5Flow, call_arguments
from plc_agent.console import app
from plc_agent.core import Settings
from plc_agent.model import _route_format

FB = "Arranque_Estrella_Triangulo"
FIRST = (
    "ahora integra el arranque estrella triángulo de dos motores, "
    "uno de soda caustica y otro de ácido"
)
SECOND = (
    "no deseo editar el bloque deseo que lo coloques en el bloque principal "
    "para arrancar dos bombas"
)
EQUIPMENT = ("soda cáustica", "ácido")
INSTANCE_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")


def tags(kind: str, first: int, count: int) -> list[str]:
    return [f"{kind}_{index:03d}" for index in range(first, first + count)]


def star_delta(inputs: int = 5, outputs: int = 5) -> dict[str, Any]:
    """An FB of our own with BOOL inputs and outputs only."""
    return {
        "name": FB,
        "description": "Arranque estrella-triángulo de un motor",
        "interface": {
            "inputs": [{"name": f"Entrada_{n}", "type": "BOOL"} for n in range(1, inputs + 1)],
            "outputs": [{"name": f"Salida_{n}", "type": "BOOL"} for n in range(1, outputs + 1)],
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


def recorded(instance: str, first: int, width: int = 5, platform: str = "tia") -> dict[str, Any]:
    """A call the memory holds: the block wired to ``width`` inputs and outputs from ``first``."""
    operands = tags("DI", first, width) + tags("DO", first, width)
    names = [f"Entrada_{n}" for n in range(1, width + 1)] + [
        f"Salida_{n}" for n in range(1, width + 1)
    ]
    return {
        "block": FB,
        "instance": instance,
        "target_block": "Main" if platform == "tia" else "MainRoutine",
        "arguments": [
            {"parameter": name, "operand": operand}
            for name, operand in zip(names, operands, strict=True)
        ],
        "at": "2026-11-27T13:16:59",
    }


def main_export(platform: str, sources: list[str]) -> dict[str, Any]:
    """What ``export_block`` returns for the main block: every network outside the model."""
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


# Text of our own, in the shape each platform writes a call (no manufacturer file).
TIA_CALL = (
    f'<Red><Llamada Name="{FB}"/><Instancia Name="{FB}_01"/>'
    + "".join(f'<Operando Name="{tag}"/>' for tag in tags("DI", 0, 5) + tags("DO", 0, 5))
    + "</Red>"
)
LOGIX_CALL = f"{FB}({FB}_01," + ",".join(tags("DI", 0, 5) + tags("DO", 0, 5)) + ");"


def where(
    platform: str = "tia",
    used: list[str] | None = None,
    inputs: int = 12,
    outputs: int = 12,
    existing: bool = False,
) -> BlockTarget:
    extension = ".ap20" if platform == "tia" else ".ACD"
    return BlockTarget(
        platform=platform,
        project_path=f"D:/trabajo/ProyectoTest_1{extension}",
        input_tags=[] if existing else tags("DI", 0, inputs),
        output_tags=[] if existing else tags("DO", 0, outputs),
        existing=existing,
        used_tags=list(used or []),
    )


def operands_of(call: dict[str, Any]) -> list[str]:
    return [argument["operand"] for argument in call["arguments"]]


def used_by(*kept: dict[str, Any]) -> list[str]:
    return [operand for call in kept for operand in operands_of(call)]


def added(tools: FakeTools) -> list[dict[str, Any]]:
    return [arguments for _, tool, arguments in tools.calls if tool == "add_block_call"]


def run_calls(
    tmp_path: Path,
    tools: FakeTools | None = None,
    ui: FakeUi | None = None,
    target: BlockTarget | None = None,
    block: str = FB,
    equipment: tuple[str, ...] = EQUIPMENT,
    kept: list[dict[str, Any]] | None = None,
    text: str = FIRST,
) -> tuple[calls.CallOutcome, FakeTools, FakeUi]:
    tools = tools or FakeTools(project_blocks=[star_delta()])
    ui = ui or FakeUi()
    kept = kept or []
    target = target or where(used=used_by(*kept))
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    flow = calls.CallFlow(tools, ui, settings)
    outcome = asyncio.run(flow.run(text, target, block, equipment, kept))
    return outcome, tools, ui


# ================================================================ pure functions


def test_free_tags_keep_the_order_of_the_project_and_leave_out_the_used_ones() -> None:
    assert calls.free_tags(tags("DI", 0, 4), ["di_001", "DO_000"]) == ["DI_000", "DI_002", "DI_003"]


def test_the_free_target_wires_a_call_after_the_signals_in_use() -> None:
    target = where(used=tags("DI", 0, 5) + tags("DO", 0, 5))

    arguments, unconnected = call_arguments(star_delta(), target.free())

    assert [argument["operand"] for argument in arguments] == tags("DI", 5, 5) + tags("DO", 5, 5)
    assert unconnected == []


@pytest.mark.parametrize(("needed", "existing", "expected"), [(2, 1, 1), (2, 0, 2), (1, 2, 0)])
def test_only_the_calls_that_are_missing_are_added(
    needed: int, existing: int, expected: int
) -> None:
    assert calls.missing_calls(needed, existing) == expected


@pytest.mark.parametrize(
    ("equipment", "text", "expected"),
    [
        ("ácido", FIRST, "Motor_Acido"),
        ("soda cáustica", FIRST, "Motor_Soda_Caustica"),
        ("ácido", SECOND, "Bomba_Acido"),
        ("bomba de ácido", "úsalo dos veces", "Bomba_Acido"),
        ("ácido", "úsalo dos veces", "Arranque_Estrella_Triangulo_Acido"),
    ],
)
def test_the_instance_is_named_after_the_equipment(
    equipment: str, text: str, expected: str
) -> None:
    assert calls.instance_name(FB, equipment, text, set()) == expected


def test_an_instance_name_never_repeats_one_that_exists_and_fits_the_contract() -> None:
    taken = {"motor_acido", "motor_acido_2"}

    assert calls.instance_name(FB, "ácido", FIRST, taken) == "Motor_Acido_3"
    long_name = calls.instance_name(FB, "soda cáustica concentrada al 50 %", "úsalo", set())
    assert INSTANCE_PATTERN.match(long_name)
    assert INSTANCE_PATTERN.match(calls.instance_name(FB, "2 norte", "úsalo", set()))


def test_an_equipment_without_a_name_gets_the_next_number_of_the_block() -> None:
    assert calls.instance_name(FB, "", FIRST, {f"{FB}_01".lower()}) == f"{FB}_02"


@pytest.mark.parametrize(("platform", "source"), [("tia", TIA_CALL), ("logix", LOGIX_CALL)])
def test_story2_scenario3_the_tags_of_a_call_are_read_from_the_text_of_the_main_block(
    platform: str, source: str
) -> None:
    target = "Main" if platform == "tia" else "MainRoutine"

    found = calls.deduce_calls(
        main_export(platform, [source]), target, [FB], tags("DI", 0, 12) + tags("DO", 0, 12)
    )

    assert len(found) == 1
    assert found[0]["block"] == FB and found[0]["target_block"] == target
    assert found[0]["deduced"] is True
    assert operands_of(found[0]) == tags("DI", 0, 5) + tags("DO", 0, 5)


def test_a_tag_is_only_found_as_a_whole_word() -> None:
    export = main_export("logix", ["Otro_AOI(Inst,DI_0010,XDI_002,DI_003);"])

    found = calls.deduce_calls(export, "MainRoutine", [FB], tags("DI", 0, 12))

    assert operands_of(found[0]) == ["DI_003"]
    assert found[0]["block"] == ""


def test_a_network_without_tags_or_blocks_is_not_a_call() -> None:
    assert calls.deduce_calls(main_export("tia", ["<Red/>"]), "Main", [FB], tags("DI", 0, 4)) == []


# ================================================================ story 2: the memory


def test_story2_the_memory_keeps_every_call_and_its_operands(tmp_path: Path) -> None:
    project = tmp_path / "ProyectoTest_1.ap20"
    kept = memory.ProjectMemory()
    kept.bind("tia", str(project))
    call = recorded(f"{FB}_01", 0)
    kept.record_call(call["block"], call["instance"], call["target_block"], call["arguments"])
    kept.save()

    loaded, _ = memory.load(str(project))

    assert loaded is not None and loaded.calls_recorded
    assert len(loaded.calls) == 1
    assert {key: loaded.calls[0][key] for key in ("block", "instance", "target_block")} == {
        "block": FB,
        "instance": f"{FB}_01",
        "target_block": "Main",
    }
    assert loaded.calls[0]["arguments"] == call["arguments"] and loaded.calls[0]["at"]
    assert loaded.used_operands() == tags("DI", 0, 5) + tags("DO", 0, 5)


def test_story2_a_memory_from_before_the_calls_is_read_and_says_it_has_no_record(
    tmp_path: Path,
) -> None:
    project = tmp_path / "ProyectoTest_1.ap20"
    kept = memory.ProjectMemory()
    kept.bind("tia", str(project))
    kept.save()
    file = memory.memory_file(project)
    old = json.loads(file.read_text(encoding="utf-8"))
    del old["calls"]
    file.write_text(json.dumps(old), encoding="utf-8")

    loaded, damaged = memory.load(str(project))

    assert damaged is None and loaded is not None
    assert loaded.calls == [] and not loaded.calls_recorded
    assert memory.ProjectMemory().calls_recorded  # a new memory knows it has none


# ================================================================ story 2: C5


def c5(tmp_path: Path, target: BlockTarget) -> tuple[C5Flow, FakeTools]:
    tools = FakeTools()
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    flow = C5Flow(FakeModel(), tools, FakeUi(), settings)
    asyncio.run(flow.run("Crea un bloque de arranque y paro con retardo", target))
    return flow, tools


def test_story2_scenario1_a_second_block_is_wired_after_the_signals_of_the_first(
    tmp_path: Path,
) -> None:
    flow, tools = c5(tmp_path, where(used=tags("DI", 0, 5) + tags("DO", 0, 5)))

    call = added(tools)[0]
    assert operands_of(call) == ["DI_005", "DI_006", "DO_005"]
    assert flow.call == {
        "block": "Motor_Retardo",
        "instance": "Motor_Retardo_01",
        "target_block": "Main",
        "arguments": call["arguments"],
    }


def test_story2_scenario4_the_first_call_of_a_new_project_is_the_one_of_0_31_0(
    tmp_path: Path,
) -> None:
    _, tools = c5(tmp_path, where())

    assert added(tools) == [
        {
            "platform": "tia",
            "project_path": "D:/trabajo/ProyectoTest_1.ap20",
            "target_block": "Main",
            "block_name": "Motor_Retardo",
            "instance_name": "Motor_Retardo_01",
            "arguments": [
                {"parameter": "Arranque", "operand": "DI_000"},
                {"parameter": "Paro", "operand": "DI_001"},
                {"parameter": "Motor", "operand": "DO_000"},
            ],
        }
    ]
    # The harness drives this flow: it asks the platform for nothing new.
    assert tools.names("tia") == [
        "list_blocks",
        "import_block",
        "compile_project",
        "add_block_call",
        "compile_project",
    ]


# ================================================================ story 1: the flow


def test_story1_scenario1_given_one_call_exists_then_one_is_added_for_the_second_equipment(
    tmp_path: Path,
) -> None:
    outcome, tools, ui = run_calls(tmp_path, kept=[recorded(f"{FB}_01", 0)])

    assert outcome.status == "compiled"
    assert len(added(tools)) == 1
    call = added(tools)[0]
    assert call["target_block"] == "Main" and call["block_name"] == FB
    assert "Acido" in call["instance_name"]
    assert operands_of(call) == tags("DI", 5, 5) + tags("DO", 5, 5)
    assert tools.names("tia").count("compile_project") == 1
    # The plan is shown before anything is added: the existing call is the first equipment.
    plan = next(view for view in ui.views if view.columns == messages.CALL_PLAN_COLUMNS)
    assert [(row[0], row[1], row[2]) for row in plan.rows] == [
        ("soda cáustica", f"{FB}_01", messages.CALL_STATE_EXISTING),
        ("ácido", "Motor_Acido", messages.CALL_STATE_NEW),
    ]
    assert plan.rows[0][3] == ", ".join(tags("DI", 0, 5))
    assert plan.rows[1][3] == ", ".join(tags("DI", 5, 5))
    assert plan.rows[1][4] == ", ".join(tags("DO", 5, 5))
    assert ui.questions == [messages.CONFIRM_CALLS]
    # After it, the table Parámetro · Operando of the new call.
    wiring = next(view for view in ui.views if view.columns == messages.CALL_COLUMNS)
    assert wiring.rows[0] == ("Entrada_1", "DI_005")
    assert outcome.calls == [
        {
            "block": FB,
            "instance": "Motor_Acido",
            "target_block": "Main",
            "arguments": call["arguments"],
        }
    ]


def test_story1_scenario2_given_no_call_exists_then_two_calls_share_no_signal(
    tmp_path: Path,
) -> None:
    outcome, tools, _ = run_calls(tmp_path)

    first, second = added(tools)
    assert outcome.status == "compiled"
    assert first["instance_name"] != second["instance_name"]
    assert not set(operands_of(first)) & set(operands_of(second))
    assert operands_of(first) == tags("DI", 0, 5) + tags("DO", 0, 5)
    assert operands_of(second) == tags("DI", 5, 5) + tags("DO", 5, 5)
    assert tools.names("tia").count("compile_project") == 1


def test_story1_in_studio_5000_the_calls_go_to_the_main_routine(tmp_path: Path) -> None:
    outcome, tools, _ = run_calls(tmp_path, target=where("logix"))

    assert outcome.status == "compiled"
    assert [call["target_block"] for call in added(tools)] == ["MainRoutine", "MainRoutine"]
    assert all(call["platform"] == "logix" for call in added(tools))


@pytest.mark.parametrize("name", ["Bloque_Que_No_Existe", "Main"])
def test_story1_scenario3_given_the_block_is_not_an_fb_of_the_project_then_nothing_is_called(
    tmp_path: Path, name: str
) -> None:
    tools = FakeTools(
        project_blocks=[star_delta()], export_results={"Main": main_export("tia", [])}
    )

    outcome, tools, ui = run_calls(tmp_path, tools=tools, block=name)

    assert outcome.status == "not_found"
    assert added(tools) == [] and "compile_project" not in tools.names("tia")
    assert messages.CALL_BLOCK_NOT_FOUND.format(names=FB) in ui.text


def test_story1_scenario4_given_the_engineer_says_no_then_nothing_is_added(tmp_path: Path) -> None:
    outcome, tools, ui = run_calls(tmp_path, ui=FakeUi(confirms=[False]))

    assert outcome.status == "cancelled"
    assert added(tools) == [] and "compile_project" not in tools.names("tia")
    assert messages.CALLS_CANCELLED in ui.text


def test_story1_scenario5_given_too_few_signals_then_the_plan_and_the_summary_say_what_is_left(
    tmp_path: Path,
) -> None:
    target = where(inputs=7, outputs=12, used=tags("DI", 0, 5) + tags("DO", 0, 5))
    said_before: list[str] = []

    class Watching(FakeUi):
        def confirm(self, question: str) -> bool:
            said_before.extend(self.said)
            return super().confirm(question)

    outcome, tools, ui = run_calls(
        tmp_path, ui=Watching(), target=target, kept=[recorded(f"{FB}_01", 0)]
    )

    left = "Entrada_3, Entrada_4, Entrada_5"
    assert outcome.status == "compiled"
    assert any(left in line for line in said_before)
    after = ui.said[len(said_before) :]
    assert messages.CALL_UNCONNECTED.format(names=left) in after
    assert operands_of(added(tools)[0])[:5] == ["DI_005", "DI_006", "false", "false", "false"]


def test_story1_scenario6_in_a_logix_project_of_the_engineer_the_rungs_are_given_as_text(
    tmp_path: Path,
) -> None:
    outcome, tools, ui = run_calls(tmp_path, target=where("logix", existing=True))

    assert outcome.status == "manual"
    assert added(tools) == [] and "compile_project" not in tools.names("logix")
    rungs = [line for line in ui.said if f"{FB}(" in line]
    assert len(rungs) == 2
    assert "Motor_Soda_Caustica" in rungs[0] and "Motor_Acido" in rungs[1]
    assert "<Entrada_1>" in rungs[0]


def test_story1_given_the_calls_already_exist_then_it_is_said_and_nothing_is_added(
    tmp_path: Path,
) -> None:
    kept = [recorded(f"{FB}_01", 0), recorded("Motor_Acido", 5)]

    outcome, tools, ui = run_calls(tmp_path, kept=kept)

    assert outcome.status == "already_called"
    assert added(tools) == []
    assert messages.CALLS_ALREADY_THERE.format(block=FB, target="Main", count=2) in ui.text


def test_story1_given_the_project_does_not_compile_then_the_errors_are_shown(
    tmp_path: Path,
) -> None:
    tools = FakeTools(project_blocks=[star_delta()], compile_results=[[COMPILER_ERROR]])

    outcome, tools, ui = run_calls(tmp_path, tools=tools)

    assert outcome.status == "not_compiled"
    assert len(outcome.calls) == 2  # the calls are in the project and are recorded
    assert COMPILER_ERROR["original_message"] in ui.text


def test_story1_without_a_block_name_the_only_fb_of_the_project_is_used(tmp_path: Path) -> None:
    outcome, tools, _ = run_calls(tmp_path, block="", equipment=(), text=SECOND)

    assert outcome.status == "compiled"
    assert [call["block_name"] for call in added(tools)] == [FB]
    assert added(tools)[0]["instance_name"] == f"{FB}_01"


# ================================================================ story 1: the router


def test_story1_the_router_knows_the_new_intent_and_keeps_the_equipment() -> None:
    answer = {"intent": "call_block", "answer": "", "block": FB, "equipment": list(EQUIPMENT)}

    route = router.route_request(FakeModel(routes=[answer]), FIRST, None, [])

    assert "call_block" in router.INTENTS and "call_block" in messages.HISTORY_FLOWS
    assert route == router.Route("call_block", block=FB, equipment=EQUIPMENT)


def test_story1_any_other_intent_has_no_equipment() -> None:
    answer = {"intent": "edit", "answer": "", "block": FB, "equipment": ["ácido"]}

    route = router.route_request(FakeModel(routes=[answer]), FIRST, None, [])

    assert route == router.Route("edit")


def test_story1_the_output_format_of_the_router_has_the_equipment() -> None:
    schema = _route_format()

    assert schema["required"] == ["intent", "answer", "block", "equipment"]
    assert schema["properties"]["equipment"] == {"type": "array", "items": {"type": "string"}}


# ================================================================ the console


def own_project(work: Path, platform: str = "tia", with_calls: bool = True) -> Path:
    """The project of the log as a past session left it: 12 DI, 12 DO, the FB and its call."""
    name = "ProyectoTest_1.ap20" if platform == "tia" else "ProyectoTest_1.ACD"
    path = work / "20261127-131500-01" / "iter-1" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    kept = memory.ProjectMemory()
    kept.description = "Siemens S7-1500, 12 DI y 12 DO"
    kept.tags = {"inputs": tags("DI", 0, 12), "outputs": tags("DO", 0, 12)}
    kept.record_block(FB, "Arranque estrella-triángulo de un motor", "created")
    call = recorded(f"{FB}_01", 0, platform=platform)
    kept.record_call(call["block"], call["instance"], call["target_block"], call["arguments"])
    kept.bind(platform, str(path))
    kept.save()
    if not with_calls:
        file = memory.memory_file(path)
        old = json.loads(file.read_text(encoding="utf-8"))
        del old["calls"]
        file.write_text(json.dumps(old), encoding="utf-8")
    return path


def console(
    work: Path, lines: list[str], model: FakeModel, tools: FakeTools
) -> tuple[str, FakeTools, FakeModel]:
    pending = [*lines, "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        printed.append(prompt)
        return pending.pop(0)

    settings = Settings(work_dir=work, max_iterations=5, color=False)
    asyncio.run(app.run_console(model, tools, settings, read=read, write=printed.append))
    return "\n".join(printed), tools, model


def call_route(equipment: tuple[str, ...] = EQUIPMENT) -> dict[str, Any]:
    return {"intent": "call_block", "answer": "", "block": FB, "equipment": list(equipment)}


def saved(path: Path) -> dict[str, Any]:
    return json.loads(memory.memory_file(path).read_text(encoding="utf-8"))


def test_story1_scenario1_the_request_of_the_log_adds_one_call_and_the_memory_keeps_it(
    tmp_path: Path,
) -> None:
    path = own_project(tmp_path)
    tools = FakeTools(project_blocks=[star_delta()])

    output, tools, _ = console(
        tmp_path, [FIRST, str(path), "s"], FakeModel(routes=[call_route()]), tools
    )

    assert len(added(tools)) == 1
    assert operands_of(added(tools)[0]) == tags("DI", 5, 5) + tags("DO", 5, 5)
    assert "export_block" not in [
        tool for _, tool, arguments in tools.calls if arguments.get("block_name") == "Main"
    ]
    assert messages.CALL_STATE_EXISTING in output and messages.CALL_STATE_NEW in output
    kept = saved(path)
    assert [call["instance"] for call in kept["calls"]] == [f"{FB}_01", "Motor_Acido"]
    assert kept["exchanges"][-1]["intent"] == "call_block"
    assert kept["exchanges"][-1]["result"] == "compiled"


@pytest.mark.parametrize(("platform", "source"), [("tia", TIA_CALL), ("logix", LOGIX_CALL)])
def test_story2_scenario3_a_memory_without_calls_reads_the_signals_in_use_from_the_main_block(
    tmp_path: Path, platform: str, source: str
) -> None:
    path = own_project(tmp_path, platform, with_calls=False)
    main = "Main" if platform == "tia" else "MainRoutine"
    tools = FakeTools(
        project_blocks=[star_delta()], export_results={main: main_export(platform, [source])}
    )

    output, tools, _ = console(
        tmp_path, [FIRST, str(path), "s"], FakeModel(routes=[call_route()]), tools
    )

    assert len(added(tools)) == 1
    assert operands_of(added(tools)[0]) == tags("DI", 5, 5) + tags("DO", 5, 5)
    assert messages.CALLS_DEDUCED.format(target=main, tags=", ".join(used_by(recorded("", 0)))) in (
        output
    )
    kept = saved(path)
    assert len(kept["calls"]) == 2 and kept["calls"][0]["deduced"] is True


def test_story2_a_main_block_that_cannot_be_read_is_said_and_the_plan_is_still_confirmed(
    tmp_path: Path,
) -> None:
    path = own_project(tmp_path, with_calls=False)
    failed = {**main_export("tia", []), "errors": [COMPILER_ERROR]}
    tools = FakeTools(project_blocks=[star_delta()], export_results={"Main": failed})

    output, tools, _ = console(
        tmp_path, [FIRST, str(path), "n"], FakeModel(routes=[call_route()]), tools
    )

    assert messages.CALLS_NOT_READ.format(target="Main") in output
    assert added(tools) == []
    assert "calls" not in saved(path)  # nothing was learned: it is read again next time
    assert saved(path)["exchanges"][-1]["result"] == "cancelled"


def test_story2_scenario2_a_project_opened_again_does_not_reuse_the_signals_of_its_calls(
    tmp_path: Path,
) -> None:
    path = own_project(tmp_path)
    request = "Crea un bloque de arranque y paro de un motor con retardo de 5 s"

    _, tools, _ = console(
        tmp_path,
        [request, str(path), "s"],
        FakeModel(routes=[{"intent": "create_block", "answer": "", "block": ""}]),
        FakeTools(existing_blocks=[FB]),
    )

    assert operands_of(added(tools)[0]) == ["DI_005", "DI_006", "DO_005"]
    kept = saved(path)
    assert [call["block"] for call in kept["calls"]] == [FB, "Motor_Retardo"]
    assert operands_of(kept["calls"][1]) == ["DI_005", "DI_006", "DO_005"]


# ================================================================ story 3


def test_story3_scenario1_the_main_block_is_known_by_its_aliases() -> None:
    tia = [{"name": "Main", "kind": "program"}, {"name": FB, "kind": "function_block"}]
    logix = [{"name": "MainRoutine", "kind": "routine"}, {"name": FB, "kind": "aoi"}]

    for text in ("edita el Bloque Principal", "en el programa principal", "cambia el OB1"):
        assert main_block(text, tia, "tia") == tia[0]
    assert main_block("en la RUTINA PRINCIPAL quita el escalón 2", logix, "logix") == logix[0]
    assert main_block("cambia el OB1", logix, "logix") is None
    assert main_block("cambia el retardo del arranque", tia, "tia") is None


def edit_flow(tmp_path: Path, text: str, tools: FakeTools) -> tuple[FakeTools, FakeUi]:
    ui = FakeUi()
    settings = Settings(work_dir=tmp_path, max_iterations=5, color=False)
    target = BlockTarget(platform="tia", project_path="D:/trabajo/ProyectoTest_1.ap20")
    asyncio.run(EditFlow(FakeModel(), tools, ui, settings).run(text, target))
    return tools, ui


def test_story3_scenario1_an_edit_of_the_main_block_chooses_main(tmp_path: Path) -> None:
    tools = FakeTools(
        project_blocks=[star_delta()], export_results={"Main": main_export("tia", [TIA_CALL])}
    )

    tools, ui = edit_flow(tmp_path, "en el bloque principal cambia la red 1", tools)

    exported = [arguments for _, tool, arguments in tools.calls if tool == "export_block"]
    assert [arguments["block_name"] for arguments in exported] == ["Main"]
    assert "No encontré" not in ui.text


def test_story3_scenario2_a_block_that_is_not_found_says_what_there_is_and_how_to_ask(
    tmp_path: Path,
) -> None:
    tools = FakeTools(
        project_blocks=[block_fixture("temporizador")],
        export_results={"Main": main_export("tia", [])},
    )

    tools, ui = edit_flow(tmp_path, "cambia el retardo del arranque", tools)

    assert "export_block" not in tools.names("tia")
    assert ui.text == messages.EDIT_BLOCK_NOT_NAMED.format(names="Motor_Retardo", main="Main")
    assert "Motor_Retardo" in ui.text and "Main" in ui.text
    assert "opción 3" in ui.text and "bloque principal" in ui.text


def test_story3_scenario3_the_correction_of_the_log_is_offered_as_a_call(tmp_path: Path) -> None:
    path = own_project(tmp_path)
    model = FakeModel(routes=[{"intent": "edit", "answer": "", "block": ""}])

    output, tools, model = console(
        tmp_path, [SECOND, str(path), "s"], model, FakeTools(project_blocks=[star_delta()])
    )

    assert messages.EDIT_IS_A_CALL.format(target="Main") in output
    assert "No encontré en la solicitud" not in output
    assert model.edit_calls == []
    # One equipment and one call that exists: nothing is added, and it is said.
    assert added(tools) == []
    assert messages.CALLS_ALREADY_THERE.format(block=FB, target="Main", count=1) in output
    assert saved(path)["exchanges"][-1]["intent"] == "call_block"


def test_story3_an_edit_that_is_not_a_call_is_still_an_edit(tmp_path: Path) -> None:
    path = own_project(tmp_path)
    model = FakeModel(routes=[{"intent": "edit", "answer": "", "block": ""}])
    tools = FakeTools(
        project_blocks=[star_delta()], export_results={"Main": main_export("tia", [TIA_CALL])}
    )

    output, tools, _ = console(
        tmp_path, ["en el bloque principal cambia la red 1", str(path)], model, tools
    )

    assert messages.EDIT_IS_A_CALL.format(target="Main") not in output
    assert saved(path)["exchanges"][-1]["intent"] == "edit"


def test_story1_the_types_of_tia_portal_are_read_as_the_neutral_ones(tmp_path: Path) -> None:
    """Measured with TIA Portal V20: ``interface`` says ``Bool``, not ``BOOL``."""
    block = star_delta()
    as_tia = {
        section: [{"name": variable["name"], "type": "Bool"} for variable in variables]
        for section, variables in block["interface"].items()
    }
    exported = {
        "name": FB,
        "kind": "function_block",
        "language": "LAD",
        "interface": as_tia,
        "block": None,
        "networks": [],
        "errors": [],
    }
    tools = FakeTools(existing_blocks=[FB], export_results={FB: exported})

    outcome, tools, _ = run_calls(tmp_path, tools=tools, kept=[recorded(f"{FB}_01", 0)])

    assert outcome.status == "compiled"
    assert operands_of(added(tools)[0]) == tags("DI", 5, 5) + tags("DO", 5, 5)
