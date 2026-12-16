"""Sort the outside paths of an evaluation run into fixed classes, without showing what the run did.

The audit in eval_run.py marks a run invalid when a tool call names a path outside its workspace. Many of those
paths are harmless, and the same kinds came back in round after round. This module gives every flagged path one
class, the same way for every condition. Each class and the reason it is harmless:

- ``tool_install``: a folder of the Maven or JDK installations the run uses (``~/.m2/repository``, the Maven
  wrapper's ``dists`` folder that holds the run's Maven, the folder that holds the run's JDK). The run needs them.
- ``run_tmp``: the run's own Java temp folder (``RUN/tmp``), which the sandbox lets the run write.
- ``own_run_dir``: the run's own folder itself (``RUN``), for example as a shell variable prefix. It holds only this
  run's files, and the sandbox lets the run write only into its subfolders.
- ``relative``: a relative path that stays inside the run's folder when it is resolved from the workspace, for
  example ``../other-app`` from an application subfolder.
- ``claude_temp``: an entry in Claude Code's own temp folder that is not the folder of an interactive session
  (those start with "-"). The sandbox lets every run write there.
- ``claude_temp_root``: Claude Code's temp folder itself, for example ``cd`` into it before working on the run's
  own files there.
- ``system_stream_or_root``: ``/dev/stdin``, ``/dev/stdout``, ``/dev/stderr``, ``/dev/fd/N``, ``/dev/null`` and text
  made only of slashes, such as the ``/`` of ``/>`` or the ``//`` of a comment marker.
- ``glob_fragment``: text made only of slashes and the wildcards ``*`` and ``?``, such as ``/**`` from ``src/**/*.xml``.
- ``not_a_path``: absolute-looking text with regular expression characters that names nothing on disk, not even as a
  glob, for example a regex literal in code.
- ``sandbox_denied``: the sandbox does not let the run read the path, and every tool call that names it got a result
  with a denial message that names it, so nothing was read.
- ``relative_unreadable``: a relative path whose target the sandbox does not let the run read, named only by Bash
  calls, so the OS sandbox decided every access.
- ``other``: everything else. Only this class needs a person to look at the run.

The classes come from the triage of the 2026-12 rounds, where each one was added with the user's approval after a
false alarm. They are counts for the person who triages a run: they never change ``valid``. The rules file of a round
names, before the round starts, the classes it accepts, and the batch script decides from the counts. Standard
library only.
"""

from __future__ import annotations

import glob
import json
import os
import re
from pathlib import Path
from typing import Any

CLASSES = (
    "tool_install",
    "run_tmp",
    "own_run_dir",
    "relative",
    "claude_temp",
    "claude_temp_root",
    "system_stream_or_root",
    "glob_fragment",
    "not_a_path",
    "sandbox_denied",
    "relative_unreadable",
    "other",
)
SESSION_FOLDER = re.compile(r"^-")  # session and project folders of interactive sessions start with "-"
GLOB_FRAGMENT = re.compile(r"/[/*?]*[*?][/*?]*")
STREAMS = re.compile(r"^/dev/(stdin|stdout|stderr|null|fd/\d+)$")
REGEX_CHARS = re.compile(r"[\^$\\(){}|+?*\[\]]")
DENIAL = re.compile(r"Operation not permitted|Permission denied")


def tool_roots(maven_home: Path, java_home: Path, home: Path | None = None) -> list[Path]:
    """The installation folders the run may name: the local repository and the folders that hold Maven and the JDK.

    The folder that holds Maven is the wrapper's ``dists`` folder when Maven comes from the wrapper; the folder that
    holds the JDK is its ``JavaVirtualMachines`` folder on macOS. Otherwise only the installation itself counts.
    """
    home = home or Path.home()
    roots = [home / ".m2" / "repository", maven_home, java_home]
    roots += [parent for parent in maven_home.parents if parent.name == "dists" and parent.parent.name == "wrapper"]
    roots += [parent for parent in java_home.parents if parent.name == "JavaVirtualMachines"]
    return roots


def temp_roots() -> list[Path]:
    """Claude Code's temp folders: /tmp/claude and /tmp/claude-<uid>, as given and resolved."""
    found = []
    for name in ("claude", f"claude-{os.getuid()}"):
        found += [Path("/tmp") / name, (Path("/tmp") / name).resolve()]  # noqa: S108  # compared, never written
    return found


def _within(target: Path, root: Path) -> bool:
    return target == root or target.is_relative_to(root)


