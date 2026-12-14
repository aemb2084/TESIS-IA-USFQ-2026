"""TESIS-EVAL-MODELO-MENOR: a run can name another model declared in ``plc-agent.toml``.

Given the versioned configuration, when a run asks for a model by its id, then the configuration
it gets has that model with its own effort and prices, and a model that is not declared is an
error instead of a run with the wrong prices.
"""

from pathlib import Path

import pytest

from plc_agent import config as agent_config

ROOT = Path(__file__).resolve().parents[2]

CONFIG = {
    "model": {
        "id": "big",
        "effort": "medium",
        "input_usd_per_mtok": 4.0,
        "output_usd_per_mtok": 20.0,
    },
    "models": {"small": {"effort": "low", "input_usd_per_mtok": 0.1, "output_usd_per_mtok": 0.5}},
    "session": {"retries": 2},
}


def test_a_declared_model_replaces_the_default_with_its_own_effort_and_prices() -> None:
    chosen = agent_config.select_model(CONFIG, "small")

    assert chosen["model"] == {
        "id": "small",
        "effort": "low",
        "input_usd_per_mtok": 0.1,
        "output_usd_per_mtok": 0.5,
    }
    assert chosen["session"] == {"retries": 2}
    assert CONFIG["model"]["id"] == "big"


def test_the_default_model_can_be_named_and_nothing_changes() -> None:
    assert agent_config.select_model(CONFIG, "big") == CONFIG


def test_a_model_that_is_not_declared_is_an_error_that_names_the_declared_ones() -> None:
    with pytest.raises(ValueError, match="big, small"):
        agent_config.select_model(CONFIG, "other")


def test_the_versioned_configuration_keeps_its_model_and_declares_a_smaller_one() -> None:
    config = agent_config.load_config(ROOT)

    assert config["model"]["id"] == "claude-opus-5-5"
    smaller = agent_config.select_model(config, "claude-haiku-5-5")["model"]
    assert smaller["effort"] == config["model"]["effort"]
    assert 0 < smaller["input_usd_per_mtok"] < config["model"]["input_usd_per_mtok"]
    assert 0 < smaller["output_usd_per_mtok"] < config["model"]["output_usd_per_mtok"]
