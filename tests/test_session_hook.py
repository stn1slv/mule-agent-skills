from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.hook_shells import SHELLS, add_python, command_line, environment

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


def test_after_a_compaction_the_note_also_names_the_references(tmp_path):
    after = json.dumps({"cwd": str(MINIMAL_APP), "hook_event_name": "SessionStart", "source": "compact"})
    start, compacted = (json.loads(run_hook(text)) for text in (session(MINIMAL_APP), after))
    assert compacted["additionalContext"].startswith(start["additionalContext"])
    assert "reference" in compacted["additionalContext"]
    assert "conventions.py" in compacted["additionalContext"]
    assert compacted["hookSpecificOutput"]["additionalContext"] == compacted["additionalContext"]
    assert "reference" not in start["additionalContext"]
    assert run_hook(after.replace(json.dumps(str(MINIMAL_APP)), json.dumps(str(tmp_path)))) == ""


def test_pom_packaging_alone_marks_a_mule_project(tmp_path):
    (tmp_path / "pom.xml").write_text("<project><packaging>mule-application</packaging></project>", encoding="utf-8")
    assert run_hook(session(tmp_path))


def test_parent_folder_with_a_mule_project_gets_the_note(tmp_path):
    (tmp_path / "app" / "src" / "main" / "mule").mkdir(parents=True)
    (tmp_path / "tools-py").mkdir()
    assert run_hook(session(tmp_path))


@pytest.mark.parametrize("inside", ["src", "src/main/mule", "src/test/munit"])
def test_a_folder_inside_an_application_gets_the_note(tmp_path, inside):
    (tmp_path / "app" / "src" / "main" / "mule").mkdir(parents=True)
    folder = tmp_path / "app" / inside
    folder.mkdir(parents=True, exist_ok=True)
    assert run_hook(session(folder))


@pytest.mark.parametrize("inside", ["target/classes", "node_modules/lib", "tool/src", "other/docs"])
def test_build_output_and_other_projects_in_an_application_get_nothing(tmp_path, inside):
    (tmp_path / "src" / "main" / "mule").mkdir(parents=True)
    folder = tmp_path / inside
    folder.mkdir(parents=True)
    (tmp_path / "tool").mkdir(exist_ok=True)
    (tmp_path / "tool" / "pom.xml").write_text("<project><packaging>jar</packaging></project>", encoding="utf-8")
    (tmp_path / "other" / ".git").mkdir(parents=True)
    assert run_hook(session(folder)) == ""


@pytest.mark.parametrize("name", ["build", "dist"])
def test_an_application_below_a_folder_named_like_build_output_gets_the_note(tmp_path, name):
    (tmp_path / name / "app" / "src" / "main" / "mule").mkdir(parents=True)
    assert run_hook(session(tmp_path / name))
    assert run_hook(session(tmp_path / name / "app" / "src"))


def test_a_packaging_in_a_comment_is_no_mule_project(tmp_path):
    pom = "<project><!-- <packaging>mule-application</packaging> --></project>"
    (tmp_path / "pom.xml").write_text(pom, encoding="utf-8")
    assert not run_hook(session(tmp_path))


def test_other_folders_get_nothing(tmp_path):
    (tmp_path / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / "target" / "src" / "main" / "mule").mkdir(parents=True)  # build output is skipped
    assert run_hook(session(tmp_path)) == ""


def test_a_folder_name_outside_ascii(tmp_path):
    folder = tmp_path / "\u0437\u0430\u043a\u0430\u0437 \u00e9"
    (folder / "src" / "main" / "mule").mkdir(parents=True)
    data = json.dumps({"cwd": str(folder)}, ensure_ascii=False).encode()
    done = subprocess.run([sys.executable, str(HOOK)], input=data, capture_output=True, check=True)  # noqa: S603
    assert b"mule-agent-skills" in done.stdout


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
CASES = {
    "works": {"python3": "works"},
    "stub": {"python3": "stub", "python": "works"},
    "broken": {"python3": "broken", "python": "works"},
    "py": {"py": "launcher"},
}


def run_command(shell: str, case: str, folder: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    if not SHELLS[shell][1]:
        pytest.skip(f"the shell for {shell} is not installed")
    for name, kind in CASES[case].items():
        add_python(tmp_path / "bin", name, kind)
    return subprocess.run(  # noqa: S603  # the hook command of this repository, in a fixed shell
        command_line(shell, COMMANDS, ROOT),
        input=session(folder),
        capture_output=True,
        text=True,
        check=False,
        cwd=folder,
        env=environment(tmp_path / "bin", tmp_path, CLAUDE_PLUGIN_ROOT=str(ROOT)),
    )


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("case", CASES)
def test_hook_command_finds_a_python_and_gives_the_note_once(shell, case, tmp_path):
    done = run_command(shell, case, MINIMAL_APP, tmp_path)
    assert done.returncode == 0, done.stderr
    assert "mule-agent-skills" in json.loads(done.stdout)["additionalContext"]  # one JSON object, so the note came once


@pytest.mark.parametrize("shell", SHELLS)
def test_hook_command_says_nothing_outside_a_mule_project(shell, tmp_path):
    (tmp_path / "other").mkdir()
    done = run_command(shell, "works", tmp_path / "other", tmp_path)
    assert (done.returncode, done.stdout) == (0, "")
