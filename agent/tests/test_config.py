"""TESIS-BUILD-BASE: the loader reads the defaults and applies the local file on top."""

from pathlib import Path

import pytest

from plc_agent.config import find_repo_root, load_config, merge

REPO_ROOT = Path(__file__).resolve().parents[2]


def write(folder: Path, name: str, text: str) -> None:
    (folder / name).write_text(text, encoding="utf-8")


def test_defaults_only(tmp_path: Path) -> None:
    write(tmp_path, "plc-agent.toml", '[model]\nid = "claude-opus-5-5"\n')
    assert load_config(tmp_path) == {"model": {"id": "claude-opus-5-5"}}


def test_local_file_overrides_key_by_key(tmp_path: Path) -> None:
    write(tmp_path, "plc-agent.toml", '[model]\nid = "a"\neffort = "high"\n[paths]\nwork = "x"\n')
    write(tmp_path, "plc-agent.local.toml", '[model]\neffort = "low"\n')
    assert load_config(tmp_path) == {
        "model": {"id": "a", "effort": "low"},
        "paths": {"work": "x"},
    }


def test_merge_does_not_change_its_inputs() -> None:
    base = {"a": {"b": 1}}
    merge(base, {"a": {"b": 2}})
    assert base == {"a": {"b": 1}}


def test_missing_default_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        find_repo_root(tmp_path)


def test_versioned_defaults_load() -> None:
    config = load_config(REPO_ROOT)
    assert config["model"]["id"] == "claude-opus-5-5"
    assert config["correction_loop"]["max_iterations"] == 5
    assert config["session"]["retries"] >= 1
