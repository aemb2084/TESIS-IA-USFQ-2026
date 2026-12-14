"""Test doubles of the agent: a scripted model, scripted platform servers and a scripted engineer.

The domain server is not faked: the tools of mcp-dominio are called in process, so the agent is
tested against the real deterministic rules.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path, PureWindowsPath
from typing import Any

import plc_contract
from mcp_dominio import (
    hardware,
    ladder_diff,
    ladder_simulator,
    ladder_verifier,
    model,
    verifier,
)

REQUEST = {
    "platform": "logix",
    "project_name": "Mezcladora_01",
    "signals": {"DI": 24, "DO": 10, "AI": 4, "AO": 2},
    "reserve_percent": 20,
}

HARDWARE_ERROR = {
    "platform": "logix",
    "location": {},
    "kind": "hardware",
    "message": "El perfil del módulo no está instalado en Studio 5000.",
    "original_message": "RxIOCsE_PROFILE_NOT_FOUND - Module profile could not be found.",
}

PROTECTION_ERROR = {
    "platform": "tia",
    "location": {},
    "kind": "protection",
    "message": "Falta la contraseña de acceso total de la CPU (protección de acceso).",
    "original_message": "the password for full access (no protection) must be set.",
}


COMPILER_ERROR = {
    "platform": "tia",
    "location": {"block": "Motor_Retardo", "network": 2},
    "kind": "syntax",
    "message": "El compilador de TIA Portal rechazó la lógica del bloque.",
    "original_message": "The data type Int of the actual parameter does not match Bool.",
}


def block_fixture(name: str) -> dict[str, Any]:
    """A valid ``ladder_block`` fixture of the contract."""
    path = Path(plc_contract.SCHEMAS_DIR) / "fixtures" / "ladder_block" / "valid" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_case_fixture(name: str) -> dict[str, Any]:
    """A valid ``ladder_test`` fixture of the contract."""
    path = Path(plc_contract.SCHEMAS_DIR) / "fixtures" / "ladder_test" / "valid" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


test_case_fixture.__test__ = False  # a helper, not a test


def edit_fixture(name: str) -> dict[str, Any]:
    """A valid ``ladder_edit`` fixture of the contract."""
    path = Path(plc_contract.SCHEMAS_DIR) / "fixtures" / "ladder_edit" / "valid" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def exported_block(platform: str, block: dict[str, Any]) -> dict[str, Any]:
    """What ``export_block`` returns for a block that is wholly inside the neutral Ladder."""
    first = 1 if platform == "tia" else 0
    return {
        "name": block["name"],
        "kind": "function_block" if platform == "tia" else "aoi",
        "language": "LAD" if platform == "tia" else "RLL",
        "interface": copy.deepcopy(block["interface"]),
        "block": copy.deepcopy(block),
        "networks": [
            {"index": first + position, "status": "converted", "network": copy.deepcopy(network)}
            for position, network in enumerate(block["networks"])
        ],
        "errors": [],
    }


def _contract_fixture(tool: str, name: str) -> dict[str, Any]:
    path = Path(plc_contract.SCHEMAS_DIR) / "fixtures" / f"{tool}.output" / "valid" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


_READ_SENTENCE = re.compile(
    r"^\s*[¿¡]?\s*(qu[eé]\s+(tiene|hay)|mu[eé]stra(me)?|mostrar|l[eé]e(me)?|leer|ver|"
    r"lista(r)?|dime\s+qu[eé])\b",
    re.IGNORECASE,
)
_EDIT_SENTENCE = re.compile(
    r"^\s*[¿¡]?\s*("
    r"cambi[ae]\w*|modific\w+|edit[ae]\w*|ajust[ae]\w*|corr[ie]g\w+|quit[ae]\w*|elimin[ae]\w*|"
    r"borr[ae]\w*|reemplaz\w+|sustitu\w+|agr[eé]g\w+|a[ñn]ad\w+|pon\w*|"
    r"en\s+(el\s+|la\s+)?((bloque|fb|aoi|rutina)\s+)?[A-Za-z_]\w*\s*[,:]"
    r")(?!\w)",
    re.IGNORECASE,
)
_NEW_SENTENCE = re.compile(
    r"\b(crea\w*|genera\w*|nuev[oa])\b|\bun(a)?\s+(bloque|fb|aoi|proyecto)\b", re.IGNORECASE
)
_BLOCK_SENTENCE = re.compile(r"\b(bloque|bloques|fb|aoi)\b", re.IGNORECASE)


def scripted_intent(text: str) -> str:
    """What the sentences the scripted engineer of the suites writes ask for.

    A stand-in for the routing of the model, enough for the sentences of the tests: the suites
    of each flow test what happens after the request was understood. The real model classifies
    the same sentences in the ``e2e`` test of the router.
    """
    if _READ_SENTENCE.search(text):
        return "read"
    if _EDIT_SENTENCE.search(text) and not _NEW_SENTENCE.search(text):
        return "edit"
    if _BLOCK_SENTENCE.search(text):
        return "create_block"
    return "create_project"


class FakeModel:
    """Answers ``route``, ``interpret``, ``propose_fix``, ``generate_block`` and the edits."""

    def __init__(
        self,
        interpretations: list[dict[str, Any]] | None = None,
        fixes: list[dict[str, Any]] | None = None,
        blocks: list[dict[str, Any] | None] | None = None,
        edits: list[dict[str, Any]] | None = None,
        network_edits: list[dict[str, Any]] | None = None,
        routes: list[dict[str, Any]] | None = None,
    ) -> None:
        # The console: the routes of successive requests; when they run out (or none was
        # given) the sentence is classified by ``scripted_intent``.
        self._routes = list(routes or [])
        self.route_calls: list[dict[str, Any]] = []
        # C4, one network: the proposals of successive calls; the last one repeats.
        self._network_edits = list(network_edits or [])
        self.network_calls: list[dict[str, Any]] = []
        # C4: the edit proposals of successive calls; the last one repeats.
        self._edits = list(edits if edits is not None else [edit_fixture("cambiar_preajuste")])
        self.edit_calls: list[dict[str, Any]] = []
        self._interpretations = list(interpretations or [{"io_request": REQUEST, "missing": []}])
        self._fixes = list(fixes or [])
        self._blocks = list(blocks if blocks is not None else [block_fixture("temporizador")])
        self.interpret_calls: list[tuple[str, dict[str, Any] | None]] = []
        # The console asks for the interpretation with its detail (signals, blocks, confirm).
        self.detailed_calls: list[tuple[str, dict[str, Any] | None]] = []
        self.fix_calls: list[list[dict[str, Any]]] = []
        self.block_calls: list[dict[str, Any]] = []

    def route(self, request: dict[str, Any]) -> dict[str, Any]:
        self.route_calls.append(copy.deepcopy(request))
        if self._routes:
            return copy.deepcopy(self._routes.pop(0))
        return {"intent": scripted_intent(request["message"]), "answer": ""}

    def generate_block(self, request: dict[str, Any]) -> dict[str, Any]:
        self.block_calls.append(copy.deepcopy(request))
        block = self._blocks.pop(0) if len(self._blocks) > 1 else self._blocks[0]
        return {"block": copy.deepcopy(block), "explanation": "Propuesta del modelo."}

    def edit_block(self, request: dict[str, Any]) -> dict[str, Any]:
        self.edit_calls.append(copy.deepcopy(request))
        return copy.deepcopy(self._edits.pop(0) if len(self._edits) > 1 else self._edits[0])

    def edit_network(self, request: dict[str, Any]) -> dict[str, Any]:
        self.network_calls.append(copy.deepcopy(request))
        edits = self._network_edits
        return copy.deepcopy(edits.pop(0) if len(edits) > 1 else edits[0])

    def interpret(self, text: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        self.interpret_calls.append((text, previous))
        answer = (
            self._interpretations.pop(0)
            if len(self._interpretations) > 1
            else self._interpretations[0]
        )
        return copy.deepcopy(answer)

    def interpret_detailed(
        self, text: str, previous: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.detailed_calls.append((text, copy.deepcopy(previous)))
        return self.interpret(text, previous)

    def propose_fix(
        self,
        io_request: dict[str, Any],
        project_model: dict[str, Any],
        errors: list[dict[str, Any]],
    ) -> dict[str, Any]:
        self.fix_calls.append(errors)
        if self._fixes:
            return copy.deepcopy(self._fixes.pop(0) if len(self._fixes) > 1 else self._fixes[0])
        # Default: ask for one more digital input, a valid change that keeps the loop going.
        changed = copy.deepcopy(io_request)
        changed["signals"]["DI"] += 1
        return {
            "action": "change_request",
            "explanation": "Una entrada más.",
            "io_request": changed,
        }


class FakeTools:
    """mcp-dominio for real; mcp-tia and mcp-logix scripted.

    ``compile_results`` is the list of error lists successive compilations return; the last one
    repeats. An empty list means the project compiled.
    """

    def __init__(
        self,
        compile_results: list[list[dict[str, Any]]] | None = None,
        not_created: list[dict[str, Any]] | None = None,
        create_errors: list[dict[str, Any]] | None = None,
        import_results: list[list[dict[str, Any]]] | None = None,
        call_errors: list[dict[str, Any]] | None = None,
        existing_blocks: list[str] | None = None,
        open_errors: list[dict[str, Any]] | None = None,
        read_result: dict[str, Any] | None = None,
        export_results: dict[str, dict[str, Any]] | None = None,
        project_blocks: list[dict[str, Any]] | None = None,
        read_back: dict[str, Any] | None = None,
        replace_results: list[list[dict[str, Any]]] | None = None,
        close_results: list[dict[str, Any]] | None = None,
        write_files: bool = True,
        tag_errors: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        # A project that is created or copied leaves its file, as the real servers do; without
        # it the folder of the project does not exist (a folder that cannot be written).
        self._write_files = write_files
        # update_tags: the error of a tag by its name; any other tag is updated as the real
        # servers do (Studio 5000 writes the description and leaves the name to the engineer).
        self._tag_errors = tag_errors or {}
        # close_project: what successive calls return (the last one repeats). By default the
        # project the server touched last is closed.
        self._close_results = list(close_results or [])
        self._open: dict[str, str] = {}
        # C4, one network: error lists of successive replace_network calls (the last repeats).
        self._replace_results = list(replace_results or [[]])
        # C4: the ladder blocks the project holds. export_block returns them, import_block
        # replaces them. ``read_back`` is what export_block returns after an import instead of
        # the imported block (a platform that did not keep what was imported).
        self.store: dict[str, dict[str, Any]] = {
            block["name"]: copy.deepcopy(block) for block in project_blocks or []
        }
        self._read_back = read_back
        self._compile_results = list(compile_results or [[]])
        self._not_created = not_created or []
        self._create_errors = create_errors or []
        # C5: error lists of successive import_block calls (the last one repeats), the errors
        # of add_block_call, and the blocks the project already has.
        self._import_results = list(import_results or [[]])
        self._call_errors = call_errors or []
        self.blocks = list(existing_blocks or [])
        self._open_errors = open_errors or []
        # C2: what read_project returns (by default the fixture of the platform) and what
        # export_block returns for each block name.
        self._read_result = read_result
        self._export_results = export_results or {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def exported(self, block: str) -> dict[str, Any]:
        """The scripted export of a block; replace_network changes it in place."""
        return self._export_results[block]

    def names(self, server: str | None = None) -> list[str]:
        return [tool for called, tool, _ in self.calls if server is None or called == server]

    @property
    def platform_calls(self) -> list[tuple[str, str, dict[str, Any]]]:
        return [call for call in self.calls if call[0] != "dominio"]

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((server, tool, copy.deepcopy(arguments)))
        if server == "dominio":
            return self._domain(tool, arguments)
        if tool == "close_project":
            if self._close_results:
                results = self._close_results
                return copy.deepcopy(results.pop(0) if len(results) > 1 else results[0])
            path = self._open.pop(server, None)
            return {"closed": path is not None, "project_path": path, "errors": []}
        result = await self._platform(server, tool, arguments)
        path = arguments.get("project_path") or result.get("project_path")
        if path:
            self._open[server] = path
        return result

    def flow_names(self, server: str | None = None) -> list[str]:
        """The tools the flows called: every call but the release at the end of a request."""
        return [tool for tool in self.names(server) if tool != "close_project"]

    async def _platform(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool == "create_project":
            if self._create_errors:
                return {
                    "project_path": None,
                    "created": [],
                    "not_created": [],
                    "errors": self._create_errors,
                }
            name = arguments["project_model"]["project_name"]
            extension = ".ACD" if server == "logix" else ".ap20"
            self._leave(Path(arguments["work_dir"]) / (name + extension))
            return {
                "project_path": str(Path(arguments["work_dir"]) / (name + extension)),
                "created": ["project:" + name],
                "not_created": self._not_created,
                "errors": [],
            }
        if tool == "compile_project":
            errors = (
                self._compile_results.pop(0)
                if len(self._compile_results) > 1
                else self._compile_results[0]
            )
            return {"success": not errors, "errors": errors, "warnings": [], "elapsed_s": 0.5}
        if tool == "open_project_copy":
            if self._open_errors:
                return {
                    "opened": False,
                    "project_path": None,
                    "controller": "",
                    "blocks": [],
                    "errors": self._open_errors,
                }
            # The real servers run on Windows: the source is read as a Windows path on any OS.
            source = PureWindowsPath(arguments["source_path"])
            copied = Path(arguments["work_dir"]) / f"{source.stem}-copia{source.suffix}"
            self._leave(copied)
            return {
                "opened": True,
                "project_path": str(copied),
                "controller": "1756-L85E" if server == "logix" else "6ES7 511-1AK02-0AB0",
                "blocks": [
                    {"name": name, "kind": "function_block", "language": "LAD"}
                    for name in self.blocks
                ],
                "errors": [],
            }
        if tool == "read_project":
            return copy.deepcopy(self._read_result or _contract_fixture("read_project", server))
        if tool == "export_block" and arguments["block_name"] in self.store:
            return exported_block(server, self.store[arguments["block_name"]])
        if tool == "export_block":
            scripted = self._export_results.get(arguments["block_name"])
            return copy.deepcopy(scripted or _contract_fixture("export_block", "tia_convertido"))
        if tool == "list_blocks":
            kind = "function_block" if server == "tia" else "aoi"
            names = list(self.blocks) + [name for name in self.store if name not in self.blocks]
            listed = [{"name": name, "kind": kind, "language": "LAD"} for name in names]
            for name in self._export_results:
                if name not in names:
                    listed.append({"name": name, "kind": "program", "language": "LAD"})
            return {"blocks": listed, "errors": []}
        if tool == "replace_network":
            errors = (
                self._replace_results.pop(0)
                if len(self._replace_results) > 1
                else self._replace_results[0]
            )
            if not errors:
                networks = self._export_results[arguments["block_name"]]["networks"]
                position = next(
                    place
                    for place, network in enumerate(networks)
                    if network["index"] == arguments["index"]
                )
                networks[position] = {
                    "index": arguments["index"],
                    "status": "converted",
                    "network": copy.deepcopy(arguments["network"]),
                }
            return {"replaced": not errors, "index": arguments["index"], "errors": errors}
        if tool == "import_block":
            errors = (
                self._import_results.pop(0)
                if len(self._import_results) > 1
                else self._import_results[0]
            )
            name = arguments["block"]["name"]
            if not errors:
                kept = self._read_back if self._read_back is not None else arguments["block"]
                self.store[name] = copy.deepcopy(kept)
                if name not in self.blocks:
                    self.blocks.append(name)
            return {
                "imported": not errors,
                "block_name": name,
                "created": [] if errors else ["block:" + name],
                "errors": errors,
            }
        if tool == "add_block_call":
            if self._call_errors:
                return {"added": False, "created": [], "errors": self._call_errors}
            return {
                "added": True,
                "network": 2,
                "created": ["instance:" + arguments["instance_name"]],
                "errors": [],
            }
        if tool == "update_tags":
            result: dict[str, Any] = {"updated": [], "not_updated": [], "errors": []}
            for tag in arguments["tags"]:
                name, new_name = tag["name"], tag.get("new_name")
                if name in self._tag_errors:
                    result["errors"].append(copy.deepcopy(self._tag_errors[name]))
                    continue
                renamed = bool(new_name) and server == "tia"
                if new_name and server == "logix":
                    instruction = (
                        "Studio 5000 no permite renombrar un tag por su SDK. En Controller Tags "
                        f"cambie el nombre de {name} a {new_name}."
                    )
                    result["not_updated"].append({"name": name, "manual_instruction": instruction})
                if renamed or "comment" in tag:
                    result["updated"].append(
                        {
                            "name": name,
                            "new_name": new_name if renamed else name,
                            "renamed": renamed,
                            "commented": "comment" in tag,
                        }
                    )
            return result
        raise AssertionError(f"unexpected tool {server}.{tool}")

    def _leave(self, path: Path) -> None:
        if self._write_files:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    @staticmethod
    def _domain(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool == "diff_ladder_blocks":
            return ladder_diff.diff_ladder_blocks(arguments["before"], arguments["after"])
        if tool == "verify_ladder_block":
            return ladder_verifier.verify_ladder_block(arguments["platform"], arguments["block"])
        if tool == "simulate_ladder_block":
            return ladder_simulator.simulate_ladder_block(arguments["block"], arguments["test"])
        if tool == "recommend_hardware":
            return hardware.recommend_hardware(arguments["io_request"])
        if tool == "build_project_model":
            return model.build_project_model(arguments["io_request"])
        if tool == "verify_project_model":
            issues = verifier.verify_project_model(arguments["project_model"])
            return {"valid": not issues, "issues": issues}
        raise AssertionError(f"unexpected domain tool {tool}")


class FakeUi:
    """The engineer: answers confirmations and questions from scripts; keeps what was said."""

    def __init__(
        self, confirms: list[bool] | None = None, answers: list[str] | None = None
    ) -> None:
        self._confirms = list(confirms if confirms is not None else [True, True])
        self._answers = list(answers or [])
        self.said: list[str] = []
        self.questions: list[str] = []
        # The structured views the flow showed (TESIS-TASK-CONSOLA-INTERACTIVA).
        self.views: list[Any] = []

    @property
    def text(self) -> str:
        return "\n".join(self.said)

    def say(self, text: str) -> None:
        self.said.append(text)

    def confirm(self, question: str) -> bool:
        self.questions.append(question)
        return self._confirms.pop(0) if self._confirms else True

    def ask(self, prompt: str) -> str:
        self.questions.append(prompt)
        return self._answers.pop(0) if self._answers else ""

    def show(self, view: Any) -> None:
        """A structured view: kept as it is and as its plain text."""
        self.views.append(view)
        self.said.extend(view.as_lines())

    def choose(self, choice: Any) -> int | str | None:
        """A numbered choice: its lines are said and the next scripted answer is parsed."""
        self.views.append(choice)
        self.said.extend(choice.as_lines())
        self.questions.append(choice.question)
        return choice.parse(self._answers.pop(0) if self._answers else "")
