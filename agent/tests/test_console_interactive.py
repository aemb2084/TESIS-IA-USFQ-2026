"""TESIS-TASK-CONSOLA-INTERACTIVA: numbered menu, tables and lists the engineer can read.

Story 1: structured views drawn with rich and their plain text (harness, tests, NO_COLOR).
Story 2: numbered menu with free text.
Story 3: the summary of the C1 request in tables.
Story 4: the reading of C2 and the blocks of C4/C5 in tables.
Story 5: the correction loop and the compiler errors in tables.
Story 6: the answers of the model rendered as Markdown.
Story 7: session header and progress with the elapsed time.

The flows must take the same decisions as in 0.29.0: only how things are shown changes.
"""

from __future__ import annotations

import asyncio
import copy
import io
import json
import re
from pathlib import Path
from typing import Any

import pytest

import plc_contract
from fakes import (
    HARDWARE_ERROR,
    REQUEST,
    FakeModel,
    FakeTools,
    FakeUi,
    block_fixture,
    test_case_fixture,
)
from plc_agent import __version__, c2, messages
from plc_agent.c5 import BlockTarget, C5Flow, block_views
from plc_agent.console import app, theme, views
from plc_agent.core import C1Flow, Settings
from plc_eval.harness import AutoUi

PACKAGE = Path(app.__file__).resolve().parents[1]
FIXTURES = Path(plc_contract.SCHEMAS_DIR) / "fixtures"
ANSI = "\x1b["
PROJECT = "Rockwell, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva"


def fixture(schema: str, name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / schema / "valid" / f"{name}.json").read_text(encoding="utf-8"))


def settings(tmp_path: Path, limit: int = 5) -> Settings:
    return Settings(work_dir=tmp_path, max_iterations=limit, color=False)


def tables(ui: FakeUi, *columns: str) -> list[views.Table]:
    """The tables a flow showed whose columns start with ``columns``."""
    return [
        view
        for view in ui.views
        if isinstance(view, views.Table) and view.columns[: len(columns)] == columns
    ]


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def painted(view: Any) -> str:
    stream = io.StringIO()
    theme.Painter(stream, width=120, force_terminal=True).show(view)
    return stream.getvalue()


def plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def console(
    work: Path,
    lines: list[str],
    model: FakeModel | None = None,
    tools: FakeTools | None = None,
    **options: Any,
) -> tuple[str, FakeTools, FakeModel]:
    model = model or FakeModel()
    tools = tools or FakeTools()
    pending = [*lines, "salir"]
    printed: list[str] = []

    def read(prompt: str) -> str:
        printed.append(prompt)
        return pending.pop(0)

    asyncio.run(
        app.run_console(model, tools, settings(work), read=read, write=printed.append, **options)
    )
    return "\n".join(printed), tools, model


# ================================================================= story 1: views


def test_story1_a_table_has_a_plain_line_per_row_in_the_order_of_its_columns() -> None:
    table = views.Table(
        title="Señales",
        columns=("Tipo", "#", "Nombre"),
        rows=(("DI", "1", "marcha"), ("DO", "1", ""), ("DO", "2", "bobina\ntemporizador")),
    )

    assert table.as_lines() == [
        "Señales",
        "  DI · 1 · marcha",
        f"  DO · 1 · {views.EMPTY_CELL}",
        "  DO · 2 · bobina; temporizador",
    ]


def test_story1_a_view_can_keep_the_plain_text_the_engineer_read_before() -> None:
    table = views.Table(title="T", columns=("A",), rows=(("x",),), plain=("línea de antes",))
    panel = views.Panel(title="P", fields=(("Proyecto", "Linea_3"),))

    assert table.as_lines() == ["línea de antes"]
    assert panel.as_lines() == ["P", "  Proyecto: Linea_3"]
    assert views.BulletList(title="L", items=("a", "b"), numbered=True).as_lines() == [
        "L",
        "  1. a",
        "  2. b",
    ]
    assert views.Markdown("* uno\n* dos").as_lines() == ["* uno\n* dos"]


