"""Loader and validator of the contract in ``schemas/``.

The JSON Schema files next to this package are the single source for Python and C#. This
module only reads them: ``validate("project_model", instance)`` returns the list of errors,
each with the JSON Pointer of the invalid field.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

SCHEMAS_DIR = Path(__file__).resolve().parents[1]
_SUFFIX = ".schema.json"


@dataclass(frozen=True)
class ContractError:
    """One validation error: ``path`` is the JSON Pointer of the invalid field."""

    path: str
    message: str


@cache
def _schemas() -> dict[str, dict[str, Any]]:
    return {
        file.name.removesuffix(_SUFFIX): json.loads(file.read_text(encoding="utf-8"))
        for file in sorted(SCHEMAS_DIR.glob(f"*{_SUFFIX}"))
    }


@cache
def _registry() -> Registry:
    return Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in _schemas().values()
    )


def schema_names() -> list[str]:
    """Names of the schemas of the contract, without the ``.schema.json`` suffix."""
    return list(_schemas())


def load_schema(name: str) -> dict[str, Any]:
    """Return the schema called ``name``; ``KeyError`` when the contract has no such schema."""
    return _schemas()[name]


def validate(name: str, instance: object) -> list[ContractError]:
    """Validate ``instance`` against the schema ``name``; an empty list means valid."""
    validator = Draft202012Validator(load_schema(name), registry=_registry())
    return [
        # A JSON Pointer: "" is the instance itself, as the C# validator reports it.
        ContractError(
            path="".join(f"/{part}" for part in error.absolute_path), message=error.message
        )
        for error in sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))
    ]
