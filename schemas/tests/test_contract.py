"""TESIS-TASK-C1-CONTRATO, TESIS-TASK-C5-CONTRATO and TESIS-TASK-C2-CONTRATO: every fixture of
schemas/fixtures against its schema, from Python.

Layout: ``schemas/fixtures/<schema>/valid/*.json`` are plain instances;
``schemas/fixtures/<schema>/invalid/*.json`` are ``{"expected_path", "instance"}``.
"""

import json
from pathlib import Path

import pytest

import plc_contract

SCHEMAS = Path(__file__).resolve().parents[1]
FIXTURES = SCHEMAS / "fixtures"
EXPECTED_SCHEMAS = {
    "io_request",
    "project_model",
    "plc_error",
    "create_project.input",
    "create_project.output",
    "compile_project.input",
    "compile_project.output",
    "ladder_block",
    "import_block.input",
    "import_block.output",
    "list_blocks.input",
    "list_blocks.output",
    "add_block_call.input",
    "add_block_call.output",
    "ladder_test",
    "open_project_copy.input",
    "open_project_copy.output",
    "read_project.input",
    "read_project.output",
    "export_block.input",
    "export_block.output",
    "ladder_edit",
    "replace_network.input",
    "replace_network.output",
    "close_project.input",
    "close_project.output",
    "update_tags.input",
    "update_tags.output",
}
LADDER_FIXTURES = {"arranque_paro", "temporizador", "contador", "comparacion", "aritmetica"}


def _fixtures(kind: str) -> list[tuple[str, Path]]:
    return sorted(
        (folder.name, path)
        for folder in FIXTURES.iterdir()
        if folder.is_dir()
        for path in (folder / kind).glob("*.json")
    )


def _id(case: tuple[str, Path]) -> str:
    return f"{case[0]}/{case[1].stem}"