def test_story1_a_choice_takes_a_number_free_text_or_nothing() -> None:
    menu = views.Choice(
        title="Acciones",
        options=((1, "Crear proyecto"), (0, "Salir")),
        question="Solicitud o pregunta",
        allow_free_text=True,
    )
    closed = views.Choice(title="", options=((1, "A"), (2, "B")), question="¿Cuál?", default=1)

    assert menu.as_lines() == ["Acciones", "  1. Crear proyecto", "  0. Salir"]
    assert menu.parse(" 1 ") == 1
    assert menu.parse("9") is None
    assert menu.parse("¿qué es un FB?") == "¿qué es un FB?"
    assert closed.parse("2") == 2
    assert closed.parse("otro") is None
    assert closed.parse("") is None


def test_story1_scenario1_a_table_in_a_terminal_has_borders_headers_and_state_labels() -> None:
    table = views.Table(
        title="Errores",
        columns=("Tipo", "Mensaje"),
        rows=(("[error]", "uno"), ("Sintaxis", "dos"), ("Otro", "tres")),
    )

    text = plain(painted(table))

    assert "Tipo" in text and "Mensaje" in text
    assert "─" in text or "━" in text
    # A state label is text, never markup that rich would swallow.
    assert "[error]" in text
    assert ANSI in painted(table)


def test_story1_scenario2_redirected_or_no_color_prints_plain_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert theme.painter_for(io.StringIO()) is None  # redirected
    assert isinstance(theme.painter_for(Terminal()), theme.Painter)
    monkeypatch.setenv("NO_COLOR", "1")
    assert theme.painter_for(Terminal()) is None

    printed: list[str] = []
    ui = app.ConsoleUi(lambda _prompt: "", printed.append)
    table = views.Table(title="T", columns=("A", "B"), rows=(("1", "2"), ("3", "4")))
    ui.show(table)

    assert printed == ["T", "  1 · 2", "  3 · 4"]
    assert not any(ANSI in line for line in printed)


def test_story1_scenario3_the_harness_keeps_the_plain_text_and_takes_the_default() -> None:
    ui = AutoUi()
    ui.show(views.Table(title="T", columns=("A",), rows=(("x",),)))
    choice = views.Choice(title="", options=((1, "A"), (2, "B")), question="?", default=2)

    assert ui.said == ["T", "  x"]
    assert ui.choose(choice) == 2
    assert ui.choose(views.Choice(title="", options=((1, "A"),), question="?")) is None


def test_story1_scenario3_the_harness_takes_the_same_decisions_as_before(tmp_path: Path) -> None:
    tools = FakeTools(compile_results=[[HARDWARE_ERROR], []])
    ui = AutoUi()

    outcome = asyncio.run(C1Flow(FakeModel(), tools, ui, settings(tmp_path)).run(PROJECT))

    assert (outcome.status, outcome.iterations) == ("compiled", 2)
    assert ui.said[0].startswith("Entendí: proyecto «Mezcladora_01»")
    assert ui.said[1].startswith("Hardware propuesto:")
    assert not any(ANSI in line for line in ui.said)


def test_story1_scenario4_no_style_literal_outside_the_style_module() -> None:
    offenders = []
    for path in PACKAGE.rglob("*.py"):
        if path.name == "theme.py":
            continue
        source = path.read_text(encoding="utf-8")
        if (
            "\\x1b[" in source
            or "\x1b[" in source
            or re.search(r"^\s*(from|import) rich", source, re.M)
        ):
            offenders.append(path.name)
    assert offenders == []


def test_story1_the_labels_are_painted_by_rich_with_the_design_tokens() -> None:
    painted_label = theme.label("error", color=True)

    assert "[error]" in painted_label
    assert "48;2;220;38;38" in painted_label  # --status-error-bg #dc2626
    assert painted_label.endswith("\x1b[0m")
    assert theme.label("error", color=False) == "[error]"


# ================================================================= story 2: menu


