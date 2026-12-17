from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "mule_session_start.py"
MINIMAL_APP = Path(__file__).parent / "fixtures" / "apps" / "minimal"


def run_hook(stdin: str, cwd: Path | None = None) -> str:
    done = subprocess.run(  # noqa: S603  # the test interpreter and the hook script of this repository
        [sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True, check=True, cwd=cwd
    )
    return done.stdout


def session(folder: Path) -> str:
    return json.dumps({"cwd": str(folder), "hook_event_name": "SessionStart", "source": "startup"})


def test_mule_project_gets_the_note_in_both_forms():
    output = json.loads(run_hook(session(MINIMAL_APP)))
    assert "mule-agent-skills" in output["additionalContext"]  # read by Copilot CLI
    expected = {"hookEventName": "SessionStart", "additionalContext": output["additionalContext"]}
    assert output["hookSpecificOutput"] == expected  # read by Claude Code


def test_pom_packaging_alone_marks_a_mule_project(tmp_path):
    (tmp_path / "pom.xml").write_text("<project><packaging>mule-application</packaging></project>", encoding="utf-8")
    assert run_hook(session(tmp_path))


def test_parent_folder_with_a_mule_project_gets_the_note(tmp_path):
    (tmp_path / "app" / "src" / "main" / "mule").mkdir(parents=True)
    (tmp_path / "tools-py").mkdir()
    assert run_hook(session(tmp_path))


def test_other_folders_get_nothing(tmp_path):
    (tmp_path / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / "target" / "src" / "main" / "mule").mkdir(parents=True)  # build output is skipped
    assert run_hook(session(tmp_path)) == ""


def test_folder_with_many_subfolders_gets_nothing(tmp_path):
    for index in range(21):
        (tmp_path / f"repo{index}").mkdir()
    (tmp_path / "repo0" / "src" / "main" / "mule").mkdir(parents=True)
    assert run_hook(session(tmp_path)) == ""


def test_bad_input_gets_nothing(tmp_path):
    assert run_hook("not json", cwd=tmp_path) == ""  # falls back to the working folder, which holds no project
    assert run_hook("not json", cwd=MINIMAL_APP)
    assert run_hook(json.dumps({"cwd": str(tmp_path / "missing")})) == ""


ROOT = HOOK.parent.parent
HOOKS_JSON = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
COMMANDS = HOOKS_JSON["hooks"]["SessionStart"][0]["hooks"][0]
SHELLS = {"command": ["/bin/sh", "-c"], "powershell": [shutil.which("pwsh") or "pwsh", "-NoProfile", "-Command"]}


def fake_bin(folder: Path, python3: str) -> Path:
    """A PATH with only the interpreters of one case: 'works', 'stub' (fails like the Windows Store alias) or 'py'."""
    folder.mkdir()
    scripts = {
        "works": {"python3": f'exec "{sys.executable}" "$@"'},
        "stub": {"python3": "echo 'Python was not found' >&2; exit 1", "python": f'exec "{sys.executable}" "$@"'},
        "py": {"py": f'[ "$1" = -3 ] && shift; exec "{sys.executable}" "$@"'},
    }[python3]
    for name, body in scripts.items():
        (folder / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (folder / name).chmod(0o755)
    return folder


def run_command(key: str, case: str, folder: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    env = {"PATH": str(fake_bin(tmp_path / "bin", case)), "CLAUDE_PLUGIN_ROOT": str(ROOT), "HOME": str(tmp_path)}
    return subprocess.run(  # noqa: S603  # the hook command of this repository, in a fixed shell
        [*SHELLS[key], COMMANDS[key]],
        input=session(folder),
        capture_output=True,
        text=True,
        check=False,
        cwd=folder,
        env=env,
    )


@pytest.mark.parametrize("key", ["command", "powershell"])
@pytest.mark.parametrize("case", ["works", "stub", "py"])
def test_hook_command_finds_a_python_and_gives_the_note_once(key, case, tmp_path):
    if key == "powershell" and not shutil.which("pwsh"):
        pytest.skip("pwsh is not installed")
    done = run_command(key, case, MINIMAL_APP, tmp_path)
    assert done.returncode == 0, done.stderr
    assert "mule-agent-skills" in json.loads(done.stdout)["additionalContext"]  # one JSON object, so the note came once


@pytest.mark.parametrize("key", ["command", "powershell"])
def test_hook_command_says_nothing_outside_a_mule_project(key, tmp_path):
    if key == "powershell" and not shutil.which("pwsh"):
        pytest.skip("pwsh is not installed")
    (tmp_path / "other").mkdir()
    done = run_command(key, "works", tmp_path / "other", tmp_path)
    assert (done.returncode, done.stdout) == (0, "")
