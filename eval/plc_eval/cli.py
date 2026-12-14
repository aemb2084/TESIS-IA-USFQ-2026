"""Real runs of the bank: Claude, the MCP servers and the engineering software.

Run by hand on the author's machine (it needs TIA Portal V20, Studio 5000 V38, the built
servers and ``ANTHROPIC_API_KEY``):

    dotnet build PlcMcp.slnx
    uv run plc-eval --config A --config B
    uv run plc-eval --config B --platform logix
    uv run plc-eval --capability c5 --config B --task c5-logix-01      # one task: measure the cost
    uv run plc-eval --capability c5 --config A --config B --repetitions 3
    uv run plc-eval --capability c5 --config C --repetitions 3      # three proposals per iteration
    uv run plc-eval --capability c4 --config B --task c4-logix-01      # one task
    uv run plc-eval --capability c4 --config A --config B --repetitions 3

C1 writes ``eval/results/c1-<date>-<config>.json``; C5 writes one file per configuration and
repetition, ``c5-<date>-<config>-r<n>.json``; C4 does the same with the prefix ``c4``. Every
file declares the product version, the model,
the date and the cost. Projects are created under ``eval/work`` (not versioned).
"""

from __future__ import annotations

import argparse
import asyncio
import os
from datetime import datetime
from pathlib import Path

from plc_agent import config as agent_config
from plc_agent.console import theme
from plc_agent.core import Model, ModelError
from plc_agent.model import from_config as model_from_config
from plc_agent.tools import McpToolBox, default_servers
from plc_eval import c4, c5, harness
from plc_eval.bank import EVAL_DIR, load_tasks

ROW = (
    "{mark} {id}  {status}  iteraciones {iterations}  {seconds:.0f} s  USD {cost_usd:.4f}  {reason}"
)
SUMMARY = (
    "Configuración {config}: {passed}/{tasks} cumplen; {compiled} compilaron; "
    "USD {cost_usd:.4f}; {path}"
)
C5_ROW = (
    "{mark} {id}  {status}  iteraciones {iterations}  rechazos [{sources}]  {seconds:.0f} s  "
    "USD {cost_usd:.4f}  {reason}"
)
C4_SUMMARY = (
    "Configuración {config}, repetición {repetition}: {passed}/{tasks} resueltas; {compiled} "
    "compilaron; {functional_passed} pasaron la simulación; {collateral_free} sin cambios "
    "colaterales; {first_attempt} a la primera; USD {cost_usd:.4f}; {path}"
)
ONLY_C5 = "la configuración {configs} solo existe en el banco de C5 (--capability c5)"
MISSING_TIA_PASSWORD = (
    "Falta la variable de entorno PLC_TIA_CPU_PASSWORD: el banco se corre con la CPU protegida, "
    "como las corridas publicadas. Defínala o use --platform logix."
)
C5_SUMMARY = (
    "Configuración {config}, repetición {repetition}: {passed}/{tasks} resueltas; {compiled} "
    "compilaron; {functional_passed} pasaron la simulación; {first_attempt} a la primera; "
    "USD {cost_usd:.4f}; {path}"
)


FIRST_REPETITION = "--first-repetition debe ser 1 o mayor"


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="plc-eval", description="Run a bank for real.")
    parser.add_argument("--capability", choices=["c1", "c5", "c4"], default="c1")
    parser.add_argument("--config", action="append", choices=sorted(harness.CONFIGS), required=True)
    parser.add_argument("--platform", choices=["tia", "logix"])
    parser.add_argument("--task", action="append", help="run only these task ids")
    parser.add_argument(
        "--repetitions", type=int, default=1, help="runs per configuration (C5 and C4)"
    )
    parser.add_argument(
        "--first-repetition",
        type=int,
        default=1,
        help="number of the first repetition, to resume a bank that was cut (C5 and C4)",
    )
    parser.add_argument("--model", help="a model declared in plc-agent.toml instead of [model]")
    arguments = parser.parse_args(argv)
    only_c5 = sorted(set(arguments.config) & harness.C5_ONLY_CONFIGS)
    if only_c5 and arguments.capability != "c5":
        parser.error(ONLY_C5.format(configs=", ".join(only_c5)))
    if arguments.first_repetition < 1:
        parser.error(FIRST_REPETITION)
    return arguments


def repetition_numbers(arguments: argparse.Namespace) -> range:
    """The numbers of the repetitions to run, from ``--first-repetition`` on."""
    first = arguments.first_repetition
    return range(first, first + arguments.repetitions)