def test_story2_the_menu_is_shown_at_the_start_and_after_each_request(tmp_path: Path) -> None:
    output, _, _ = console(
        tmp_path, ["¿qué es un FB?"], FakeModel(routes=[{"intent": "chat", "answer": "Un FB."}])
    )

    assert output.count("  1. Crear proyecto") == 2
    for option in ("2. Leer el proyecto", "3. Crear un bloque", "4. Editar un bloque", "0. Salir"):
        assert option in output


def test_menu_order_creating_a_block_comes_before_editing_one(tmp_path: Path) -> None:
    """Given the menu, when it is shown, then 3 creates a block (FB/AOI) and 4 edits one."""
    output, _, _ = console(tmp_path, [])

    lines = [line.strip() for line in output.splitlines()]
    assert lines.index("3. Crear un bloque (FB/AOI)") < lines.index("4. Editar un bloque")
    assert app.MENU_ACTIONS[3][0] == "create_block"
    assert app.MENU_ACTIONS[4][0] == "edit"


@pytest.mark.parametrize(("number", "intent"), [("3", "create_block"), ("4", "edit")])
def test_menu_order_each_number_asks_for_the_description_of_its_flow(
    tmp_path: Path, number: str, intent: str
) -> None:
    """Given the menu, when the engineer types 3 or 4, then the console asks for that flow."""
    output, _, model = console(tmp_path, [number, ""])

    assert model.route_calls == []
    assert messages.MENU_ASK[intent] in output


def test_story2_scenario1_a_number_runs_the_flow_without_the_router(tmp_path: Path) -> None:
    output, tools, model = console(tmp_path, ["2", "D:\\Planta\\Linea_3.ACD"])

    assert model.route_calls == []
    assert tools.flow_names("logix") == ["open_project_copy", "read_project"]
    assert "Controlador Mezcladora_01" in output


def test_story2_scenario1_the_number_of_a_new_project_asks_for_its_description(
    tmp_path: Path,
) -> None:
    _, tools, model = console(tmp_path, ["1", PROJECT, "s", "s"])

    assert model.route_calls == []
    assert model.detailed_calls[0][0] == PROJECT
    assert "create_project" in tools.names()


def test_story2_scenario2_free_text_follows_the_router(tmp_path: Path) -> None:
    model = FakeModel(routes=[{"intent": "chat", "answer": "Una AOI es de Rockwell."}])

    output, _, model = console(tmp_path, ["¿qué diferencia hay entre un FB y una AOI?"], model)

    assert len(model.route_calls) == 1
    assert "Una AOI es de Rockwell." in output


def test_story2_scenario3_a_number_out_of_range_is_said_and_the_model_is_not_called(
    tmp_path: Path,
) -> None:
    output, tools, model = console(tmp_path, ["9"])

    assert messages.MENU_NO_OPTION.format(option=9) in output
    assert model.route_calls == []
    assert tools.calls == []


def test_story2_scenario4_the_pending_option_only_with_pending_blocks(tmp_path: Path) -> None:
    model = FakeModel(
        interpretations=[
            {"io_request": copy.deepcopy(REQUEST), "missing": [], "blocks": ["Arranque"]}
        ]
    )

    output, _, _ = console(tmp_path, ["1", PROJECT, "s", "s"], model)

    before, after = output.split("Arranque", 1)
    assert "5. Bloques pendientes" not in before
    assert "5. Bloques pendientes" in after


def test_story2_the_pending_option_creates_the_pending_block(tmp_path: Path) -> None:
    model = FakeModel(
        interpretations=[
            {"io_request": copy.deepcopy(REQUEST), "missing": [], "blocks": ["Arranque"]}
        ]
    )

    _, tools, model = console(tmp_path, ["1", PROJECT, "s", "s", "5", "s"], model)

    assert model.route_calls == []
    assert model.block_calls[0]["project_context"]["requested"] == "Arranque"
    assert "import_block" in tools.names()


def test_story2_zero_and_the_exit_words_end_the_session(tmp_path: Path) -> None:
    output, tools, model = console(tmp_path, ["0", "esto no se lee"])

    assert output.rstrip().endswith(messages.GOODBYE)
    assert model.route_calls == [] and tools.calls == []


