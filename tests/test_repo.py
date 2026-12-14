"""TESIS-BUILD-BASE: repository-level checks (versions, key scan, markers)."""

import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYPROJECTS = sorted(
    str(path.relative_to(ROOT))
    for path in ROOT.rglob("pyproject.toml")
    if ".venv" not in path.parts
)


def _python_version(relative: str) -> str:
    with (ROOT / relative).open("rb") as handle:
        return tomllib.load(handle)["project"]["version"]


def test_scenario3_python_and_dotnet_versions_are_identical() -> None:
    props = (ROOT / "Directory.Build.props").read_text(encoding="utf-8")
    match = re.search(r"<Version>([^<]+)</Version>", props)
    assert match, "Directory.Build.props must declare <Version>"
    versions = {relative: _python_version(relative) for relative in PYPROJECTS}
    assert set(versions.values()) == {match.group(1)}, versions


def _scan(folder: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "scan_keys.py")],
        cwd=folder,
        capture_output=True,
        text=True,
        check=False,
    )


def _git(folder: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)


def test_scenario2_a_key_in_a_tracked_file_fails_the_scan_without_printing_it(
    tmp_path: Path,
) -> None:
    # Built at run time so this test file never holds the pattern itself.
    fake_key = "sk-" + "ant-" + "A1b2C3d4E5f6G7h8"
    _git(tmp_path, "init", "-q")
    (tmp_path / "leak.py").write_text(f'KEY = "{fake_key}"\n', encoding="utf-8")
    _git(tmp_path, "add", "leak.py")
    result = _scan(tmp_path)
    assert result.returncode != 0
    assert "leak.py" in result.stdout
    assert fake_key not in result.stdout + result.stderr


def test_scenario2_a_clean_repository_passes_the_scan(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    (tmp_path / "ok.py").write_text("X = 1\n", encoding="utf-8")
    _git(tmp_path, "add", "ok.py")
    assert _scan(tmp_path).returncode == 0


def test_platform_and_e2e_markers_are_excluded_by_default() -> None:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        options = tomllib.load(handle)["tool"]["pytest"]["ini_options"]
    assert "not platform and not e2e" in options["addopts"]
    assert any(marker.startswith("platform:") for marker in options["markers"])
    assert any(marker.startswith("e2e:") for marker in options["markers"])
