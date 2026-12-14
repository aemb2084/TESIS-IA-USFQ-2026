"""TESIS-TASK-C4-EDITAR-BLOQUE: the comparison of two neutral Ladder blocks, network by network.

Code decides what an edit changed, not the model: two networks are equal when their title,
conditions and outputs are equal. Numbers start at 1; ``changed`` and ``removed`` number the
networks of the block that was read and ``added`` those of the edited block.
"""

import copy
import json
from pathlib import Path
from typing import Any

import plc_contract
from mcp_dominio.ladder_diff import diff_ladder_blocks

FIXTURES = Path(plc_contract.SCHEMAS_DIR) / "fixtures"


def block(name: str) -> dict[str, Any]:
    path = FIXTURES / "ladder_block" / "valid" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def edit(name: str) -> dict[str, Any]:
    path = FIXTURES / "ladder_edit" / "valid" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def network(operand: str = "Motor", target: str = "Enclavado") -> dict[str, Any]:
    return {
        "title": "Nueva",
        "conditions": [{"instruction": "NO", "operand": operand}],
        "outputs": [{"instruction": "SET", "operand": target}],
    }


def test_given_the_same_block_then_nothing_changed() -> None:
    timer = block("temporizador")

    assert diff_ladder_blocks(timer, copy.deepcopy(timer)) == {
        "changed": [],
        "added": [],
        "removed": [],
        "interface_changes": [],
        "name_changed": False,
        "errors": [],
    }


def test_given_another_preset_in_the_second_network_then_only_that_network_changed() -> None:
    diff = diff_ladder_blocks(block("temporizador"), edit("cambiar_preajuste")["block"])

    assert diff["changed"] == [{"index": 2, "new_index": 2}]
    assert diff["added"] == [] and diff["removed"] == []
    assert diff["interface_changes"] == []


def test_given_only_another_title_then_the_network_changed() -> None:
    after = block("temporizador")
    after["networks"][0]["title"] = "Otro título"

    assert diff_ladder_blocks(block("temporizador"), after)["changed"] == [
        {"index": 1, "new_index": 1}
    ]


def test_given_a_network_at_the_end_then_it_is_added_and_the_rest_did_not_change() -> None:
    diff = diff_ladder_blocks(block("arranque_paro"), edit("agregar_red")["block"])

    assert (diff["changed"], diff["added"], diff["removed"]) == ([], [2], [])


def test_given_a_network_in_the_middle_then_the_ones_after_it_are_not_changes() -> None:
    after = block("temporizador")
    after["networks"].insert(1, network())

    diff = diff_ladder_blocks(block("temporizador"), after)

    assert (diff["changed"], diff["added"], diff["removed"]) == ([], [2], [])


def test_given_a_removed_network_and_a_changed_one_then_each_is_reported_as_what_it_is() -> None:
    diff = diff_ladder_blocks(block("temporizador"), edit("quitar_red")["block"])

    assert diff["changed"] == [{"index": 2, "new_index": 2}]
    assert diff["removed"] == [3]
    assert diff["added"] == []


def test_given_two_changed_networks_then_both_are_reported_in_order() -> None:
    after = block("temporizador")
    after["networks"][0]["conditions"].append({"instruction": "NC", "operand": "Motor"})
    after["networks"][2]["conditions"].append({"instruction": "NC", "operand": "Paro"})

    diff = diff_ladder_blocks(block("temporizador"), after)

    assert diff["changed"] == [{"index": 1, "new_index": 1}, {"index": 3, "new_index": 3}]


def test_given_every_network_replaced_and_one_more_then_the_extra_one_is_added() -> None:
    before = block("arranque_paro")
    after = copy.deepcopy(before)
    after["networks"] = [network("Arranque", "Motor"), network("Paro", "Motor")]

    diff = diff_ladder_blocks(before, after)

    assert diff["changed"] == [{"index": 1, "new_index": 1}]
    assert diff["added"] == [2]


def test_given_a_new_internal_variable_then_it_is_an_interface_change_of_statics() -> None:
    after = block("temporizador")
    after["interface"]["statics"].append({"name": "Listo", "type": "BOOL"})

    diff = diff_ladder_blocks(block("temporizador"), after)

    assert diff["interface_changes"] == [
        {
            "section": "statics",
            "name": "Listo",
            "change": "added",
            "before": None,
            "after": {"name": "Listo", "type": "BOOL"},
        }
    ]
    assert diff["changed"] == []


