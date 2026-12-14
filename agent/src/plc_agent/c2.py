"""C2: read the structure and the logic of a project and show them in the console.

The flow is code only. What the engineer reads comes straight from ``read_project`` and
``export_block``: the language model is never asked, so it cannot invent a tag or a network.
(In the console the model only says that the request is a read: ``plc_agent.router``.)
The request is matched against the blocks the project really has; a name that is not one of
them is answered with the list, never with a guess.

A network outside the neutral Ladder is not hidden: it is counted, its reason is given and the
manufacturer's text is printed.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from plc_agent import messages
from plc_agent.c5 import (
    MAIN_TARGET,
    BlockTarget,
    _output_text,
    _series_text,
    interface_lines,
    interface_rows,
    outputs_cell,
)
from plc_agent.console import tables, theme
from plc_agent.console.views import Panel, Table, View
from plc_agent.core import Settings, Tools, Ui, show_all

# Words that ask for the logic of a block and not for the structure of the project.
_LOGIC_REQUEST = re.compile(
    r"\b(l[oó]gica|bloque|rutina|aoi|fb|fc|ob|red|redes|escal[oó]n|escalones)\b", re.IGNORECASE
)
# The path of a project in the request: with a drive, or absolute on POSIX (as in console.app).
_PROJECT_PATH = re.compile(
    r'(?:[A-Za-z]:[\\/]|(?<![^\s"\'(])/)[^"<>|?*\r\n]*?\.(?:ap\d{2}|acd)', re.IGNORECASE
)


def named_block(text: str, blocks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The block of the project the request names, as a whole word; the longest name wins."""
    # A folder of the path could have the name of a block.
    text = _PROJECT_PATH.sub(" ", text)
    found = [
        block
        for block in blocks
        if re.search(
            rf"(?<![A-Za-z0-9_]){re.escape(block['name'])}(?![A-Za-z0-9_])", text, re.IGNORECASE
        )
    ]
    return max(found, key=lambda block: len(block["name"]), default=None)


