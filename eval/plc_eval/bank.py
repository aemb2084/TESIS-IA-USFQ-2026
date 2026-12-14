"""The bank of benchmark tasks: ``eval/tasks/<capability>/<id>.json``."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

EVAL_DIR = Path(__file__).resolve().parents[1]
TASKS_DIR = EVAL_DIR / "tasks" / "c1"
SCHEMAS_DIR = EVAL_DIR / "schemas"


@dataclass(frozen=True)
class Task:
    """One problem of the bank and what a correct run has to produce."""

    id: str
    platform: str
    prompt: str
    fits: bool
    required: dict[str, int]


def load_schema(name: str) -> dict[str, Any]:
    """A schema of ``eval/schemas`` by name (``task`` or ``result``)."""
    return json.loads((SCHEMAS_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def problems(schema: str, instance: object) -> list[str]:
    """Validation errors of ``instance`` as ``<json pointer>: <message>``; empty when valid."""
    validator = Draft202012Validator(
        load_schema(schema), format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    return [
        "/" + "/".join(str(part) for part in error.absolute_path) + ": " + error.message
        for error in sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))
    ]


def load_tasks(folder: Path | None = None) -> list[Task]:
    """Every task of a folder, in id order; ``ValueError`` when a file breaks the schema."""
    tasks = []
    for path in sorted((folder or TASKS_DIR).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        found = problems("task", data)
        if found:
            raise ValueError(f"{path.name}: {found[0]}")
        tasks.append(
            Task(
                id=data["id"],
                platform=data["platform"],
                prompt=data["prompt"],
                fits=data["expected"]["fits"],
                required=dict(data["expected"]["required"]),
            )
        )
    return tasks