def test_story2_with_a_project_the_menu_names_it_and_its_platform(tmp_path: Path) -> None:
    output, _, _ = console(tmp_path, ["2", "D:\\Planta\\Linea_3.ACD"])

    menus = [line for line in output.splitlines() if line.startswith(messages.MENU_TITLE)]
    assert "Linea_3" not in menus[0]
    assert "Linea_3" in menus[-1] and "Studio 5000" in menus[-1]


# ================================================================= story 3: C1 summary


def detailed(tmp_path: Path, answer: dict, tools: FakeTools | None = None) -> FakeUi:
    model = FakeModel(interpretations=[answer])
    ui = FakeUi(confirms=[False])
    flow = C1Flow(
        model, tools or FakeTools(), ui, settings(tmp_path), interpreter=model.interpret_detailed
    )
    asyncio.run(flow.run("marcha, paro y dos niveles"))
    return ui


def test_story3_scenario1_one_row_per_signal(tmp_path: Path) -> None:
    request = {**copy.deepcopy(REQUEST), "signals": {"DI": 3, "DO": 2, "AI": 0, "AO": 0}}
    signals = [{"kind": "DI", "name": name} for name in ("marcha", "paro", "emergencia")]
    signals += [{"kind": "DO", "name": name} for name in ("motor", "piloto")]

    ui = detailed(tmp_path, {"io_request": request, "missing": [], "signal_list": signals})

    [table] = tables(ui, "Tipo", "#", "Nombre")
    assert len(table.rows) == 5
    assert table.rows[0] == ("DI", "1", "marcha")
    assert table.rows[4] == ("DO", "2", "piloto")


def test_story3_scenario2_unnamed_signals_and_the_mismatch_warning(tmp_path: Path) -> None:
    request = {**copy.deepcopy(REQUEST), "signals": {"DI": 4, "DO": 1, "AI": 0, "AO": 0}}
    signals = [
        {"kind": "DI", "name": "marcha"},
        {"kind": "DI", "name": "paro"},
        {"kind": "DO", "name": "contactor"},
        {"kind": "DO", "name": "piloto"},
    ]

    ui = detailed(tmp_path, {"io_request": request, "missing": [], "signal_list": signals})

    [table] = tables(ui, "Tipo", "#", "Nombre")
    di = [row for row in table.rows if row[0] == "DI"]
    assert [row[2] for row in di] == ["marcha", "paro", "sin nombre", "sin nombre"]
    # The disagreement between the detail and the total is still said, under the table.
    assert any("DO" in line and "revise" in line for line in ui.said)


def test_story3_scenario3_each_signal_on_its_own_plain_line(tmp_path: Path) -> None:
    request = {**copy.deepcopy(REQUEST), "signals": {"DI": 2, "DO": 0, "AI": 0, "AO": 0}}
    signals = [{"kind": "DI", "name": "marcha"}, {"kind": "DI", "name": "paro"}]

    ui = detailed(tmp_path, {"io_request": request, "missing": [], "signal_list": signals})

    assert "  DI 1: marcha" in ui.said
    assert "  DI 2: paro" in ui.said
    assert not any(ANSI in line for line in ui.said)


def test_story3_what_to_confirm_is_a_numbered_list(tmp_path: Path) -> None:
    answer = {"io_request": REQUEST, "missing": [], "confirm": ["nombre por defecto", "reserva"]}

    ui = detailed(tmp_path, answer)

    lists = [view for view in ui.views if isinstance(view, views.BulletList)]
    assert lists[0].items == ("nombre por defecto", "reserva")
    assert "  1. nombre por defecto" in ui.said
    assert "  2. reserva" in ui.said


def test_story3_the_summary_is_a_panel_and_the_hardware_a_table(tmp_path: Path) -> None:
    ui = FakeUi()

    asyncio.run(C1Flow(FakeModel(), FakeTools(), ui, settings(tmp_path)).run(PROJECT))

    panels = [view for view in ui.views if isinstance(view, views.Panel)]
    fields = dict(panels[0].fields)
    assert fields["Plataforma"] == "Studio 5000"
    assert fields["Descripción"] == PROJECT
    [hardware] = tables(ui, "Ranura", "Módulo", "Motivo")
    assert len(hardware.rows) >= 4
    assert all(row[0].isdigit() for row in hardware.rows)


