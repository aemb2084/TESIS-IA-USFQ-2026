"""TESIS-TASK-C5-CANDIDATOS: several proposals of the model per iteration of the C5 loop.

In every iteration the model is asked up to ``candidates`` times with the same request. Code
checks each proposal with the stages that do not touch the engineering software (contract,
required interface, verifier and, when there is a test, the simulation of the intermediate model)
and keeps the one that gets furthest; only that one goes through the whole loop. A proposal that
passes everything ends the sampling of its iteration. With ``candidates`` 1 the loop is the one of
configuration B.
"""

import asyncio
import copy
from pathlib import Path
from typing import Any

import pytest

from fakes import FakeModel, FakeTools, FakeUi, block_fixture, test_case_fixture
from plc_agent.c5 import BlockTarget, C5Flow
from plc_agent.core import ModelError, Outcome, Settings

TEXT = "Crea un bloque de arranque y paro de un motor con enclavamiento"
TEST = test_case_fixture("arranque_paro")


def target() -> BlockTarget:
    return BlockTarget(
        platform="tia",
        project_path="D:/trabajo/Mezcladora_01.ap20",
        input_tags=[f"DI_{index:03d}" for index in range(4)],
        output_tags=[f"DO_{index:03d}" for index in range(4)],
    )


def good() -> dict[str, Any]:
    return block_fixture("arranque_paro")


def no_contract() -> dict[str, Any]:
    """A block the contract rejects: it has no networks."""
    block = good()
    block["networks"] = []
    return block


def undeclared() -> dict[str, Any]:
    """A block the verifier rejects: a contact on a variable that is not declared."""
    block = good()
    block["networks"][0]["conditions"][1]["operand"] = "Emergencia"
    return block


def no_latch(title: str = "Enclavamiento del motor") -> dict[str, Any]:
    """A block that compiles but fails the test: the motor does not stay on."""
    block = good()
    block["networks"][0]["conditions"][0] = {"instruction": "NO", "operand": "Arranque"}
    block["networks"][0]["title"] = title
    return block


def run(
    tmp_path: Path,
    blocks: list[dict[str, Any] | None],
    candidates: int = 3,
    max_iterations: int = 5,
    model: FakeModel | None = None,
    test: dict[str, Any] | None = TEST,
) -> tuple[Outcome, FakeModel, FakeTools, FakeUi]:
    model = model or FakeModel(blocks=blocks)
    tools = FakeTools()
    ui = FakeUi()
    settings = Settings(
        work_dir=tmp_path, max_iterations=max_iterations, color=False, candidates=candidates
    )
    outcome = asyncio.run(C5Flow(model, tools, ui, settings).run(TEXT, target(), test=test))
    return outcome, model, tools, ui


def test_by_default_there_is_one_proposal_per_iteration() -> None:
    assert Settings(work_dir=Path(".")).candidates == 1


def test_one_proposal_per_iteration_counts_one_proposal_per_iteration(tmp_path: Path) -> None:
    outcome, model, _, _ = run(tmp_path, [no_latch(), good()], candidates=1)

    assert outcome.status == "compiled"
    assert outcome.iterations == 2
    assert outcome.proposals == 2
    assert len(model.block_calls) == 2


def test_given_three_candidates_the_one_that_passes_everything_is_the_one_imported(
    tmp_path: Path,
) -> None:
    outcome, model, tools, _ = run(tmp_path, [no_contract(), undeclared(), good()])

    assert outcome.status == "compiled"
    assert outcome.functional_passed is True
    assert outcome.iterations == 1
    assert outcome.proposals == 3
    assert outcome.rejections == []
    assert len(model.block_calls) == 3
    assert tools.names().count("import_block") == 1
    imported = next(arguments for _, tool, arguments in tools.calls if tool == "import_block")
    assert imported["block"] == good()


def test_a_proposal_that_passes_everything_ends_the_sampling_of_its_iteration(
    tmp_path: Path,
) -> None:
    outcome, model, _, _ = run(tmp_path, [good(), undeclared(), no_contract()])

    assert outcome.status == "compiled"
    assert outcome.proposals == 1
    assert len(model.block_calls) == 1


def test_every_candidate_of_an_iteration_gets_the_same_request(tmp_path: Path) -> None:
    _, model, _, _ = run(tmp_path, [no_contract(), undeclared(), good()])

    assert model.block_calls[0] == model.block_calls[1] == model.block_calls[2]
    assert model.block_calls[0]["previous_block"] is None


