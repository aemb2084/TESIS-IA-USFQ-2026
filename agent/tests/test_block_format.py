"""TESIS-BUGFIX-C5-ESQUEMA-MODELO: the flat block format the model writes.

Measured with the real API: the contract schema of ``ladder_block`` as a structured output is
rejected ("The compiled grammar is too large"). The model gets a smaller, flat schema (every field
required, no alternatives per instruction) and code turns its answer into the ``ladder_block`` of
the contract, which is then validated as before.
"""

import json
from pathlib import Path

import pytest

import plc_contract
from fakes import block_fixture
from plc_agent.block_format import (
    edit_schema,
    generation_schema,
    network_schema,
    to_flat,
    to_flat_edit,
    to_ladder_block,
    to_ladder_edit,
    to_ladder_network,
)

FIXTURES = sorted(
    (Path(plc_contract.SCHEMAS_DIR) / "fixtures" / "ladder_block" / "valid").glob("*.json")
)


def count(node: object, key: str) -> int:
    if isinstance(node, dict):
        return sum(count(value, key) for value in node.values()) + (1 if key in node else 0)
    if isinstance(node, list):
        return sum(count(item, key) for item in node)
    return 0


def objects(node: object) -> list[dict]:
    found = []
    if isinstance(node, dict):
        if node.get("type") == "object":
            found.append(node)
        for value in node.values():
            found += objects(value)
    elif isinstance(node, list):
        for item in node:
            found += objects(item)
    return found


def test_the_schema_for_the_model_is_flat_no_alternatives_and_no_optional_fields() -> None:
    schema = generation_schema()

    assert count(schema, "anyOf") == 0
    assert count(schema, "$ref") == 0
    for item in objects(schema):
        assert item["additionalProperties"] is False
        assert set(item["required"]) == set(item["properties"])
    text = json.dumps(schema)
    for keyword in ('"pattern"', '"minimum"', '"maximum"', '"minItems"', '"minLength"'):
        assert keyword not in text


def test_the_schema_for_the_model_is_much_smaller_than_the_contract_schema() -> None:
    contract = len(json.dumps(plc_contract.load_schema("ladder_block")))
    flat = len(json.dumps(generation_schema()))

    assert flat < contract / 2


def test_the_schema_keeps_every_instruction_and_two_levels_of_branches() -> None:
    schema = generation_schema()
    network = schema["properties"]["networks"]["items"]["properties"]
    level0 = network["conditions"]["items"]
    level1 = level0["properties"]["branches"]["items"]["items"]
    level2 = level1["properties"]["branches"]["items"]["items"]

    assert set(level0["properties"]["instruction"]["enum"]) == {
        "NO", "NC", "P", "N", "OR", "EQ", "NE", "GT", "GE", "LT", "LE",
    }  # fmt: skip
    assert "OR" in level1["properties"]["instruction"]["enum"]
    assert "OR" not in level2["properties"]["instruction"]["enum"]
    assert "branches" not in level2["properties"]
    assert set(network["outputs"]["items"]["properties"]["instruction"]["enum"]) == {
        "COIL", "SET", "RESET", "TON", "TOF", "CTU", "CTD", "ADD", "SUB", "MUL", "DIV", "MOVE",
    }  # fmt: skip


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.stem)
def test_every_valid_block_survives_the_round_trip_through_the_flat_format(path: Path) -> None:
    block = json.loads(path.read_text(encoding="utf-8"))

    flat = to_flat(block)
    back = to_ladder_block(flat)

    assert back == block
    assert plc_contract.validate("ladder_block", back) == []


def test_the_fields_an_instruction_does_not_use_are_dropped() -> None:
    flat = to_flat(block_fixture("temporizador"))
    timer = flat["networks"][1]["outputs"][0]
    # A model fills what it does not use with anything: it must not reach the contract.
    timer.update(operand="Motor", preset=7, reset="Paro", in1="1", in2="2", out="Motor")
    contact = flat["networks"][1]["conditions"][0]
    contact.update(memory="Enclavado", left="1", right="2", branches=[[]])

    block = to_ladder_block(flat)

    assert block["networks"][1]["outputs"][0] == {
        "instruction": "TON",
        "instance": "Retardo",
        "preset_ms": 5000,
    }
    assert block["networks"][1]["conditions"][0] == {"instruction": "NO", "operand": "Enclavado"}


