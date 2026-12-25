"""SessionStart hook: in a Mule 4 project, remind the agent to load the plugin's skills for changes.

Claude Code and GitHub Copilot CLI both run this hook from the plugin. It reads the session's folder from the JSON on
stdin and prints nothing outside a Mule project. Copilot takes the text from the top-level additionalContext, Claude
Code from hookSpecificOutput, so the output carries both. Claude Code runs it again after it compacts the
conversation (source "compact"): the loaded skills stay in the context then, the references that were read do not.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

NOTE = (
    "This folder holds a Mule 4 project. When you write, change or fix its flows, DataWeave, MUnit tests or pom.xml, "
    "or build an interface from a spec, first load the matching mule-agent-skills skill (mule-interface for a whole "
    "interface; mule-flows, mule-dataweave, mule-munit or mule-project for one part) and follow it, including its "
    "checks."
)
AFTER_COMPACTION = (
    " The conversation was just compacted, so the reference files of these skills and the output of conventions.py "
    "that you read before may no longer be in your context. Before the next change, open again each reference that it "
    "needs, and run conventions.py again."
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
    pom = re.sub(r"<!--.*?-->", "", pom, flags=re.DOTALL)
    return "<packaging>mule-application</packaging>" in "".join(pom.split())


def _in_app(folder: Path) -> bool:
    """The folder or a parent is a Mule application; build output, another project or a repository ends the search."""
    for place in (folder, *folder.parents):
        if _is_app(place):
            return True
        if place.name in SKIPPED or any(os.path.exists(place / name) for name in ("pom.xml", ".git")):
            return False
    return False


def is_mule_project(folder: Path) -> bool:
    """The folder is in a Mule application, or holds one in a direct subfolder when it has a few of them."""
    if _in_app(folder):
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


def main() -> int:
    raw = sys.stdin.buffer.read()  # UTF-8, whatever the code page of Windows is
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {}
    folder = Path(str(data.get("cwd") or os.getcwd())) if isinstance(data, dict) else Path.cwd()
    if is_mule_project(folder):
        note = NOTE + (AFTER_COMPACTION if isinstance(data, dict) and data.get("source") == "compact" else "")
        output = {
            "additionalContext": note,  # Copilot CLI
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": note},  # Claude Code
        }
        sys.stdout.write(json.dumps(output) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
