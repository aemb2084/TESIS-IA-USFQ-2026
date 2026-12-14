"""The projects of a folder: what the engineer means when a folder is named instead of a file.

Pure code over the file names of one folder; it never opens a project nor asks a platform.
"""

from __future__ import annotations

import re
from pathlib import Path

# The file of a project of each platform, by its extension: TIA Portal V20 and Studio 5000.
_PLATFORM_BY_SUFFIX = {".ap20": "tia", ".acd": "logix"}
# A backup Logix Designer leaves next to the project: <project>.BAK<digits>.ACD.
_LOGIX_BACKUP = re.compile(r"\.BAK\d+\.ACD$", re.IGNORECASE)


def find_projects(folder: Path) -> list[tuple[str, str]]:
    """Platform ("tia" | "logix") and path of each project directly inside ``folder``,
    sorted by file name; Studio 5000 backups (*.BAK###.ACD) are left out."""
    try:
        entries = sorted(folder.iterdir(), key=lambda entry: entry.name.lower())
    except OSError:
        return []
    found: list[tuple[str, str]] = []
    for entry in entries:
        platform = _PLATFORM_BY_SUFFIX.get(entry.suffix.lower())
        if platform is None or _LOGIX_BACKUP.search(entry.name) or not entry.is_file():
            continue
        found.append((platform, str(entry)))
    return found
