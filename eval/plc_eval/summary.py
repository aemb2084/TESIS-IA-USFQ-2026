"""Summary of the C5 and C4 result files: the tables the evidence and the paper cite.

    uv run python -m plc_eval.summary
    uv run python -m plc_eval.summary --capability c4

Every number comes from ``eval/results/c5-*.json`` or ``eval/results/c4-*.json``. A row whose
project could not be created
(``project_not_created``) or whose server of the model never took the connection
(``model_unreachable``) is a failure of the setup of the run, not a result of the model: it is
counted in ``excluded`` and never enters a rate.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from plc_eval.bank import EVAL_DIR

PLATFORM_NAMES = {"tia": "TIA Portal", "logix": "Studio 5000"}
# Failures of the setup of the run, not results of the model: the project could not be created,
# or the server of the model never took the connection (TESIS-TASK-C5-CANDIDATOS).
EXCLUDED_STATUSES = frozenset({"project_not_created", "model_unreachable"})
HEADER = (
    "| Plataforma | Config. | Corridas | Resueltas | Compilaron | Pasaron la simulación | "
    "A la primera | Corregidas por el ciclo | Rechazos | Costo (USD) | Excluidas |"
)
# C4 adds its own criterion: the networks the task requires unchanged stayed equal.
COLLATERAL_COLUMN = "Sin cambios colaterales"


def _empty() -> dict[str, Any]:
    return {
        "runs": 0,
        "excluded": 0,
        "passed": 0,
        "compiled": 0,
        "functional_passed": 0,
        "collateral_free": 0,
        "first_attempt": 0,
        "corrected": 0,
        "rejections": {},
        "cost_usd": 0.0,
        "seconds": 0.0,
        "unsolved": [],
    }


def models(folder: Path, capability: str = "c5") -> list[str]:
    """The models the result files of one capability declare, sorted."""
    found = {
        json.loads(path.read_text(encoding="utf-8")).get("model", "")
        for path in folder.glob(f"{capability}-*.json")
    }
    return sorted(found)


def summarize(
    folder: Path, capability: str = "c5", model: str | None = None
) -> dict[tuple[str, str], dict[str, Any]]:
    """Totals per (platform, configuration) over the result files of one capability.

    With ``model``, only the files of that model: runs of two models never share a rate.
    """
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for path in sorted(folder.glob(f"{capability}-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if model is not None and data.get("model", "") != model:
            continue
        for row in data["tasks"]:
            group = groups.setdefault((row["platform"], data["config"]), _empty())
            if row["status"] in EXCLUDED_STATUSES:
                group["excluded"] += 1
                continue
            group["runs"] += 1
            group["passed"] += bool(row["passed"])
            group["compiled"] += bool(row["compiled"])
            group["functional_passed"] += bool(row["functional_passed"])
            group["collateral_free"] += bool(row.get("collateral_free"))
            group["first_attempt"] += bool(row["passed"] and row["iterations"] == 1)
            group["corrected"] += bool(row["passed"] and row["rejections"])
            group["cost_usd"] = round(group["cost_usd"] + row["cost_usd"], 6)
            group["seconds"] = round(group["seconds"] + row["seconds"], 2)
            for rejection in row["rejections"]:
                source = rejection["source"]
                group["rejections"][source] = group["rejections"].get(source, 0) + 1
            if not row["passed"]:
                group["unsolved"].append((row["id"], path.name, row["status"]))
    return groups


def table(groups: dict[tuple[str, str], dict[str, Any]], capability: str = "c5") -> list[str]:
    """The summary as a Markdown table, one line per platform and configuration."""
    collateral = capability == "c4"
    header = HEADER
    if collateral:
        header = header.replace("| A la primera", f"| {COLLATERAL_COLUMN} | A la primera")
    lines = [header, "|" + " --- |" * header.count("|", 1)]
    for (platform, config), group in sorted(groups.items()):
        rejections = ", ".join(
            f"{source} {count}" for source, count in sorted(group["rejections"].items())
        )
        lines.append(
            f"| {PLATFORM_NAMES[platform]} | {config} | {group['runs']} | {group['passed']} | "
            f"{group['compiled']} | {group['functional_passed']} | "
            + (f"{group['collateral_free']} | " if collateral else "")
            + f"{group['first_attempt']} | "
            f"{group['corrected']} | {rejections or 'ninguno'} | {group['cost_usd']:.2f} | "
            f"{group['excluded']} |"
        )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="plc_eval.summary")
    parser.add_argument("--capability", choices=["c5", "c4"], default="c5")
    capability = parser.parse_args(argv).capability
    folder = EVAL_DIR / "results"
    for model in models(folder, capability):
        groups = summarize(folder, capability, model)
        print(f"Modelo: {model}")
        print("\n".join(table(groups, capability)))
        for (platform, config), group in sorted(groups.items()):
            for task, file, status in group["unsolved"]:
                where = f"{PLATFORM_NAMES[platform]}, {config}"
                print(f"no resuelta: {task} ({where}) {status} en {file}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
