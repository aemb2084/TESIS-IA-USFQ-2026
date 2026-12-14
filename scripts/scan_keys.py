"""Fail when a file tracked or staged in git holds an Anthropic key pattern.

It reads the git index of the current folder, so it sees tracked files and staged changes alike.
Only the file and the line number are printed, never the key.
"""

from __future__ import annotations

import subprocess
import sys

# Split so that this file never matches its own pattern.
PATTERN = "sk-" + "ant-" + "[A-Za-z0-9_-]{8,}"


def main() -> int:
    result = subprocess.run(
        ["git", "grep", "--cached", "-n", "-I", "-E", "-o", PATTERN, "--", "."],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode not in (0, 1):
        print(f"key scan: git grep failed with code {result.returncode}")
        return 2
    places = sorted({":".join(line.split(":", 2)[:2]) for line in result.stdout.splitlines()})
    if places:
        print("key scan: Anthropic key pattern found in files tracked or staged for commit:")
        for place in places:
            print(f"  {place}")
        return 1
    print("key scan: no key pattern found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
