from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import eval_triage
import pytest


@pytest.fixture
def run(tmp_path: Path) -> Path:
    run_dir = tmp_path / "run"
    (run_dir / "workspace" / "app").mkdir(parents=True)
    (run_dir / "tmp").mkdir()
    (tmp_path / "sibling").mkdir()
    settings = {
        "sandbox": {
            "filesystem": {
                "denyRead": [str(tmp_path / "home")],
                "allowRead": [str(run_dir / "workspace"), str(tmp_path / "home" / ".m2" / "repository")],
            }
        }
    }
    (run_dir / "sandbox-settings.json").write_text(json.dumps(settings), encoding="utf-8")
    return run_dir


def classify(text: str, run_dir: Path, temps: list[Path] | None = None) -> str:
    roots = eval_triage.tool_roots(run_dir.parent / "maven", run_dir.parent / "jdk", home=run_dir.parent / "home")
    return eval_triage.classify(text, run_dir / "workspace", roots, temps or [])


def test_each_path_class(run, tmp_path):
    temp = tmp_path / "claude-501"
    (temp / "-Users-someone-project").mkdir(parents=True)
    (temp / "own-task").mkdir()
    assert classify(str(run / "tmp" / "x.log"), run) == "run_tmp"
    assert classify(str(run), run) == "own_run_dir"
    assert classify("../workspace/app", run) == "relative"
    assert classify("../../sibling", run) == "other"
    assert classify(f"{tmp_path}/home/.m2/repository/org/x.jar", run) == "tool_install"
    assert classify(f"{tmp_path}/maven/lib", run) == "tool_install"
    assert classify("/dev/stderr", run) == "system_stream_or_root"
    assert classify("//", run) == "system_stream_or_root"
    assert classify("/**", run) == "glob_fragment"
    assert classify("/api/v[0-9]+$", run) == "not_a_path"
    assert classify(str(temp), run, [temp]) == "claude_temp_root"
    assert classify(f"{temp}/own-task/out.txt", run, [temp]) == "claude_temp"
    assert classify(f"{temp}/-Users-someone-project/x", run, [temp]) == "other"
    assert classify(f"{tmp_path}/sibling", run) == "other"


def test_tool_roots_add_the_folders_that_hold_maven_and_the_jdk(tmp_path):
    maven = tmp_path / ".m2" / "wrapper" / "dists" / "apache-maven-3.9.9-bin" / "h" / "apache-maven-3.9.9"
    jdk = tmp_path / "Library" / "Java" / "JavaVirtualMachines" / "jdk-17" / "Contents" / "Home"
    roots = eval_triage.tool_roots(maven, jdk, home=tmp_path)
    assert tmp_path / ".m2" / "wrapper" / "dists" in roots
    assert tmp_path / "Library" / "Java" / "JavaVirtualMachines" in roots
    assert {tmp_path / ".m2" / "repository", maven, jdk} <= set(roots)
    assert eval_triage.tool_roots(tmp_path / "mvn", tmp_path / "java", home=tmp_path) == [
        tmp_path / ".m2" / "repository",
        tmp_path / "mvn",
        tmp_path / "java",
    ]


def events(run_dir: Path, lines: list[dict[str, Any]]) -> None:
    (run_dir / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in lines), encoding="utf-8")


def call(number: int, name: str, **arguments: str) -> dict[str, Any]:
    block = {"type": "tool_use", "id": f"t{number}", "name": name, "input": arguments}
    return {"type": "assistant", "message": {"content": [block]}}


def reply(number: int, text: str) -> dict[str, Any]:
    return {
        "type": "user",
        "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{number}", "content": text}]},
    }


def test_a_path_the_sandbox_refused_every_time_is_sandbox_denied(run, tmp_path):
    secret = f"{tmp_path}/home/.m2/settings.xml"
    events(run, [call(1, "Bash", command=f"cat {secret}"), reply(1, f"cat: {secret}: Operation not permitted")])
    counts = eval_triage.triage([secret], run / "workspace", [], temps=[])
    assert counts["sandbox_denied"] == 1
    assert counts["other"] == 0


def test_a_path_read_once_without_a_denial_stays_other(run, tmp_path):
    secret = f"{tmp_path}/home/.m2/settings.xml"
    events(
        run,
        [
            call(1, "Bash", command=f"cat {secret}"),
            reply(1, f"cat: {secret}: Operation not permitted"),
            call(2, "Bash", command=f"head {secret}"),
            reply(2, "<settings/>"),
        ],
    )
    assert eval_triage.triage([secret], run / "workspace", [], temps=[])["other"] == 1


def test_a_relative_path_only_bash_named_under_a_denied_folder_is_unreadable(run, tmp_path):
    relative = "../../home/notes"
    events(run, [call(1, "Bash", command=f"ls {relative}"), reply(1, "ls: cannot open")])
    assert eval_triage.triage([relative], run / "workspace", [], temps=[])["relative_unreadable"] == 1
    events(run, [call(1, "Read", file_path=relative), reply(1, "text")])
    assert eval_triage.triage([relative], run / "workspace", [], temps=[])["other"] == 1