def test_story3_what_was_not_created_is_a_table(tmp_path: Path) -> None:
    tools = FakeTools(
        not_created=[{"item": "module:5:1756-IB99X", "manual_instruction": "Agréguelo a mano."}]
    )
    ui = FakeUi()

    asyncio.run(C1Flow(FakeModel(), tools, ui, settings(tmp_path)).run(PROJECT))

    [table] = tables(ui, "Elemento", "Instrucción manual")
    assert table.rows == (("module:5:1756-IB99X", "Agréguelo a mano."),)
    assert "  - module:5:1756-IB99X: Agréguelo a mano." in ui.said


# ================================================================= story 4: C2, C4, C5


def target(platform: str) -> BlockTarget:
    extension = ".ap20" if platform == "tia" else ".ACD"
    return BlockTarget(platform=platform, project_path=f"D:/trabajo/Mezcladora_01{extension}")


def test_story4_scenario1_the_structure_of_tia_portal_in_tables(tmp_path: Path) -> None:
    structure = fixture("read_project.output", "tia")
    ui = FakeUi()

    asyncio.run(c2.ReadFlow(FakeTools(), ui, settings(tmp_path)).run("¿qué tiene?", target("tia")))

    panels = [view for view in ui.views if isinstance(view, views.Panel)]
    assert dict(panels[0].fields)["Firmware"] == structure["controller"]["firmware"]
    assert len(tables(ui, "Ranura", "Catálogo", "Nombre")[0].rows) == len(structure["modules"])
    assert len(tables(ui, "Nombre", "Tipo", "Detalle")[0].rows) == len(structure["tags"])
    blocks = tables(ui, "Bloque")
    assert len(blocks[0].rows) == len(structure["blocks"])
    # The plain text is the one of 0.29.0.
    assert f"Módulos ({len(structure['modules'])}):" in ui.said


def test_story4_scenario2_studio_5000_uses_its_terms_and_the_program_of_each_tag(
    tmp_path: Path,
) -> None:
    ui = FakeUi()

    asyncio.run(
        c2.ReadFlow(FakeTools(), ui, settings(tmp_path)).run("¿qué tiene?", target("logix"))
    )

    [tags] = tables(ui, "Nombre", "Tipo", "Detalle")
    assert "Programa" in tags.columns
    assert tables(ui, "Rutina")


def test_story4_scenario3_several_outputs_of_a_network_in_separate_lines() -> None:
    exported = copy.deepcopy(fixture("export_block.output", "tia_convertido"))
    network = next(item for item in exported["networks"] if item["status"] == "converted")
    network["network"]["outputs"] = [
        {"instruction": "COIL", "operand": "Motor"},
        {"instruction": "COIL", "operand": "Piloto"},
        {"instruction": "TON", "instance": "T1", "preset_ms": 5000},
    ]
    block = {"name": exported["name"], "kind": exported["kind"]}

    shown = c2.logic_views("tia", block, exported)

    [logic] = [view for view in shown if isinstance(view, views.Table) and view.columns[0] == "Red"]
    row = next(row for row in logic.rows if row[0] == str(network["index"]))
    assert row[3].split("\n") == ["COIL Motor", "COIL Piloto", "TON T1 5000 ms"]


def test_story4_scenario4_a_network_that_is_not_convertible_says_why(tmp_path: Path) -> None:
    tools = FakeTools(
        export_results={"MainRoutine": fixture("export_block.output", "red_fuera_del_modelo")}
    )
    ui = FakeUi()

    asyncio.run(
        c2.ReadFlow(tools, ui, settings(tmp_path)).run(
            "muestra la lógica de MainRoutine", target("logix")
        )
    )

    [logic] = tables(ui, "Escalón")
    assert any("no convertible" in row[2] and "ON_OFF_AOI" in row[2] for row in logic.rows)
    assert any("no se pudo convertir" in line for line in ui.said)