def test_given_changes_of_inputs_and_outputs_then_each_one_is_reported() -> None:
    before = block("temporizador")
    after = copy.deepcopy(before)
    after["interface"]["inputs"][1]["type"] = "INT"
    after["interface"]["inputs"].append({"name": "Emergencia", "type": "BOOL"})
    after["interface"]["outputs"] = []

    changes = diff_ladder_blocks(before, after)["interface_changes"]

    assert [(item["section"], item["name"], item["change"]) for item in changes] == [
        ("inputs", "Paro", "changed"),
        ("inputs", "Emergencia", "added"),
        ("outputs", "Motor", "removed"),
    ]
    assert changes[0]["before"] == {"name": "Paro", "type": "BOOL"}
    assert changes[0]["after"] == {"name": "Paro", "type": "INT"}


def test_given_the_same_inputs_in_another_order_then_they_moved() -> None:
    # The order of inputs and outputs is the order of the operands of the call.
    after = block("temporizador")
    after["interface"]["inputs"].reverse()

    changes = diff_ladder_blocks(block("temporizador"), after)["interface_changes"]

    assert {(item["section"], item["change"]) for item in changes} == {("inputs", "moved")}
    assert [item["name"] for item in changes] == ["Paro", "Arranque"]


def test_given_names_that_differ_only_in_case_then_they_are_the_same_variable() -> None:
    after = block("temporizador")
    after["interface"]["statics"][0]["name"] = "ENCLAVADO"

    changes = diff_ladder_blocks(block("temporizador"), after)["interface_changes"]

    assert [(item["name"], item["change"]) for item in changes] == [("Enclavado", "changed")]


def test_given_another_block_name_then_it_is_reported() -> None:
    after = block("temporizador")
    after["name"] = "Motor_Retardo_V2"

    assert diff_ladder_blocks(block("temporizador"), after)["name_changed"] is True


def test_given_a_block_outside_the_contract_then_it_comes_back_as_data_with_the_path() -> None:
    after = block("temporizador")
    after["networks"][0]["outputs"] = []

    diff = diff_ladder_blocks(block("temporizador"), after)

    assert diff["changed"] == [] and diff["added"] == [] and diff["removed"] == []
    assert diff["errors"] == [
        {"block": "after", "path": "/networks/0/outputs", "message": diff["errors"][0]["message"]}
    ]


def test_the_comparison_is_deterministic_and_does_not_touch_its_inputs() -> None:
    before = block("todas_las_instrucciones")
    after = copy.deepcopy(before)
    del after["networks"][4]
    after["networks"].append(network("Marcha", "Activo"))
    kept = (copy.deepcopy(before), copy.deepcopy(after))

    first = diff_ladder_blocks(before, after)
    second = diff_ladder_blocks(before, after)

    assert first == second
    assert (before, after) == kept
    assert first["removed"] == [5] and first["added"] == [14]


def test_given_a_removed_network_before_a_changed_one_then_they_pair_by_likeness() -> None:
    # Found by the bank of C4: network 2 is removed and network 3 (same title, same coil)
    # changes. Pairing by position would say that 2 changed into the old 3 and that 3 was removed.
    before = block("temporizador")
    after = copy.deepcopy(before)
    del after["networks"][1]
    after["networks"][1]["conditions"] = [{"instruction": "NO", "operand": "Enclavado"}]

    diff = diff_ladder_blocks(before, after)

    assert diff["changed"] == [{"index": 3, "new_index": 2}]
    assert diff["removed"] == [2]
    assert diff["added"] == []


def test_given_an_added_network_before_a_changed_one_then_the_changed_one_keeps_its_pair() -> None:
    before = block("temporizador")
    after = copy.deepcopy(before)
    after["networks"][2]["conditions"].append({"instruction": "NC", "operand": "Paro"})
    after["networks"].insert(2, network("Enclavado", "Enclavado"))

    diff = diff_ladder_blocks(before, after)

    assert diff["changed"] == [{"index": 3, "new_index": 4}]
    assert diff["added"] == [3]
