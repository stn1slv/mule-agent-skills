from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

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