def test_story4_the_block_of_c5_shows_its_interface_and_networks_in_tables() -> None:
    shown = block_views(block_fixture("temporizador"))

    interface = [view for view in shown if view.columns == ("Sección", "Nombre", "Tipo")]
    networks = [view for view in shown if view.columns[0] == "Red"]
    assert interface and interface[0].rows
    assert networks and networks[0].rows


def test_story4_the_wiring_of_the_call_is_a_table(tmp_path: Path) -> None:
    ui = FakeUi()
    where = BlockTarget(
        platform="tia",
        project_path="D:/trabajo/Mezcladora_01.ap20",
        input_tags=["DI_000", "DI_001", "DI_002", "DI_003"],
        output_tags=["DO_000", "DO_001"],
    )

    asyncio.run(C5Flow(FakeModel(), FakeTools(), ui, settings(tmp_path)).run("bloque", where))

    [wiring] = tables(ui, "Parámetro", "Operando")
    assert wiring.rows == (("Arranque", "DI_000"), ("Paro", "DI_001"), ("Motor", "DO_000"))
    assert any(line.startswith("Llamada agregada en Main:") for line in ui.said)


# ================================================================= story 5: loop


def run_c1(tmp_path: Path, tools: FakeTools, limit: int = 5) -> tuple[Any, FakeUi]:
    ui = FakeUi()
    outcome = asyncio.run(C1Flow(FakeModel(), tools, ui, settings(tmp_path, limit)).run(PROJECT))
    return outcome, ui


ERROR_COLUMNS = ("Plataforma", "Bloque/Rutina", "Red/Escalón", "Tipo", "Mensaje")
LOCATED = {
    "platform": "logix",
    "location": {"block": "MainRoutine", "network": 3},
    "kind": "syntax",
    "message": "Operando no definido",
    "original_message": "Undefined tag",
}


def test_story5_scenario1_errors_in_a_table_and_a_summary_of_two_iterations(
    tmp_path: Path,
) -> None:
    outcome, ui = run_c1(tmp_path, FakeTools(compile_results=[[HARDWARE_ERROR, LOCATED], []]))

    assert outcome.iterations == 2
    [errors] = tables(ui, *ERROR_COLUMNS)
    assert len(errors.rows) == 2
    assert errors.rows[1][:4] == ("Studio 5000", "MainRoutine", "3", "Sintaxis")
    assert '"Undefined tag"' in errors.rows[1][4]
    [summary] = tables(ui, "Iteración", "Origen", "Errores")
    assert len(summary.rows) == 2
    assert summary.rows[0][2] == "2" and summary.rows[1][2] == "0"
    assert "Compiló en 2 iteraciones" in ui.text
    # The line of §2.4 is the plain text of each row.
    assert any(
        line.startswith("[error] Studio 5000 · Rutina MainRoutine · Escalón 3") for line in ui.said
    )


def test_story5_scenario2_the_limit_runs_out(tmp_path: Path) -> None:
    outcome, ui = run_c1(tmp_path, FakeTools(compile_results=[[HARDWARE_ERROR]] * 5))

    assert outcome.status == "not_compiled"
    [summary] = tables(ui, "Iteración", "Origen", "Errores")
    assert [row[0] for row in summary.rows] == ["1", "2", "3", "4", "5"]
    assert "se agotó el límite de 5" in ui.text
    assert tables(ui, *ERROR_COLUMNS)[-1].rows


def test_story5_scenario3_an_error_without_location_leaves_empty_cells(tmp_path: Path) -> None:
    _, ui = run_c1(tmp_path, FakeTools(compile_results=[[HARDWARE_ERROR], []]))

    row = tables(ui, *ERROR_COLUMNS)[0].rows[0]
    assert row[1] == views.EMPTY_CELL and row[2] == views.EMPTY_CELL
    assert row[3] == "Hardware" and row[4]


def test_story5_compiling_at_the_first_attempt_needs_no_summary(tmp_path: Path) -> None:
    _, ui = run_c1(tmp_path, FakeTools())

    assert tables(ui, "Iteración", "Origen", "Errores") == []
    assert "Compiló en 1 iteración" in ui.text


