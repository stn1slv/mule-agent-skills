"""Check, before a release, that every place names the new version and that the plugin copy is up to date.

Usage:
    python3 tools/release_check.py VERSION

Run it after the version bump is committed and before the release pull request.
It changes nothing in the repository: the plugin is built into a temporary folder
and compared with plugins/mule-agent-skills/. It checks:

- the version in pyproject.toml, in uv.lock and in the plugin manifest;
- the status line of README.md ("Version VERSION has ...");
- the committed plugin copy against a fresh build;
- that no local tag vVERSION exists (tags on GitHub are not checked: run git fetch --tags first);
- that the working tree has no uncommitted changes.

Output: {"version", "ok", "problems"}. Exit codes: 0 ready, 1 a problem, 2 usage error.

Development tool: it imports build.py, which needs PyYAML from the development dependencies.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # runs git with fixed arguments
import sys
import tempfile
from pathlib import Path

import build

VERSION = re.compile(r"\d+\.\d+\.\d+")
SKIPPED = {"__pycache__", ".DS_Store"}
STATUS = re.compile(r"^> \*\*Status:\*\*.*?\bVersion (\S+) has", re.MULTILINE)


def _files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and not SKIPPED & set(path.parts) and path.suffix != ".pyc"
    }


def _git(root: Path, *args: str) -> str | None:
    """Git's output, or None when Git failed: then the state is unknown, not clean."""
    try:
        completed = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    return completed.stdout if completed.returncode == 0 else None


def check(root: Path, version: str, built_plugin: Path) -> list[str]:
    """Return the problems that stop a release of version from root; built_plugin is a fresh build."""
    problems: list[str] = []
    found = re.search(r'^version = "([^"]+)"', (root / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE)
    if not found or found.group(1) != version:
        problems.append(f"pyproject.toml has version {found.group(1) if found else 'none'}, not {version}.")
    lock = re.search(
        rf'^name = "{build.PLUGIN_NAME}"\nversion = "([^"]+)"',
        (root / "uv.lock").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if not lock or lock.group(1) != version:
        problems.append(f"uv.lock has version {lock.group(1) if lock else 'none'}, not {version}: run uv lock.")
    manifest = root / "plugins" / build.PLUGIN_NAME / ".claude-plugin" / "plugin.json"
    shown = json.loads(manifest.read_text(encoding="utf-8")).get("version") if manifest.is_file() else None
    if shown != version:
        problems.append(f"The plugin manifest has version {shown}, not {version}: run make build.")
    status = STATUS.search((root / "README.md").read_text(encoding="utf-8"))
    if not status or status.group(1) != version:
        problems.append(f'The README status line does not say "Version {version} has".')
    committed, fresh = _files(root / "plugins" / build.PLUGIN_NAME), _files(built_plugin)
    differ = sorted(name for name in committed.keys() | fresh.keys() if committed.get(name) != fresh.get(name))
    if differ:
        problems.append(
            f"The committed plugin differs from a fresh build in {len(differ)} files, such as {differ[0]}: "
            "run make build and commit plugins/."
        )
    tags = _git(root, "tag", "--list", f"v{version}")
    if tags is None:
        problems.append("Git could not list the tags, so an existing tag cannot be ruled out.")
    elif tags.strip():
        problems.append(f"The tag v{version} already exists.")
    changes = _git(root, "status", "--porcelain")
    if changes is None:
        problems.append("Git could not read the working tree, so uncommitted changes cannot be ruled out.")
    elif changes.strip():
        problems.append("The working tree has uncommitted changes.")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that the repository is ready to release VERSION.")
    parser.add_argument("version", help="the version to release, such as 0.5.1")
    args = parser.parse_args(argv)
    if not VERSION.fullmatch(args.version):
        parser.error(f"version: expected MAJOR.MINOR.PATCH, such as 0.5.1, not {args.version}")
    with tempfile.TemporaryDirectory() as out:
        try:
            build.build(Path(out))
        except build.BuildError as err:
            problems = [f"The build failed: {err}"]
        else:
            problems = check(build.ROOT, args.version, Path(out) / "claude-plugin")
    sys.stdout.write(json.dumps({"version": args.version, "ok": not problems, "problems": problems}, indent=2) + "\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