def unaccented(text: str) -> str:
    """The text in lower case and without accents, to look for words of a closed list."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(letter for letter in decomposed if not unicodedata.combining(letter))


# How the engineer names the main block without its name. A closed list: code, not the model.
_MAIN_ALIASES = {
    "tia": re.compile(r"(?<![a-z0-9_])((bloque|programa|rutina) principal|ob ?1)(?![a-z0-9_])"),
    "logix": re.compile(r"(?<![a-z0-9_])(bloque|programa|rutina) principal(?![a-z0-9_])"),
}


def mentions_main(text: str, platform: str) -> bool:
    """Whether the request names the main block of the platform, by its name or by an alias."""
    plain = unaccented(_PROJECT_PATH.sub(" ", text))
    name = re.escape(MAIN_TARGET[platform].lower())
    return bool(
        _MAIN_ALIASES[platform].search(plain)
        or re.search(rf"(?<![a-z0-9_]){name}(?![a-z0-9_])", plain)
    )


def main_block(text: str, blocks: list[dict[str, Any]], platform: str) -> dict[str, Any] | None:
    """The main block of the project, when the request names it by one of its aliases."""
    if not _MAIN_ALIASES[platform].search(unaccented(_PROJECT_PATH.sub(" ", text))):
        return None
    name = MAIN_TARGET[platform].lower()
    return next((block for block in blocks if block["name"].lower() == name), None)


def _plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


def _block_title(platform: str, block: dict[str, Any]) -> str:
    title = f"{messages.READ_KIND_TERMS[platform].get(block['kind'], '')} {block['name']}".strip()
    if block.get("language"):
        title += f" [{block['language']}]"
    return title


def structure_views(platform: str, structure: dict[str, Any]) -> list[View]:
    """The structure of a project: a panel for the controller and tables for the rest.

    The plain text of each view is the line or lines of 0.29.0.
    """
    controller = structure["controller"]
    ip = controller.get("ip")
    firmware = controller["firmware"] or messages.READ_UNKNOWN
    shown: list[View] = [
        Panel(
            title=messages.READ_CONTROLLER_TITLE,
            fields=(
                (messages.READ_FIELD_NAME, controller["name"]),
                (messages.READ_FIELD_CATALOG, controller["catalog_ref"]),
                (messages.READ_FIELD_FIRMWARE, firmware),
                (messages.READ_FIELD_IP, ip or messages.READ_NO_IP),
            ),
            plain=(
                messages.READ_CONTROLLER.format(
                    name=controller["name"],
                    catalog=controller["catalog_ref"],
                    firmware=firmware,
                    ip=messages.READ_IP.format(ip=ip) if ip else messages.READ_NO_IP,
                ),
            ),
        )
    ]
    modules = structure["modules"]
    header = _header(messages.READ_MODULES, len(modules))
    shown.append(
        Table(
            title=header,
            columns=messages.READ_MODULE_COLUMNS,
            rows=tuple(
                (str(module["slot"]), module["catalog_ref"], module["name"]) for module in modules
            ),
            plain=(
                header,
                *(
                    messages.READ_MODULE.format(
                        slot=module["slot"], catalog=module["catalog_ref"], name=module["name"]
                    )
                    for module in modules
                ),
            ),
        )
    )
    tags = structure["tags"]
    header = _header(messages.READ_TAGS, len(tags))
    with_program = platform == "logix"
    columns = messages.READ_TAG_COLUMNS + ((messages.READ_PROGRAM_COLUMN,) if with_program else ())
    shown.append(
        Table(
            title=header,
            columns=columns,
            rows=tuple(_tag_row(tag, with_program) for tag in tags),
            plain=(header, *(_tag_line(tag) for tag in tags)),
        )
    )
    blocks = structure["blocks"]
    header = _header(messages.READ_BLOCKS, len(blocks))
    rows = []
    plain = [header]
    for block in blocks:
        line = "  " + _block_title(platform, block)
        detail = []
        if block.get("program"):
            line += messages.READ_OF_PROGRAM.format(program=block["program"])
            detail.append(messages.READ_OF_PROGRAM.format(program=block["program"]).strip())
        plain.append(line)
        if block.get("interface"):
            variables = interface_lines(block["interface"], "    ")
            plain += variables
            detail += [variable.strip() for variable in variables]
        if block.get("note"):
            plain.append("    " + block["note"])
            detail.append(block["note"])
        kind = messages.READ_KIND_TERMS[platform].get(block["kind"], "")
        rows.append((block["name"], kind, block.get("language", ""), "\n".join(detail)))
    shown.append(
        Table(
            title=header,
            columns=(theme.BLOCK_TERMS[platform], *messages.READ_BLOCK_COLUMNS),
            rows=tuple(rows),
            plain=tuple(plain),
        )
    )
    return shown


def render_structure(platform: str, structure: dict[str, Any]) -> list[str]:
    """The structure of a project as lines: controller, modules, tags and blocks."""
    return [line for view in structure_views(platform, structure) for line in view.as_lines()]


def _header(noun: str, count: int) -> str:
    text = messages.READ_SECTION if count else messages.READ_SECTION_EMPTY
    return text.format(noun=noun, count=count)


def _tag_detail(tag: dict[str, Any]) -> str:
    if not tag["address"]:
        return ""
    # A Logix alias has no type of its own: its address is what it points at.
    return tag["address"] if tag["type"] else messages.READ_ALIAS.format(target=tag["address"])


def _tag_row(tag: dict[str, Any], with_program: bool) -> tuple[str, ...]:
    row = (tag["name"], tag["type"] or "", _tag_detail(tag))
    if not with_program:
        return row
    return (*row, "" if tag["scope"] == "controller" else tag["scope"])


def _tag_line(tag: dict[str, Any]) -> str:
    parts = [part for part in (tag["type"], _tag_detail(tag)) if part]
    line = messages.READ_TAG.format(name=tag["name"], detail=", ".join(parts))
    if tag["scope"] != "controller":
        line += messages.READ_OF_PROGRAM.format(program=tag["scope"])
    return line


def logic_views(platform: str, block: dict[str, Any], exported: dict[str, Any]) -> list[View | str]:
    """The logic of a block: its interface and one row per network (red or escalón)."""
    title = _block_title(platform, {**block, "language": exported.get("language", "")})
    header = messages.READ_LOGIC_HEADER.format(block=title)
    interface = exported.get("interface") or {}
    shown: list[View | str] = [
        Table(
            title=header,
            columns=messages.INTERFACE_COLUMNS,
            rows=tuple(interface_rows(interface)),
            plain=(header, *interface_lines(interface, "  ")),
        )
    ]
    term = theme.NETWORK_TERMS[platform]
    networks = exported["networks"]
    with_logic = [network for network in networks if network["status"] != "empty"]
    unsupported = [network for network in networks if network["status"] == "unsupported"]
    if unsupported:
        one, many = messages.READ_NETWORK_NOUNS[platform]
        shown.append(
            messages.READ_NOT_CONVERTED.format(
                count=len(unsupported),
                total=len(with_logic),
                noun=_plural(len(with_logic), one, many),
                verb=_plural(len(unsupported), messages.READ_COULD_ONE, messages.READ_COULD_MANY),
            )
        )
    rows = []
    plain = []
    for network in networks:
        number = network["index"]
        if network["status"] == "empty":
            rows.append((str(number), "", messages.READ_EMPTY, ""))
            plain.append(messages.READ_NETWORK_EMPTY.format(term=term, number=number))
        elif network["status"] == "unsupported":
            source = [line.rstrip() for line in network["source"].splitlines()]
            reason = messages.READ_UNSUPPORTED_CELL.format(reason=network["reason"])
            rows.append((str(number), "", "\n".join([reason, *source]), ""))
            plain.append(
                messages.READ_NETWORK_UNSUPPORTED.format(
                    term=term, number=number, reason=network["reason"]
                )
            )
            plain += [messages.READ_SOURCE_LINE.format(line=line) for line in source]
        else:
            logic = network["network"]
            conditions = _series_text(logic["conditions"]) or messages.LADDER_ALWAYS
            rows.append((str(number), logic["title"], conditions, outputs_cell(logic["outputs"])))
            title_part = (
                messages.READ_NETWORK_TITLE.format(title=logic["title"]) if logic["title"] else ""
            )
            plain.append(
                messages.READ_NETWORK.format(
                    term=term,
                    number=number,
                    title=title_part,
                    conditions=conditions,
                    outputs="; ".join(_output_text(output) for output in logic["outputs"]),
                )
            )
    shown.append(
        Table(
            title="",
            columns=(term, *messages.NETWORK_COLUMNS),
            rows=tuple(rows),
            plain=tuple(plain),
        )
    )
    return shown


def render_logic(platform: str, block: dict[str, Any], exported: dict[str, Any]) -> list[str]:
    """The logic of a block as lines, with «red» (TIA) or «escalón» (Logix) for each network."""
    lines: list[str] = []
    for item in logic_views(platform, block, exported):
        lines += [item] if isinstance(item, str) else item.as_lines()
    return lines


class ReadFlow:
    """One request to look at a project: its structure, or the logic of one of its blocks."""

    def __init__(
        self, tools: Tools, ui: Ui, settings: Settings, compiled: set[str] | None = None
    ) -> None:
        self._tools = tools
        self._ui = ui
        self._settings = settings
        # Copies already compiled in this session: a second request does not compile again.
        self._compiled = compiled if compiled is not None else set()
        # What ``read_project`` returned, when it came whole; the console compares the memory
        # of the project with it.
        self.structure: dict[str, Any] | None = None

    async def run(self, text: str, target: BlockTarget) -> bool:
        """Show what the request asks for; False when the project or the block was not read."""
        platform = target.platform
        arguments = {"platform": platform, "project_path": target.project_path}
        if platform == "tia" and target.existing and target.project_path not in self._compiled:
            await self._compile_copy(target)
        self._say_state(
            "connecting", messages.READ_READING.format(platform=theme.PLATFORM_NAMES[platform])
        )
        structure = await self._tools.call(platform, "read_project", arguments)
        # A structure that came with errors is not shown as if it were complete.
        if structure.get("errors") or structure.get("controller") is None:
            self._say_errors(structure.get("errors", []))
            return False
        self.structure = structure
        block = named_block(text, structure["blocks"])
        if block is None:
            show_all(self._ui, list(structure_views(platform, structure)))
            if _LOGIC_REQUEST.search(_PROJECT_PATH.sub(" ", text)):
                # A word like «lógica» is not a block: the structure is shown, and the blocks
                # the engineer can name close the reading.
                names = ", ".join(entry["name"] for entry in structure["blocks"])
                self._ui.say(messages.READ_BLOCKS_AVAILABLE.format(names=names or messages.NOTHING))
            return True
        if block.get("program"):
            arguments = {**arguments, "program": block["program"]}
        exported = await self._tools.call(
            platform, "export_block", {**arguments, "block_name": block["name"]}
        )
        if exported.get("errors"):
            self._say_errors(exported["errors"])
            return False
        show_all(self._ui, logic_views(platform, block, exported))
        return True

    async def _compile_copy(self, target: BlockTarget) -> None:
        """TIA Portal only exports blocks that compile: a copy is compiled before it is read."""
        self._say_state("compiling", messages.READ_COMPILING_COPY)
        compiled = await self._tools.call(
            target.platform, "compile_project", {"project_path": target.project_path}
        )
        self._compiled.add(target.project_path)
        errors = compiled.get("errors", [])
        if errors:
            noun = _plural(len(errors), messages.ERROR_NOUN_ONE, messages.ERROR_NOUN_MANY)
            self._ui.say(messages.READ_COPY_NOT_COMPILED.format(count=len(errors), noun=noun))

    def _say_state(self, state: str, text: str) -> None:
        self._ui.say(theme.status_line(state, text, color=self._settings.color))

    def _say_errors(self, errors: list[dict[str, Any]]) -> None:
        if errors:
            self._ui.show(tables.error_table(errors, self._settings.color))
