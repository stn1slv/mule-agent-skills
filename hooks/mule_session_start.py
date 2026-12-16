"""SessionStart hook: in a Mule 4 project, remind the agent to load the plugin's skills.

Claude Code and GitHub Copilot CLI both run this hook from the plugin. It reads the session's folder from the JSON on
stdin and prints nothing outside a Mule project. Copilot takes the text from the top-level additionalContext, Claude
Code from hookSpecificOutput, so the output carries both.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

NOTE = (
    "This folder holds a Mule 4 project. Before you read or change its flows, DataWeave, MUnit tests or pom.xml, "
    "load the matching mule-agent-skills skill (mule-interface for a whole interface from a spec; mule-flows, "
    "mule-dataweave, mule-munit or mule-project for one part) and follow it, including its checks."
)


def is_mule_project(folder: Path) -> bool:
    """A Mule application in the folder or one level below: its pom packaging, or a src/main/mule folder."""
    for root in (folder, *sorted(p for p in folder.iterdir() if p.is_dir())) if folder.is_dir() else ():
        if (root / "src" / "main" / "mule").is_dir():
            return True
        try:
            pom = (root / "pom.xml").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "<packaging>mule-application</packaging>" in "".join(pom.split()):
            return True
    return False


def main() -> int:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {}
    folder = Path(str(data.get("cwd") or os.getcwd()))
    if is_mule_project(folder):
        output = {"additionalContext": NOTE, "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": NOTE}}
        print(json.dumps(output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
