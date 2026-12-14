"""TESIS-TASK-MEMORIA-PROYECTO, story 1: the memory of a project, a JSON file next to it.

Scenarios:

1. Given a project that was created, then ``<project>.plc-agent.json`` is next to it with the
   original description, the agreed ``io_request`` and the platform.
2. Given a memory, when a request is attended, then it keeps the text of the engineer, the intent
   and the real result, and an imported block is in the list of blocks.
3. Given a file that is not valid JSON or has an unknown format version, when it is loaded, then
   it is kept under another name and there is no memory to use.
4. Given configured secrets, when the memory is saved, then the file has none of them.
5. Given a folder that cannot be written, when the memory is saved, then it is an ``OSError``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fakes import REQUEST
from plc_agent import __version__, memory


def project(tmp_path: Path, name: str = "Mezcladora_01.ACD") -> Path:
    path = tmp_path / "iter-1" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def bound(tmp_path: Path, **options: int) -> memory.ProjectMemory:
    kept = memory.ProjectMemory(**options)
    kept.bind("logix", str(project(tmp_path)))
    return kept


# ---------------------------------------------------------------- scenario 1


def test_scenario1_the_file_is_next_to_the_project_and_is_named_after_it(tmp_path: Path) -> None:
    path = project(tmp_path)

    assert memory.memory_file(path) == path.with_name("Mezcladora_01.plc-agent.json")
    assert memory.memory_file(str(path).replace(".ACD", ".ap20")).name == (
        "Mezcladora_01.plc-agent.json"
    )


def test_scenario1_a_saved_memory_holds_the_description_the_request_and_the_platform(
    tmp_path: Path,
) -> None:
    kept = memory.ProjectMemory()
    kept.description = "Rockwell, 24 DI y un arranque estrella-triángulo"
    kept.io_request = REQUEST
    kept.pending = ["Arranque estrella-triángulo"]
    path = project(tmp_path)
    kept.bind("logix", str(path), origin_path=r"D:\Planta\Mezcladora_01.ACD")

    kept.save()

    saved = json.loads(memory.memory_file(path).read_text(encoding="utf-8"))
    assert saved["format_version"] == memory.FORMAT_VERSION == 1
    assert saved["agent_version"] == __version__
    assert saved["project"] == {
        "platform": "logix",
        "name": "Mezcladora_01",
        "path": str(path),
        "origin_path": r"D:\Planta\Mezcladora_01.ACD",
    }
    assert saved["description"] == "Rockwell, 24 DI y un arranque estrella-triángulo"
    assert saved["io_request"] == REQUEST
    assert saved["pending"] == ["Arranque estrella-triángulo"]
    assert saved["created_at"] and saved["updated_at"]


def test_scenario1_before_there_is_a_project_the_memory_stays_in_ram(tmp_path: Path) -> None:
    kept = memory.ProjectMemory()
    kept.description = "Siemens, 8 DI"

    kept.save()  # nothing to write to yet

    assert kept.path is None
    assert list(tmp_path.iterdir()) == []


def test_scenario1_the_write_is_atomic_and_leaves_no_temporary_file(tmp_path: Path) -> None:
    kept = bound(tmp_path)

    kept.save()
    kept.record_exchange("lee el proyecto", "read", "shown")
    kept.save()

    folder = kept.path.parent
    assert sorted(item.name for item in folder.iterdir()) == [
        "Mezcladora_01.ACD",
        "Mezcladora_01.plc-agent.json",
    ]


def test_scenario1_a_saved_memory_is_loaded_as_it_was(tmp_path: Path) -> None:
    kept = bound(tmp_path)
    kept.description = "Rockwell, 24 DI"
    kept.tags = {"inputs": ["DI_000"], "outputs": ["DO_000"]}
    kept.record_block("Motor_Retardo", "Arranque con retardo", "created")
    kept.save()

    loaded, damaged = memory.load(kept.project_path)

    assert damaged is None
    assert loaded is not None
    assert loaded.description == "Rockwell, 24 DI"
    assert loaded.tags == {"inputs": ["DI_000"], "outputs": ["DO_000"]}
    assert [block["name"] for block in loaded.blocks] == ["Motor_Retardo"]
    assert loaded.path == kept.path


def test_scenario1_a_project_without_a_file_has_no_memory(tmp_path: Path) -> None:
    assert memory.load(str(project(tmp_path))) == (None, None)


# ---------------------------------------------------------------- scenario 2


def test_scenario2_an_exchange_keeps_the_text_the_intent_and_the_result(tmp_path: Path) -> None:
    kept = bound(tmp_path)

    kept.record_exchange("crea el bloque del arranque", "create_block", "compiled")

    (exchange,) = kept.exchanges
    assert exchange["engineer"] == "crea el bloque del arranque"
    assert exchange["intent"] == "create_block"
    assert exchange["result"] == "compiled"
    assert exchange["at"]


def test_scenario2_only_the_last_exchanges_are_kept(tmp_path: Path) -> None:
    kept = bound(tmp_path, exchange_limit=3)

    for number in range(5):
        kept.record_exchange(f"solicitud {number}", "read", "shown")

    assert [item["engineer"] for item in kept.exchanges] == [
        "solicitud 2",
        "solicitud 3",
        "solicitud 4",
    ]


def test_scenario2_a_block_is_listed_once_with_its_last_action(tmp_path: Path) -> None:
    kept = bound(tmp_path)

    kept.record_block("Motor_Retardo", "Arranque con retardo", "created")
    kept.record_block("Motor_Retardo", "Arranque con retardo de 8 s", "edited")

    (block,) = kept.blocks
    assert block["name"] == "Motor_Retardo"
    assert block["description"] == "Arranque con retardo de 8 s"
    assert block["action"] == "edited"


def test_scenario2_the_summary_for_the_model_has_the_description_blocks_and_pending(
    tmp_path: Path,
) -> None:
    kept = memory.ProjectMemory()
    assert kept.summary() is None  # nothing known: the model is told nothing

    kept.description = "Siemens, 8 DI y un arranque"
    kept.pending = ["Arranque"]
    kept.record_block("Escalado", "Escala el nivel", "created")

    assert kept.summary() == {
        "description": "Siemens, 8 DI y un arranque",
        "blocks": [{"name": "Escalado", "description": "Escala el nivel"}],
        "pending": ["Arranque"],
    }


# ---------------------------------------------------------------- scenario 3


@pytest.mark.parametrize(
    "content",
    [
        "{ this is not json",
        json.dumps({"format_version": 99, "description": "de otra versión"}),
        json.dumps(["a list, not a memory"]),
    ],
)
def test_scenario3_a_damaged_file_is_kept_under_another_name(tmp_path: Path, content: str) -> None:
    path = project(tmp_path)
    file = memory.memory_file(path)
    file.write_text(content, encoding="utf-8")

    loaded, damaged = memory.load(str(path))

    assert loaded is None
    assert damaged is not None and damaged != file
    assert damaged.read_text(encoding="utf-8") == content
    assert not file.exists()


# ---------------------------------------------------------------- scenario 4


def test_scenario4_a_secret_never_reaches_the_file(tmp_path: Path) -> None:
    kept = bound(tmp_path)
    kept.description = "La contraseña de la CPU es Planta#2026 y la clave sk-ant-abc123"
    kept.record_exchange("usa Planta#2026 para la CPU", "create_project", "compiled")

    kept.save(secrets=["Planta#2026", "sk-ant-abc123", ""])

    text = kept.path.read_text(encoding="utf-8")
    assert "Planta#2026" not in text
    assert "sk-ant-abc123" not in text
    assert json.loads(text)["description"].startswith("La contraseña de la CPU es ")


# ---------------------------------------------------------------- scenario 5


def test_scenario5_a_folder_that_cannot_be_written_is_an_os_error(tmp_path: Path) -> None:
    kept = memory.ProjectMemory()
    kept.bind("tia", str(tmp_path / "no-existe" / "Proyecto_PLC.ap20"))

    with pytest.raises(OSError):
        kept.save()


# ---------------------------------------------------------------- the memory of the origin


def test_the_memory_of_the_origin_goes_next_to_the_copy(tmp_path: Path) -> None:
    origin = project(tmp_path / "planta", "Linea_3.ACD")
    memory.memory_file(origin).write_text('{"format_version": 1}', encoding="utf-8")
    copy = project(tmp_path / "work", "Linea_3-copia.ACD")

    memory.carry(str(origin), str(copy))

    assert memory.memory_file(copy).read_text(encoding="utf-8") == '{"format_version": 1}'


def test_a_copy_that_already_has_its_memory_keeps_it(tmp_path: Path) -> None:
    origin = project(tmp_path / "planta", "Linea_3.ACD")
    memory.memory_file(origin).write_text('{"format_version": 1}', encoding="utf-8")
    copy = project(tmp_path / "work", "Linea_3.ACD")
    memory.memory_file(copy).write_text('{"format_version": 1, "description": "x"}', "utf-8")

    memory.carry(str(origin), str(copy))

    assert "description" in memory.memory_file(copy).read_text(encoding="utf-8")