def test_given_no_candidate_passes_the_one_that_gets_furthest_goes_on_and_is_fed_back(
    tmp_path: Path,
) -> None:
    outcome, model, tools, _ = run(
        tmp_path,
        [undeclared(), no_latch(), no_contract(), good()],
        max_iterations=2,
    )

    # Iteration 1: the block that fails the simulation got further than the other two.
    assert outcome.rejections[0]["iteration"] == 1
    assert outcome.rejections[0]["source"] == "simulation"
    imported = [arguments["block"] for _, tool, arguments in tools.calls if tool == "import_block"]
    assert imported[0] == no_latch()
    # Iteration 2 is told about that block and its errors, not about the others.
    second = model.block_calls[3]
    assert second["previous_block"] == no_latch()
    assert second["errors"][0]["source"] == "simulation"
    assert outcome.status == "compiled"
    assert outcome.iterations == 2
    assert outcome.proposals == 4


def test_between_two_rejected_candidates_the_verifier_beats_the_contract(tmp_path: Path) -> None:
    outcome, _, tools, _ = run(
        tmp_path, [no_contract(), undeclared(), no_contract()], max_iterations=1
    )

    assert [item["source"] for item in outcome.rejections] == ["verifier"]
    assert "import_block" not in tools.names()
    assert outcome.block == undeclared()


def test_a_tie_keeps_the_first_candidate(tmp_path: Path) -> None:
    first, second = no_latch("Primera"), no_latch("Segunda")

    outcome, _, _, _ = run(tmp_path, [first, second, no_contract()], max_iterations=1)

    assert outcome.block == first
    assert outcome.status == "not_correct"


def test_a_candidate_equal_to_the_previous_block_is_not_chosen_again(tmp_path: Path) -> None:
    outcome, model, _, _ = run(
        tmp_path,
        [no_latch(), no_contract(), undeclared(), no_latch(), undeclared(), good()],
        max_iterations=2,
    )

    # Iteration 2 got: the same block again, a verifier failure and a correct block.
    assert len(model.block_calls) == 6
    assert outcome.status == "compiled"
    assert outcome.block == good()


def test_when_every_candidate_repeats_the_previous_block_the_loop_stops_and_says_so(
    tmp_path: Path,
) -> None:
    outcome, model, _, ui = run(tmp_path, [no_latch()])  # the fake model repeats its only block

    assert outcome.iterations == 2
    # Iteration 1 asks three times (the copies are not proposals of their own); iteration 2
    # asks three times and gets nothing new.
    assert len(model.block_calls) == 3 + 3
    assert outcome.proposals == 1
    assert "repitió la misma propuesta" in ui.text
    assert outcome.status == "not_correct"


def test_a_candidate_without_a_block_is_skipped(tmp_path: Path) -> None:
    outcome, _, _, _ = run(tmp_path, [None, good()])

    assert outcome.status == "compiled"
    assert outcome.iterations == 1
    assert outcome.proposals == 1


def test_when_no_candidate_has_a_block_the_model_is_said_to_give_none(tmp_path: Path) -> None:
    outcome, model, _, ui = run(tmp_path, [None])

    assert len(model.block_calls) == 3
    assert outcome.status == "not_compiled"
    assert "no propuso un bloque" in ui.text


def test_a_candidate_whose_call_fails_is_skipped_when_another_one_answers(tmp_path: Path) -> None:
    class OneFails(FakeModel):
        def generate_block(self, request: dict) -> dict:
            if not self.block_calls:
                self.block_calls.append(copy.deepcopy(request))
                raise ModelError("El modelo de lenguaje no respondió: finish_reason length")
            return super().generate_block(request)

    outcome, model, _, _ = run(tmp_path, [], model=OneFails(blocks=[good()]))

    assert outcome.status == "compiled"
    assert len(model.block_calls) == 2


def test_when_every_candidate_call_fails_the_error_is_raised(tmp_path: Path) -> None:
    class AllFail(FakeModel):
        def generate_block(self, request: dict) -> dict:
            self.block_calls.append(copy.deepcopy(request))
            raise ModelError("El modelo de lenguaje no respondió: finish_reason length")

    model = AllFail()
    with pytest.raises(ModelError):
        run(tmp_path, [], model=model)
    assert len(model.block_calls) == 3


def test_without_a_test_case_the_candidates_are_ranked_without_simulating(tmp_path: Path) -> None:
    outcome, model, tools, _ = run(tmp_path, [undeclared(), no_latch()], test=None)

    # Without a test, a block that passes the verifier passes everything code can check.
    assert outcome.status == "compiled"
    assert outcome.block == no_latch()
    assert len(model.block_calls) == 2
    assert "simulate_ladder_block" not in tools.names()


def test_the_engineer_is_told_how_many_proposals_were_compared(tmp_path: Path) -> None:
    _, _, _, ui = run(tmp_path, [no_contract(), undeclared(), good()])

    assert "3 propuestas" in ui.text