def main(argv: list[str] | None = None) -> int:
    arguments = parse(argv)

    root = agent_config.find_repo_root(EVAL_DIR)
    config = agent_config.load_config(root)
    try:
        if arguments.model:
            config = agent_config.select_model(config, arguments.model)
        model = model_from_config(config)
    except (ModelError, ValueError) as error:
        print(theme.status_line("error", str(error)))
        return 1
    if arguments.capability == "c5":
        return _run_c5(arguments, config, root, model)
    if arguments.capability == "c4":
        return _run_c4(arguments, config, root, model)
    tasks = [
        task
        for task in load_tasks()
        if (not arguments.platform or task.platform == arguments.platform)
        and (not arguments.task or task.id in arguments.task)
    ]
    limit = int(config.get("correction_loop", {}).get("max_iterations", 5))
    work = EVAL_DIR / "work" / ("c1-" + datetime.now().strftime("%Y%m%d-%H%M%S"))

    async def run() -> None:
        async with McpToolBox(default_servers(config, root)) as tools:
            for name in arguments.config:
                run_config = harness.RunConfig(name, 1 if name == "A" else limit)
                results = await harness.run_bank(
                    tasks,
                    run_config,
                    model_factory=lambda _task: model,
                    tools=tools,
                    work_dir=work,
                    model_name=model.model_id,
                    progress=lambda row: print(
                        ROW.format(mark="ok " if row["passed"] else "NO ", **row)
                    ),
                )
                path = harness.write_results(results, EVAL_DIR / "results")
                print(
                    SUMMARY.format(
                        config=name,
                        cost_usd=results["cost_usd"],
                        path=Path(path).relative_to(root),
                        **results["summary"],
                    )
                )

    asyncio.run(run())
    return 0


def _run_c5(arguments: argparse.Namespace, config: dict, root: Path, model: Model) -> int:
    tasks = [
        task
        for task in c5.load_tasks()
        if (not arguments.platform or task.platform == arguments.platform)
        and (not arguments.task or task.id in arguments.task)
    ]
    limit = int(config.get("correction_loop", {}).get("max_iterations", 5))
    work = EVAL_DIR / "work" / ("c5-" + datetime.now().strftime("%Y%m%d-%H%M%S"))

    def show(row: dict) -> None:
        sources = ", ".join(rejection["source"] for rejection in row["rejections"])
        print(C5_ROW.format(mark="ok " if row["passed"] else "NO ", sources=sources, **row))

    async def run() -> None:
        async with McpToolBox(default_servers(config, root)) as tools:
            for repetition in repetition_numbers(arguments):
                for name in arguments.config:
                    results = await c5.run_bank(
                        tasks,
                        harness.RunConfig(
                            name,
                            1 if name == "A" else limit,
                            harness.CONFIGS[name].candidates,
                        ),
                        repetition=repetition,
                        model_factory=lambda _task: model,
                        tools=tools,
                        work_dir=work,
                        model_name=model.model_id,
                        progress=show,
                    )
                    path = c5.write_results(results, EVAL_DIR / "results")
                    print(
                        C5_SUMMARY.format(
                            config=name,
                            repetition=repetition,
                            cost_usd=results["cost_usd"],
                            path=Path(path).relative_to(root),
                            **{
                                key: value
                                for key, value in results["summary"].items()
                                if key != "rejections_by_source"
                            },
                        )
                    )

    asyncio.run(run())
    return 0


def missing_tia_password(platforms: set[str], environment: dict[str, str]) -> bool:
    """Whether a run with tasks of TIA Portal lacks the CPU password the bank is run with."""
    return "tia" in platforms and not environment.get("PLC_TIA_CPU_PASSWORD")


def _run_c4(arguments: argparse.Namespace, config: dict, root: Path, model: Model) -> int:
    tasks = [
        task
        for task in c4.load_tasks()
        if (not arguments.platform or task.platform == arguments.platform)
        and (not arguments.task or task.id in arguments.task)
    ]
    # Measured in the runs of C5: without the password every task of TIA Portal is lost.
    if missing_tia_password({task.platform for task in tasks}, dict(os.environ)):
        print(theme.status_line("error", MISSING_TIA_PASSWORD))
        return 1
    limit = int(config.get("correction_loop", {}).get("max_iterations", 5))
    work = EVAL_DIR / "work" / ("c4-" + datetime.now().strftime("%Y%m%d-%H%M%S"))

    def show(row: dict) -> None:
        sources = ", ".join(rejection["source"] for rejection in row["rejections"])
        print(C5_ROW.format(mark="ok " if row["passed"] else "NO ", sources=sources, **row))

    async def run() -> None:
        async with McpToolBox(default_servers(config, root)) as tools:
            for repetition in repetition_numbers(arguments):
                for name in arguments.config:
                    results = await c4.run_bank(
                        tasks,
                        harness.RunConfig(name, 1 if name == "A" else limit),
                        repetition=repetition,
                        model_factory=lambda _task: model,
                        tools=tools,
                        work_dir=work,
                        model_name=model.model_id,
                        progress=show,
                    )
                    path = c4.write_results(results, EVAL_DIR / "results")
                    print(
                        C4_SUMMARY.format(
                            config=name,
                            repetition=repetition,
                            cost_usd=results["cost_usd"],
                            path=Path(path).relative_to(root),
                            **{
                                key: value
                                for key, value in results["summary"].items()
                                if key != "rejections_by_source"
                            },
                        )
                    )

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
