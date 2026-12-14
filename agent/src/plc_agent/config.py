"""Two-layer configuration loader.

``plc-agent.toml`` is versioned and holds the defaults, with no secrets.
``plc-agent.local.toml`` is ignored by git and holds machine paths and local
overrides. The local file is applied on top of the defaults, table by table.
Secrets come from environment variables or from ``[secrets]`` of the local file (see ``secret``).
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

DEFAULT_FILE = "plc-agent.toml"
LOCAL_FILE = "plc-agent.local.toml"


def find_repo_root(start: Path | None = None) -> Path:
    """Return the first folder, from ``start`` upwards, that holds ``plc-agent.toml``."""
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / DEFAULT_FILE).is_file():
            return folder
    raise FileNotFoundError(f"{DEFAULT_FILE} not found from {here} upwards")


def merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Merge ``override`` into a copy of ``base``; nested tables merge key by key."""
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config(root: Path | None = None) -> dict[str, Any]:
    """Load the default configuration and apply the local file on top, if it exists."""
    folder = root if root is not None else find_repo_root()
    with (folder / DEFAULT_FILE).open("rb") as handle:
        config = tomllib.load(handle)
    local = folder / LOCAL_FILE
    if local.is_file():
        with local.open("rb") as handle:
            config = merge(config, tomllib.load(handle))
    return config


def select_model(config: dict[str, Any], model_id: str) -> dict[str, Any]:
    """The configuration with ``model_id`` as its model, taken from ``[models]``.

    A model that is not declared is an error: its effort and prices would be someone else's.
    """
    default = config["model"]
    if model_id == default["id"]:
        return config
    declared = config.get("models", {})
    if model_id not in declared:
        known = ", ".join(sorted({default["id"], *declared}))
        raise ValueError(f"model {model_id} is not declared in {DEFAULT_FILE}; declared: {known}")
    return {**config, "model": {"id": model_id, **declared[model_id]}}


def secret(config: dict[str, Any], name: str) -> str | None:
    """Return a secret by its environment-variable name, or ``None`` when it is not set.

    The environment variable wins; otherwise the key of the same name in lower case under
    ``[secrets]`` of ``plc-agent.local.toml``. Secrets are never logged or printed.
    """
    value = os.environ.get(name) or config.get("secrets", {}).get(name.lower())
    return value or None