@pytest.mark.parametrize(
    ("kind", "text", "expected"),
    [
        ("BOOL", "true", True),
        ("BOOL", "FALSE", False),
        ("INT", "100", 100),
        ("REAL", "1.5", 1.5),
        ("REAL", "20", 20.0),
        ("TIME", "2000", 2000),
    ],
)
def test_an_initial_value_written_as_text_becomes_a_value_of_the_type(
    kind: str, text: str, expected: object
) -> None:
    flat = to_flat(block_fixture("arranque_paro"))
    flat["interface"]["statics"].append({"name": "Extra", "type": kind, "initial": text})

    block = to_ladder_block(flat)

    value = block["interface"]["statics"][0]["initial"]
    assert value == expected and type(value) is type(expected)


def test_an_empty_initial_value_means_none_and_nonsense_is_left_for_the_contract() -> None:
    flat = to_flat(block_fixture("arranque_paro"))
    flat["interface"]["statics"].append({"name": "Sin", "type": "INT", "initial": ""})
    flat["interface"]["statics"].append({"name": "Mal", "type": "INT", "initial": "mucho"})

    block = to_ladder_block(flat)

    assert "initial" not in block["interface"]["statics"][0]
    # Not a number: it is kept as text so that the contract rejects it and the model is told.
    assert block["interface"]["statics"][1]["initial"] == "mucho"
    assert plc_contract.validate("ladder_block", block) != []


def test_an_unknown_instruction_is_kept_so_that_the_contract_rejects_it() -> None:
    flat = to_flat(block_fixture("arranque_paro"))
    flat["networks"][0]["outputs"][0]["instruction"] = "JMP"

    block = to_ladder_block(flat)

    assert block["networks"][0]["outputs"][0]["instruction"] == "JMP"
    assert plc_contract.validate("ladder_block", block) != []


def test_something_that_is_not_a_block_comes_back_as_it_is() -> None:
    assert to_ladder_block({"name": "X"}) == {"name": "X"}
    assert to_ladder_block(None) is None


# ---- TESIS-TASK-C4-CONTRATO: the flat format of an edit proposal

EDITS = sorted(
    (Path(plc_contract.SCHEMAS_DIR) / "fixtures" / "ladder_edit" / "valid").glob("*.json")
)


def test_c4_scenario3_the_edit_schema_of_the_model_has_no_recursion_and_no_references() -> None:
    schema = edit_schema()
    text = json.dumps(schema)

    assert '"$ref"' not in text and '"$defs"' not in text and '"anyOf"' not in text
    assert schema["required"] == list(schema["properties"])
    assert set(schema["properties"]) == {
        "possible",
        "explanation",
        "changed_networks",
        "added_networks",
        "removed_networks",
        "block",
    }
    # The block is the flat block the model already writes for C5.
    assert schema["properties"]["block"] == generation_schema()


@pytest.mark.parametrize("path", EDITS, ids=lambda path: path.stem)
def test_c4_scenario3_every_valid_edit_survives_the_round_trip_through_the_flat_format(
    path: Path,
) -> None:
    edit = json.loads(path.read_text(encoding="utf-8"))

    first = to_ladder_edit(to_flat_edit(edit))
    second = to_ladder_edit(to_flat_edit(edit))

    assert first == edit
    assert first == second
    assert plc_contract.validate("ladder_edit", first) == []


def test_c4_an_edit_that_is_not_possible_has_no_block_whatever_the_model_wrote() -> None:
    flat = to_flat_edit(json.loads(EDITS[0].read_text(encoding="utf-8")))
    flat["possible"] = False

    edit = to_ladder_edit(flat)

    assert edit["block"] is None
    assert plc_contract.validate("ladder_edit", edit) == []


def test_c4_something_that_is_not_an_edit_comes_back_as_it_is() -> None:
    assert to_ladder_edit({"possible": True}) == {"possible": True}
    assert to_ladder_edit(None) is None


# ---- TESIS-TASK-C4-EDITAR-RED: the flat format of one network


def test_c4_the_network_schema_of_the_model_is_the_network_of_the_flat_block() -> None:
    schema = network_schema()

    assert schema == generation_schema()["properties"]["networks"]["items"]
    assert '"$ref"' not in json.dumps(schema)


def test_c4_a_flat_network_becomes_a_network_of_the_contract() -> None:
    block = block_fixture("temporizador")
    flat = to_flat(block)["networks"][1]
    flat["outputs"][0].update(operand="Motor", preset=7)

    network = to_ladder_network(flat)

    assert network == block["networks"][1]
    assert to_ladder_network({"title": "x"}) == {"title": "x"}