def _load(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_contract_declares_the_schemas_of_c1_c2_c4_and_c5() -> None:
    assert set(plc_contract.schema_names()) == EXPECTED_SCHEMAS


@pytest.mark.parametrize("name", sorted(EXPECTED_SCHEMAS))
def test_every_schema_has_valid_and_invalid_fixtures(name: str) -> None:
    assert list((FIXTURES / name / "valid").glob("*.json")), f"{name}: no valid fixture"
    assert list((FIXTURES / name / "invalid").glob("*.json")), f"{name}: no invalid fixture"


def test_project_model_has_a_valid_fixture_per_platform() -> None:
    platforms = {
        _load(path)["platform"]  # type: ignore[index]
        for path in (FIXTURES / "project_model" / "valid").glob("*.json")
    }
    assert platforms == {"tia", "logix"}


@pytest.mark.parametrize("case", _fixtures("valid"), ids=_id)
def test_scenario1_valid_fixtures_are_accepted(case: tuple[str, Path]) -> None:
    schema, path = case
    assert plc_contract.validate(schema, _load(path)) == []


@pytest.mark.parametrize("case", _fixtures("invalid"), ids=_id)
def test_scenario2_invalid_fixtures_are_rejected_with_the_field_path(
    case: tuple[str, Path],
) -> None:
    schema, path = case
    fixture = _load(path)
    assert isinstance(fixture, dict)
    errors = plc_contract.validate(schema, fixture["instance"])
    assert errors, "the invalid fixture was accepted"
    assert fixture["expected_path"] in {error.path for error in errors}


def test_c5_scenario1_ladder_block_has_the_five_valid_fixtures_of_the_backlog() -> None:
    names = {path.stem for path in (FIXTURES / "ladder_block" / "valid").glob("*.json")}
    assert names >= LADDER_FIXTURES


def test_c5_scenario3_ladder_block_is_self_contained_and_not_recursive() -> None:
    # The structured output of the model accepts neither recursion nor references to other files.
    text = json.dumps(plc_contract.load_schema("ladder_block"))
    assert '"$ref"' not in text
    assert '"$defs"' not in text


def test_c5_the_measured_compiler_errors_are_fixtures_of_plc_error() -> None:
    folder = FIXTURES / "plc_error" / "valid"
    tia = _load(folder / "tia_operando_no_declarado.json")
    logix = _load(folder / "logix_operando_no_declarado.json")
    assert isinstance(tia, dict) and isinstance(logix, dict)
    assert tia["location"] == {"block": "Motor_FB", "network": 2}
    assert tia["original_message"] == "Tag #NoDeclarado not defined."
    assert logix["location"] == {}
    assert "RxCMP_E_OPERAND_TAGNOTFOUND" in logix["original_message"]


@pytest.mark.parametrize("tool", ["import_block", "list_blocks", "add_block_call"])
def test_c5_every_tool_input_has_a_valid_fixture_per_platform(tool: str) -> None:
    platforms = {
        _load(path)["platform"]  # type: ignore[index]
        for path in (FIXTURES / f"{tool}.input" / "valid").glob("*.json")
    }
    assert platforms == {"tia", "logix"}


def test_unknown_schema_is_an_error() -> None:
    with pytest.raises(KeyError):
        plc_contract.validate("no_such_schema", {})


def test_c5_every_ladder_test_fixture_has_a_block_fixture_of_the_same_name() -> None:
    blocks = {path.stem for path in (FIXTURES / "ladder_block" / "valid").glob("*.json")}
    tests = {path.stem for path in (FIXTURES / "ladder_test" / "valid").glob("*.json")}
    assert tests and tests <= blocks


# ---- TESIS-TASK-C2-CONTRATO


@pytest.mark.parametrize("tool", ["read_project", "export_block"])
def test_c2_every_tool_input_has_a_valid_fixture_per_platform(tool: str) -> None:
    platforms = {
        _load(path)["platform"]  # type: ignore[index]
        for path in (FIXTURES / f"{tool}.input" / "valid").glob("*.json")
    }
    assert platforms == {"tia", "logix"}


def test_c2_scenario2_a_network_without_status_or_without_logic_is_rejected() -> None:
    folder = FIXTURES / "export_block.output" / "invalid"
    for name in ("red_sin_status", "convertida_sin_logica"):
        fixture = _load(folder / f"{name}.json")
        assert isinstance(fixture, dict)
        errors = plc_contract.validate("export_block.output", fixture["instance"])
        assert "/networks/0" in {error.path for error in errors}, name


@pytest.mark.parametrize("name", ["bloque_scl", "red_fuera_del_modelo"])
def test_c2_scenario3_an_unsupported_network_has_reason_and_source_and_no_block(name: str) -> None:
    result = _load(FIXTURES / "export_block.output" / "valid" / f"{name}.json")
    assert isinstance(result, dict)
    assert plc_contract.validate("export_block.output", result) == []
    assert result["block"] is None
    unsupported = [network for network in result["networks"] if network["status"] == "unsupported"]
    assert unsupported
    for network in unsupported:
        assert network["reason"] and network["source"]
        assert "network" not in network


def test_c2_a_converted_block_is_a_valid_ladder_block() -> None:
    folder = FIXTURES / "export_block.output" / "valid"
    for name in ("tia_convertido", "logix_convertido"):
        result = _load(folder / f"{name}.json")
        assert isinstance(result, dict)
        assert plc_contract.validate("ladder_block", result["block"]) == []
        converted = [n["network"] for n in result["networks"] if n["status"] == "converted"]
        assert converted == result["block"]["networks"]


def test_c2_the_read_structure_reuses_the_names_of_the_project_model() -> None:
    # A project created by C1 can be compared with what read_project returns.
    model = plc_contract.load_schema("project_model")["properties"]
    read = plc_contract.load_schema("read_project.output")["properties"]
    controller = read["controller"]["anyOf"][0]["properties"]
    created = set(model["controller"]["properties"])
    assert {"catalog_ref", "firmware", "ip"} <= set(controller) & created
    module = read["modules"]["items"]["properties"]
    assert {"slot", "catalog_ref"} <= set(module) & set(model["modules"]["items"]["properties"])


def test_c2_the_tools_of_reading_do_not_change_the_existing_ones() -> None:
    # MINOR change: list_blocks and open_project_copy keep their fixtures valid.
    for schema in ("list_blocks.output", "open_project_copy.output"):
        for path in (FIXTURES / schema / "valid").glob("*.json"):
            assert plc_contract.validate(schema, _load(path)) == []


# ---- TESIS-TASK-C4-CONTRATO


def test_c4_replace_network_has_a_valid_input_fixture_per_platform() -> None:
    platforms = {
        _load(path)["platform"]  # type: ignore[index]
        for path in (FIXTURES / "replace_network.input" / "valid").glob("*.json")
    }
    assert platforms == {"tia", "logix"}


@pytest.mark.parametrize(
    ("schema", "name"),
    [("ladder_edit", "sin_redes_cambiadas"), ("replace_network.input", "sin_indice")],
)
def test_c4_scenario2_a_missing_field_is_rejected_at_the_root_of_the_instance(
    schema: str, name: str
) -> None:
    fixture = _load(FIXTURES / schema / "invalid" / f"{name}.json")
    assert isinstance(fixture, dict)
    # The root of the instance is the empty JSON Pointer, as the C# validator reports it.
    assert fixture["expected_path"] == ""
    assert "" in {error.path for error in plc_contract.validate(schema, fixture["instance"])}


def test_c4_the_block_of_an_edit_is_a_valid_ladder_block_or_null() -> None:
    for path in (FIXTURES / "ladder_edit" / "valid").glob("*.json"):
        edit = _load(path)
        assert isinstance(edit, dict)
        if edit["possible"]:
            assert plc_contract.validate("ladder_block", edit["block"]) == [], path.stem
        else:
            assert edit["block"] is None


def test_c4_the_declared_networks_are_numbered_from_one() -> None:
    edit = _load(FIXTURES / "ladder_edit" / "valid" / "quitar_red.json")
    assert isinstance(edit, dict)
    # changed and removed number the networks of the block that was read; added, the new block.
    assert (edit["changed_networks"], edit["removed_networks"]) == ([2], [3])
    assert len(edit["block"]["networks"]) == 2


def test_c4_the_network_of_replace_network_is_a_network_of_the_ladder_block() -> None:
    schema = plc_contract.load_schema("replace_network.input")
    assert schema["properties"]["network"] == {
        "$ref": "ladder_block.schema.json#/properties/networks/items"
    }
    # The same index export_block gives: TIA Portal from 1, Studio 5000 from 0.
    assert schema["properties"]["index"]["minimum"] == 0


def test_c4_the_new_tools_do_not_change_the_existing_ones() -> None:
    # MINOR change: replacing a whole block keeps the contract of import_block.
    for schema in ("import_block.input", "import_block.output", "export_block.output"):
        for path in (FIXTURES / schema / "valid").glob("*.json"):
            assert plc_contract.validate(schema, _load(path)) == []


# ---- TESIS-TASK-CONSOLA-CONVERSACION: close_project


def test_close_project_has_a_valid_input_fixture_per_platform() -> None:
    platforms = {
        _load(path)["platform"]  # type: ignore[index]
        for path in (FIXTURES / "close_project.input" / "valid").glob("*.json")
    }
    assert platforms == {"tia", "logix"}


def test_close_project_without_an_open_project_is_not_an_error() -> None:
    nothing = _load(FIXTURES / "close_project.output" / "valid" / "nada_abierto.json")
    assert nothing == {"closed": False, "project_path": None, "errors": []}
    assert plc_contract.validate("close_project.output", nothing) == []


def test_close_project_always_tells_which_project_it_is_about() -> None:
    # Closed or still open: the engineer reads the path. It is only null when none was open.
    schema = plc_contract.load_schema("close_project.output")
    assert schema["required"] == ["closed", "project_path", "errors"]
    failed = _load(FIXTURES / "close_project.output" / "valid" / "no_se_pudo_cerrar.json")
    assert failed["closed"] is False and failed["project_path"]  # type: ignore[index]


def test_close_project_does_not_change_the_existing_tools() -> None:
    # MINOR change: a new tool; every fixture of the tools that existed stays valid.
    for folder in sorted(FIXTURES.iterdir()):
        if folder.name.startswith("close_project"):
            continue
        for path in (folder / "valid").glob("*.json"):
            assert plc_contract.validate(folder.name, _load(path)) == []