def test_story5_the_summary_of_c5_names_who_rejected_each_proposal(tmp_path: Path) -> None:
    good = block_fixture("arranque_paro")
    no_latch = copy.deepcopy(good)
    no_latch["networks"][0]["conditions"][0] = {"instruction": "NO", "operand": "Arranque"}
    ui = FakeUi()
    where = BlockTarget(
        platform="tia",
        project_path="D:/trabajo/Mezcladora_01.ap20",
        input_tags=[f"DI_{index:03d}" for index in range(4)],
        output_tags=[f"DO_{index:03d}" for index in range(4)],
    )

    outcome = asyncio.run(
        C5Flow(FakeModel(blocks=[no_latch, good]), FakeTools(), ui, settings(tmp_path)).run(
            "arranque y paro", where, test=test_case_fixture("arranque_paro")
        )
    )

    assert outcome.status == "compiled"
    [summary] = tables(ui, "Iteración", "Origen", "Errores")
    assert summary.rows[0][1] == "simulación"
    [differences] = tables(ui, "Paso", "Variable", "Esperado", "Obtenido")
    assert differences.rows


# ================================================================= story 6: Markdown


def test_story6_scenario1_a_list_of_the_model_is_drawn_without_asterisks() -> None:
    text = plain(painted(views.Markdown("* uno\n* dos\n* tres")))

    assert "*" not in text
    assert text.count("•") == 3


def test_story6_redirected_the_answer_is_printed_as_the_model_wrote_it(tmp_path: Path) -> None:
    answer = "Diferencias:\n\n* **FB**: Siemens\n* **AOI**: Rockwell"
    model = FakeModel(
        routes=[{"intent": "chat", "answer": answer}, {"intent": "chat", "answer": "ok"}]
    )

    output, _, model = console(tmp_path, ["¿FB o AOI?", "gracias"], model)

    assert answer in output
    # What the model is told of the session is the original text, without ANSI codes.
    assert model.route_calls[1]["history"][0]["agent"] == answer


# ================================================================= story 7: header, progress


def test_story7_the_header_has_version_model_project_and_folder_and_no_secret(
    tmp_path: Path,
) -> None:
    output, _, _ = console(
        tmp_path, [], model_name="claude-opus-5-5", secrets=("sk-ant-secreto", "ClaveCPU#1")
    )

    assert __version__ in output
    assert "claude-opus-5-5" in output
    assert str(tmp_path) in output
    assert "sk-ant-secreto" not in output and "ClaveCPU#1" not in output


def test_story7_binding_a_project_shows_the_header_again(tmp_path: Path) -> None:
    output, _, _ = console(tmp_path, ["2", "D:\\Planta\\Linea_3.ACD"], model_name="m")

    headers = [line for line in output.splitlines() if line.startswith("  Proyecto:")]
    assert "ninguno" in headers[0]
    assert "Linea_3" in headers[-1] and "Studio 5000" in headers[-1]


def test_story7_scenario2_redirected_the_duration_is_one_line_at_the_end() -> None:
    printed: list[str] = []
    clock = iter([10.0, 80.0]).__next__
    ui = app.ConsoleUi(lambda _prompt: "", printed.append, clock=clock)

    with ui.activity("compiling", "Compilación terminada"):
        pass

    assert printed == ["[compilando…] Compilación terminada en 70 s"]


def test_story7_a_compilation_of_the_console_reports_its_duration(tmp_path: Path) -> None:
    output, _, _ = console(tmp_path, ["1", PROJECT, "s", "s"])

    assert re.search(r"\[compilando…\] Compilación terminada en \d+ s", output)
    assert ANSI not in output


def test_story7_in_a_terminal_the_progress_shows_the_state_and_the_elapsed_seconds() -> None:
    text = plain(theme.activity_text("compiling", "Compilando el proyecto", 12.4))

    assert text == "[compilando…] Compilando el proyecto · 12 s"
    assert plain(theme.activity_text(None, "Esperando al modelo", 3.0)) == (
        "Esperando al modelo · 3 s"
    )
