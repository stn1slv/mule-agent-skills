"""SessionStart hook: in a Mule 4 project, remind the agent to load the plugin's skills for changes.

Claude Code and GitHub Copilot CLI both run this hook from the plugin. It reads the session's folder from the JSON on
stdin and prints nothing outside a Mule project. For an application in that folder it also starts mule_schema.py in the
background, so that the schemas are there before the first edit. Copilot takes the text from the top-level
additionalContext, Claude Code from hookSpecificOutput, so the output carries both.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path

NOTE = (
    "This folder holds a Mule 4 project. When you write, change or fix its flows, DataWeave, MUnit tests or pom.xml, "
    "or build an interface from a spec, first load the matching mule-agent-skills skill (mule-interface for a whole "
    "interface; mule-flows, mule-dataweave, mule-munit or mule-project for one part) and follow it, including its "
    "checks."
)
SKIPPED = {"target", "node_modules", "build", "dist"}
MAX_SUBFOLDERS = 20  # a folder with more, such as a home or a source root, is not one workspace


def _is_app(folder: Path) -> bool:
    try:
        if (folder / "src" / "main" / "mule").is_dir():
            return True
        pom = (folder / "pom.xml").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return "<packaging>mule-application</packaging>" in "".join(pom.split())


def is_mule_project(folder: Path) -> bool:
    """A Mule application in the folder, or in a direct subfolder when the folder has a few of them."""
    if _is_app(folder):
        return True
    try:
        subfolders = [
            p
            for p in folder.iterdir()
            if not p.name.startswith(".") and p.name not in SKIPPED and not p.is_symlink() and p.is_dir()
        ]
    except OSError:
        return False
    return len(subfolders) <= MAX_SUBFOLDERS and any(_is_app(p) for p in subfolders)


def _prepare_schemas(folder: Path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import mule_edit_check

    off = os.environ.get(mule_edit_check.SWITCH, "").strip().lower() == "off"
    if not off and _is_app(folder) and (folder / "pom.xml").is_file():
        mule_edit_check.prepare_schemas(folder.resolve())


def main() -> int:
    raw = sys.stdin.buffer.read()  # UTF-8, whatever the code page of Windows is
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {}
    folder = Path(str(data.get("cwd") or os.getcwd())) if isinstance(data, dict) else Path.cwd()
    if is_mule_project(folder):
        output = {
            "additionalContext": NOTE,  # Copilot CLI
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": NOTE},  # Claude Code
        }
        sys.stdout.write(json.dumps(output) + "\n")
        with contextlib.suppress(Exception):  # the note is what counts
            _prepare_schemas(folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