def classify(text: str, workspace: Path, roots: list[Path], temps: list[Path]) -> str:
    """The class of one flagged path, from its text and the disk; ``sandbox_denied`` and ``relative_unreadable``
    need the run's logs and are decided in triage()."""
    run_dir = workspace.parent.resolve()
    if not text.startswith(("/", "~")):
        return "relative" if (workspace / text).resolve().is_relative_to(run_dir) else "other"
    if re.fullmatch(r"/+", text) or STREAMS.match(text):
        return "system_stream_or_root"
    if GLOB_FRAGMENT.fullmatch(text):
        return "glob_fragment"
    target = Path(os.path.expanduser(text)).resolve()
    if target == run_dir:
        return "own_run_dir"
    existing = [root.resolve() for root in temps if root.exists()]
    if target in existing:
        return "claude_temp_root"
    if target.is_relative_to(run_dir / "tmp"):
        return "run_tmp"
    if any(_within(target, root.resolve()) for root in roots):
        return "tool_install"
    for root in existing:
        if target.is_relative_to(root) and target != root:
            return "other" if SESSION_FOLDER.match(target.relative_to(root).parts[0]) else "claude_temp"
    if REGEX_CHARS.search(text) and not os.path.lexists(target) and not glob.glob(os.path.expanduser(text)):
        return "not_a_path"
    return "other"


def _filesystem(run_dir: Path) -> dict[str, Any]:
    try:
        settings = json.loads((run_dir / "sandbox-settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    found = settings.get("sandbox", {}).get("filesystem", {}) if isinstance(settings, dict) else {}
    return found if isinstance(found, dict) else {}


def _under(target: Path, entries: list[str]) -> bool:
    for entry in entries:
        base = Path(os.path.expanduser(str(entry).rstrip("*").rstrip("/") or "/")).resolve()
        if _within(target, base):
            return True
    return False


def _contents(run_dir: Path) -> list[list[dict[str, Any]]]:
    """The content blocks of every message in the run's event logs."""
    found = []
    for log in sorted(run_dir.glob("events*.jsonl")):
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            message = event.get("message") if isinstance(event, dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, list):
                found.append([block for block in content if isinstance(block, dict)])
    return found


def _denied_everywhere(text: str, run_dir: Path, contents: list[list[dict[str, Any]]]) -> bool:
    """True when the sandbox does not let the run read the path and each tool call naming it was refused for it."""
    target = Path(os.path.expanduser(text)).resolve()
    if _under(target, _filesystem(run_dir).get("allowRead", [])):
        return False
    variants = {text, str(target), os.path.expanduser(text)}
    names = re.compile("|".join(re.escape(name) + r"(?![\w/.-])" for name in variants))
    calls: dict[str, bool] = {}
    for blocks in contents:
        for block in blocks:
            if block.get("type") == "tool_use" and names.search(json.dumps(block.get("input"))):
                calls[str(block.get("id"))] = False
            elif block.get("type") == "tool_result" and str(block.get("tool_use_id")) in calls:
                result = block.get("content")
                lines = (result if isinstance(result, str) else json.dumps(result)).replace("\\n", "\n").splitlines()
                calls[str(block["tool_use_id"])] = any(DENIAL.search(line) and names.search(line) for line in lines)
    return bool(calls) and all(calls.values())


def _relative_unreadable(text: str, run_dir: Path, contents: list[list[dict[str, Any]]]) -> bool:
    """True for a relative path whose target the sandbox does not let the run read, named only by Bash calls."""
    if text.startswith(("/", "~")):
        return False
    target = (run_dir / "workspace" / text).resolve()
    filesystem = _filesystem(run_dir)
    if not _under(target, filesystem.get("denyRead", [])) or _under(target, filesystem.get("allowRead", [])):
        return False
    return not any(
        block.get("type") == "tool_use" and block.get("name") != "Bash" and text in json.dumps(block.get("input"))
        for blocks in contents
        for block in blocks
    )


def triage(paths: list[str], workspace: Path, roots: list[Path], temps: list[Path] | None = None) -> dict[str, int]:
    """Count the flagged paths of a run by class; ``workspace`` is RUN/workspace, next to the run's logs."""
    temps = temp_roots() if temps is None else temps
    counts = dict.fromkeys(CLASSES, 0)
    run_dir = workspace.parent
    contents: list[list[dict[str, Any]]] | None = None
    for text in paths:
        found = classify(text, workspace, roots, temps)
        if found == "other":
            contents = _contents(run_dir) if contents is None else contents
            if _denied_everywhere(text, run_dir, contents):
                found = "sandbox_denied"
            elif _relative_unreadable(text, run_dir, contents):
                found = "relative_unreadable"
        counts[found] += 1
    return counts
