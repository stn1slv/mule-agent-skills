"""Hook around an edit in a Mule 4 application: which files the edit names.

Claude Code and GitHub Copilot CLI send the same event names and "Edit" or "Write" as the tool, but the input differs:
an object with file_path (Claude Code) or path (Copilot), or, for Copilot's apply_patch, the text of the patch.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# The lines of an apply_patch text that name a file. The lines of the content start with "+", "-", " " or "@@".
_PATCH_FILE = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.MULTILINE)


def edited_files(data: dict[str, Any]) -> list[Path]:
    """The files that the edit adds, changes, deletes or renames (old and new name), without duplicates."""
    tool_input = data.get("tool_input")
    if isinstance(tool_input, str):
        names = _PATCH_FILE.findall(tool_input)
    elif isinstance(tool_input, dict):
        name = tool_input.get("file_path") or tool_input.get("path")
        names = [name] if isinstance(name, str) else []
    else:
        names = []
    cwd = data.get("cwd")
    folder = Path(cwd) if isinstance(cwd, str) else Path()
    return list(dict.fromkeys(folder / name for name in names))
