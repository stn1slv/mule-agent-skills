"""The shells that run the commands of hooks.json, and stand-ins for the Python that they look for."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

WINDOWS = os.name == "nt"
# Without these, Python and PowerShell do not start on Windows, or do not find their folders.
KEPT = ("SYSTEMROOT", "PATHEXT", "COMSPEC", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA")


def _git_bash() -> str:
    """The bash.exe of Git for Windows; the one on PATH can be the one of WSL."""
    git = shutil.which("git")
    found = [folder / "bin" / "bash.exe" for folder in Path(git).resolve().parents] if git else []
    return next((str(path) for path in found if path.is_file()), "")


# Name: (the key in hooks.json, the program or "" when it is not installed, its options).
SHELLS = {
    "command": ("command", _git_bash() if WINDOWS else "/bin/sh", ["-c"]),
    "pwsh": ("powershell", shutil.which("pwsh") or "", ["-NoProfile", "-Command"]),
}
# On Windows without Git Bash, Claude Code runs "command" in PowerShell (code.claude.com/docs/en/hooks.md).
SHELLS["command-in-pwsh"] = ("command", *SHELLS["pwsh"][1:])
if WINDOWS:
    SHELLS["powershell-5.1"] = ("powershell", shutil.which("powershell") or "", ["-NoProfile", "-Command"])
    SHELLS["command-in-powershell-5.1"] = ("command", *SHELLS["powershell-5.1"][1:])


def command_line(shell: str, hook: dict[str, str], plugin: Path) -> list[str]:
    """The program and its arguments for a hook of hooks.json. On Windows, Claude Code puts the folder of the plugin
    in the text, with slashes for Git Bash and backslashes for PowerShell, and in the environment."""
    key, program, options = SHELLS[shell]
    text = hook[key]
    if key == "command" and (WINDOWS or shell != "command"):
        text = text.replace("${CLAUDE_PLUGIN_ROOT}", plugin.as_posix() if shell == "command" else str(plugin))
    return [program, *options, text]


def environment(path: Path, home: Path, **more: str) -> dict[str, str]:
    """Only this folder is on PATH, so that no other Python is found."""
    kept = {name: os.environ[name] for name in KEPT if name in os.environ} if WINDOWS else {}
    return {**kept, "PATH": str(path), "HOME": str(home), **more}


def add_python(folder: Path, name: str, kind: str) -> None:
    """A command with this name. works: this Python. stub: fails like the alias of the Microsoft Store.
    broken: cannot start.
    old: says that it is Python 3.8. launcher: takes -3 first, like py."""
    folder.mkdir(exist_ok=True)
    if kind == "broken":
        (folder / (f"{name}.exe" if WINDOWS else name)).write_bytes(b"#!/no/such/interpreter\n")
        (folder / (f"{name}.exe" if WINDOWS else name)).chmod(0o755)
        return
    if WINDOWS and kind == "works":  # an .exe, like an installed Python
        shutil.copy(sys.executable, folder / f"{name}.exe")
        settings = Path(sys.executable).parent.parent / "pyvenv.cfg"
        if settings.is_file():
            shutil.copy(settings, folder)
        return
    start = "import runpy, sys; sys.argv = sys.argv[1:]; "
    if kind == "old":
        start += "sys.version_info = (3, 8); "
    if kind == "launcher":
        start += "assert sys.argv.pop(0) == '-3'; "
    (folder / f"{name}.py").write_text(f"{start}runpy.run_path(sys.argv[0], run_name='__main__')\n", encoding="utf-8")
    run = f'"{sys.executable}" "{folder / name}.py"'
    message = "echo Python was not found"
    shell = f"{message} >&2; exit 1" if kind == "stub" else f'exec {run} "$@"'
    (folder / name).write_bytes(f"#!/bin/sh\n{shell}\n".encode())
    (folder / name).chmod(0o755)
    if WINDOWS:  # PowerShell does not run the file without an extension
        batch = f"{message} 1>&2\r\n@exit /b 9009" if kind == "stub" else f"{run} %*"
        (folder / f"{name}.cmd").write_bytes(f"@{batch}\r\n".encode())
