"""TESIS-EVAL-QWEN3-CODER: the bank can name ``qwen3-coder:30b`` with ``--model``.

The model is served by Ollama with the OpenAI-compatible API on another machine of the local
network, like the ``qwen2.5-coder`` family: its address comes from ``PLC_MODEL_BASE_URL`` or
``plc-agent.local.toml``, never from the versioned file, and it costs nothing per token.
"""

from pathlib import Path

from plc_agent import config as agent_config

ROOT = Path(__file__).resolve().parents[2]
MODEL_ID = "qwen3-coder:30b"


def test_qwen3_coder_is_declared_as_an_open_model_on_this_machine() -> None:
    declared = agent_config.load_config(ROOT)["models"][MODEL_ID]
    assert declared["provider"] == "openai_compatible"
    assert declared["base_url"] == "http://localhost:11434/v1"


def test_qwen3_coder_retries_a_refused_connection_and_costs_nothing() -> None:
    declared = agent_config.load_config(ROOT)["models"][MODEL_ID]
    assert declared["retries"] >= 1
    assert declared["retry_wait_seconds"] >= 1
    assert declared["input_usd_per_mtok"] == 0.0
    assert declared["output_usd_per_mtok"] == 0.0
