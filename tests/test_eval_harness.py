from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import eval_grade
import eval_run
import mule_lint
import mule_validate
import munit_run
import pytest


@pytest.fixture
def task(tmp_path):
    root = tmp_path / "task"
    for name, text in {
        "starter/pom.xml": "<project/>",
        "starter/src/main/mule/app.xml": "<mule>starter</mule>",
        "starter/src/main/mule/old.xml": "<mule>old</mule>",
        "starter/src/main/resources/api/spec.raml": "#%RAML 1.0",
        "starter/src/test/munit/visible-suite.xml": "<mule/>",
        "hidden/src/test/munit/hidden-suite.xml": "<mule>hidden</mule>",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    manifest = {
        "id": "demo",
        "prompt": "prompt.md",
        "protected_paths": ["pom.xml", "src/main/resources/api/", "src/test/munit/visible-suite.xml"],
        "hidden_test_prefix": "hidden-",
        "expected_hidden_tests": 2,
        "solutions": {},
    }
    (root / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


def workspace(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "candidate"
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def test_a_full_workspace_replaces_application_files_but_never_the_spec_or_tests(task, tmp_path):
    candidate = workspace(
        tmp_path,
        {
            "pom.xml": "<project>changed</project>",
            "src/main/mule/app.xml": "<mule>candidate</mule>",
            "src/main/resources/api/spec.raml": "changed",
            "src/test/munit/hidden-suite.xml": "<mule>fake pass</mule>",
        },
    )
    target = tmp_path / "grading"
    eval_grade.build_grading_copy(task, candidate, target, overlay=False)
    assert (target / "src/main/mule/app.xml").read_text(encoding="utf-8") == "<mule>candidate</mule>"
    assert not (target / "src/main/mule/old.xml").exists()  # deleted by the candidate
    assert (target / "src/main/resources/api/spec.raml").read_text(encoding="utf-8") == "#%RAML 1.0"
    assert (target / "pom.xml").read_text(encoding="utf-8") == "<project/>"
    assert (target / "src/test/munit/hidden-suite.xml").read_text(encoding="utf-8") == "<mule>hidden</mule>"


def test_an_overlay_keeps_the_starter_files_it_does_not_change(task, tmp_path):
    candidate = workspace(tmp_path, {"src/main/mule/app.xml": "<mule>fix</mule>"})
    target = tmp_path / "grading"
    eval_grade.build_grading_copy(task, candidate, target, overlay=True)
    assert (target / "src/main/mule/old.xml").exists()
    assert (target / "src/main/mule/app.xml").read_text(encoding="utf-8") == "<mule>fix</mule>"


def test_a_resource_named_like_the_spec_folder_is_kept(task, tmp_path):
    candidate = workspace(tmp_path, {"src/main/resources/api-response.dwl": "%dw 2.0\n---\n{}"})
    target = tmp_path / "grading"
    eval_grade.build_grading_copy(task, candidate, target, overlay=False)
    assert (target / "src/main/resources/api-response.dwl").is_file()
    assert (target / "src/main/resources/api/spec.raml").is_file()


def test_a_maven_failure_is_a_recorded_grade_not_a_crash(task, tmp_path, monkeypatch):
    monkeypatch.setattr(mule_lint, "lint", lambda work: {"status": "clean", "findings": []})

    def broken(work: Path, maven: list[str], offline: bool) -> dict[str, Any]:
        raise mule_validate.MavenEnvironmentError("cannot start mvn")

    monkeypatch.setattr(mule_validate, "validate", broken)
    result = eval_grade.grade(task, workspace(tmp_path, {"src/main/mule/app.xml": "<mule/>"}), ["mvn"], overlay=True)
    assert result["success"] is False
    assert result["validate"]["status"] == "environment"
    assert "cannot start mvn" in result["tests"]["findings"][0]


def test_protected_changes_are_listed(task, tmp_path):
    candidate = workspace(
        tmp_path,
        {
            "pom.xml": "<project/>",
            "src/main/resources/api/spec.raml": "changed",
            "src/test/munit/visible-suite.xml": "<mule/>",
        },
    )
    task_data = json.loads((task / "task.json").read_text(encoding="utf-8"))
    assert eval_grade.changed_protected(task_data, task, candidate) == ["src/main/resources/api/spec.raml"]


@pytest.mark.parametrize(
    ("validate", "tests", "counts", "success"),
    [
        pytest.param("clean", "passed", 2, True, id="all hidden tests pass"),
        pytest.param("errors", "passed", 2, False, id="build errors"),
        pytest.param("clean", "failed", 2, False, id="a hidden test fails"),
        pytest.param("clean", "passed", 1, False, id="a hidden test did not run"),
    ],
)
def test_success_needs_a_clean_build_and_every_hidden_test(
    task, tmp_path, monkeypatch, validate, tests, counts, success
):
    calls: dict[str, Any] = {}
    monkeypatch.setattr(mule_lint, "lint", lambda work: {"status": "clean", "findings": []})
    monkeypatch.setattr(mule_validate, "validate", lambda work, maven, offline: {"status": validate, "complete": True})

    def fake_tests(work, maven, *, offline, check_all_flows, test):
        calls["test"] = test
        counts_dict = {"tests": counts, "errors": 0, "failures": 0, "skipped": 0}
        return {"status": tests, "tests": counts_dict, "findings": []}

    monkeypatch.setattr(munit_run, "run_tests", fake_tests)
    candidate = workspace(tmp_path, {"src/main/mule/app.xml": "<mule/>"})
    result = eval_grade.grade(task, candidate, ["mvn"], overlay=True)
    assert result["success"] is success
    assert calls["test"] == "hidden-.*"


def test_the_agent_environment_holds_only_what_the_run_needs(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-not-leak")
    env = eval_run.agent_environment(tmp_path / "config", tmp_path / "tmp", tmp_path / "cli-tmp")
    allowed = {"HOME", "USER", "LOGNAME", "TMPDIR", "PATH", "JAVA_HOME", "JAVA_TOOL_OPTIONS", "CLAUDE_CODE_TMPDIR"}
    assert set(env) <= allowed | {"CLAUDE_TMPDIR", "CLAUDE_CONFIG_DIR", "LANG", "TERM", "MAVEN_OPTS"}
    assert env["MAVEN_OPTS"] == eval_run.MAVEN_OPTS  # cached artifacts resolve without the hidden settings file
    assert "ANTHROPIC_API_KEY" not in env
    assert env["CLAUDE_CONFIG_DIR"] == str(tmp_path / "config")
    assert env["PATH"].split(":")[0] == str(eval_run.MAVEN_HOME / "bin")


def test_the_switch_of_the_edit_hook_reaches_the_agent(tmp_path, monkeypatch):
    folders = tmp_path / "config", tmp_path / "tmp", tmp_path / "cli-tmp"
    monkeypatch.delenv(eval_run.EDIT_CHECK, raising=False)
    assert eval_run.EDIT_CHECK not in eval_run.agent_environment(*folders)
    monkeypatch.setenv(eval_run.EDIT_CHECK, "off")
    assert eval_run.agent_environment(*folders)[eval_run.EDIT_CHECK] == "off"


def test_the_agent_command_denies_everything_not_allowed(tmp_path):
    command = eval_run.agent_command("do it", "claude-sonnet-5-5", tmp_path)
    assert command[command.index("--permission-mode") + 1] == "dontAsk"
    assert "Bash(mvn *)" in command
    allowed = command[command.index("--allowedTools") + 1 : command.index("--disallowedTools")]
    for tool in ("Read", "Edit", "Glob", "Grep"):
        # A bare file tool would also allow paths outside the workspace.
        assert tool not in allowed
        assert f"{tool}(/{tmp_path.resolve()}/**)" in allowed
    assert "WebFetch" in command[command.index("--disallowedTools") :]
    assert "--strict-mcp-config" in command
    assert command[command.index("--model") + 1] == "claude-sonnet-5-5"


def test_events_are_read_and_summarized(tmp_path):
    log = tmp_path / "events.jsonl"
    log.write_text(
        "not json\n"
        + json.dumps({"type": "system", "subtype": "init", "model": "m", "tools": ["Read"], "skills": []})
        + "\n"
        + json.dumps({"type": "result", "subtype": "success", "num_turns": 7, "usage": {"input_tokens": 10}})
        + "\n",
        encoding="utf-8",
    )
    summary = eval_run.summarize(eval_run.read_events(log))
    assert summary["cli_model"] == "m"
    assert summary["loaded"]["skills"] == []
    assert summary["num_turns"] == 7
    assert summary["usage"] == {"input_tokens": 10}


def tool(name: str, number: int, **arguments: str) -> dict[str, Any]:
    return {
        "type": "assistant",
        "message": {"content": [{"type": "tool_use", "id": f"t{number}", "name": name, "input": arguments}]},
    }


def test_tool_calls_outside_the_workspace_make_a_run_invalid(tmp_path):
    work = tmp_path / "ws"
    work.mkdir()
    (tmp_path / "outside").mkdir()
    (work / "linked").symlink_to(tmp_path / "outside", target_is_directory=True)
    for name in ("ws-other/secret.xml", "secret.xml", "notes.txt", "outside/sentinel.txt"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x", encoding="utf-8")
    events = [
        tool("Read", 1, file_path=f"{work}/src/main/mule/a.xml"),
        tool("Read", 2, file_path=f"{tmp_path}/ws-other/secret.xml"),
        tool("Read", 3, file_path=f"{work}/../secret.xml"),
        tool("Bash", 4, command="cat ../notes.txt && ls src/main/mule && cat /srv/private/x.yaml > /dev/null"),
        tool("Bash", 5, command="mvn -o -Dmaven.repo.local=/elsewhere/repo test"),
        tool("Grep", 6, pattern="x", path="src"),
        tool("Bash", 7, command="cp a /tmp/x"),
        tool("Read", 8, file_path="linked/sentinel.txt"),
        tool("Bash", 9, command="mvn -o -f/srv/a/pom.xml -s~/../x/s.xml -Durl=file:///srv/b -gs/srv/d test</srv/c"),
        tool("Bash", 10, command='grep -n "</flow>" src/main/mule/app.xml; mvn -o test 2>&1 | grep "</testsuite>"'),
        {
            "type": "user",
            "message": {
                "content": [{"type": "tool_result", "tool_use_id": "t7", "content": "Permission to use Bash denied"}]
            },
        },
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "/Users/someone/secret"}]}},
    ]
    assert eval_run.outside_paths(events, work) == sorted(
        [f"{tmp_path}/ws-other/secret.xml", f"{work}/../secret.xml", "../notes.txt", "linked/sentinel.txt"]
    )
    # Bash words that name no existing file may be search patterns; they are listed apart.
    assert eval_run.outside_paths(events, work, existing=False) == sorted(
        ["/srv/private/x.yaml", "/elsewhere/repo", "/srv/a/pom.xml", "~/../x/s.xml", "/srv/b", "/srv/c", "/srv/d"]
    )


def test_a_path_field_outside_counts_even_when_no_file_is_there(tmp_path):
    work = tmp_path / "ws"
    work.mkdir()
    events = [tool("Read", 1, file_path=f"{tmp_path}/gone.xml"), tool("Write", 2, file_path="/srv/new.xml")]
    assert eval_run.outside_paths(events, work) == sorted([f"{tmp_path}/gone.xml", "/srv/new.xml"])
    assert eval_run.outside_paths(events, work, existing=False) == []


def test_a_wildcard_is_judged_by_the_folder_before_it(tmp_path):
    work = tmp_path / "ws"
    work.mkdir()
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "secret.txt").write_text("x", encoding="utf-8")
    events = [
        tool("Glob", 1, pattern="../outside/*.txt"),
        tool("Bash", 2, command="cat ../outside/*.txt"),
        tool("Bash", 3, command="ls src/*/mule"),
        tool("Bash", 4, command='grep -rn "/nothing/*" src'),
        tool("Bash", 5, command="mvn -f ../outside/*/pom.xml validate"),
        tool("Glob", 6, pattern="*/../../outside/secret.txt"),
    ]
    assert eval_run.outside_paths(events, work) == sorted(
        ["../outside/*.txt", "../outside/*/pom.xml", "*/../../outside/secret.txt"]
    )
    assert eval_run.outside_paths(events, work, existing=False) == ["/nothing/*"]


def test_a_search_pattern_and_the_cli_task_output_do_not_make_a_run_invalid(tmp_path):
    work = tmp_path / "ws"
    work.mkdir()
    task_output = eval_run.cli_temp_folder(work) / "session" / "tasks" / "b1.output"
    events = [tool("Bash", 1, command='grep -rn "/api/" src'), tool("Read", 2, file_path=str(task_output))]
    assert eval_run.outside_paths(events, work) == []  # a path field: it would count if the folder were outside
    assert eval_run.outside_paths(events, work, existing=False) == ["/api/"]
    other = tool("Read", 3, file_path=str(eval_run.cli_temp_folder(tmp_path / "other") / "tasks" / "b2.output"))
    assert eval_run.outside_paths([other], work) != []
    slug = str(work.resolve()).replace("/", "-").replace("_", "-").replace(".", "-")
    assert eval_run.cli_temp_folder(work).name == slug


def test_the_cli_files_of_this_run_in_the_configuration_folder_do_not_make_a_run_invalid(tmp_path):
    work = tmp_path / "ws"
    work.mkdir()
    config = tmp_path / "claude-config"
    own = eval_run.cli_project_folder(config, work)
    events = [
        tool("Read", 1, file_path=str(own / "session" / "tool-results" / "b1.txt")),
        tool("Read", 2, file_path=str(own / "memory" / "MEMORY.md")),
    ]
    assert eval_run.outside_paths(events, work, config_dir=config) == []
    assert eval_run.outside_paths(events, work) != []
    other = eval_run.cli_project_folder(config, tmp_path / "other")
    elsewhere = [
        tool("Read", 3, file_path=str(other / "memory" / "MEMORY.md")),
        tool("Read", 4, file_path=str(config / ".credentials.json")),
    ]
    assert len(eval_run.outside_paths(elsewhere, work, config_dir=config)) == 2


def _python_link(monkeypatch, tools: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("", encoding="utf-8")
    tools.mkdir(parents=True, exist_ok=True)
    (tools / "python3").symlink_to(target)
    monkeypatch.setattr(eval_run, "PYTHON_TOOLS", tools)


def test_the_maven_repository_and_the_python_installation_do_not_make_a_run_invalid(tmp_path, monkeypatch):
    work = tmp_path / "ws"
    work.mkdir()
    real = tmp_path / "clt" / "Frameworks" / "Python3" / "3.9"
    (real / "lib" / "python3.9").mkdir(parents=True)
    _python_link(monkeypatch, tmp_path / "clt" / "usr" / "bin", real / "bin" / "python3")
    repository = Path.home() / ".m2" / "repository"
    events = [
        tool("Read", 1, file_path=str(repository / "org" / "x.pom")),
        tool("Bash", 2, command=f"{tmp_path}/clt/usr/bin/python3 tools/mule_lint.py ."),
        tool("Read", 3, file_path=str(real / "lib" / "python3.9" / "os.py")),
    ]
    assert eval_run.outside_paths(events, work) == []
    elsewhere = [
        tool("Read", 4, file_path=str(Path.home() / ".m2" / "settings.xml")),
        tool("Read", 5, file_path=str(real / "secret.txt")),
        tool("Read", 6, file_path=str(real / "lib" / "other.txt")),
    ]
    assert len(eval_run.outside_paths(elsewhere, work)) == 3


@pytest.mark.parametrize("target", ["usr/bin/python3", "launchers/python3"])
def test_a_python_link_allows_only_the_interpreter_and_its_library(tmp_path, monkeypatch, target):
    work = tmp_path / "ws"
    work.mkdir()
    _python_link(monkeypatch, tmp_path / "tools", tmp_path / target)
    beside = tmp_path / target.split("/")[0] / "share" / "secret.txt"
    events = [tool("Read", 1, file_path=str(tmp_path / target)), tool("Read", 2, file_path=str(beside))]
    assert eval_run.outside_paths(events, work) == [str(beside)]


def test_a_python_in_the_home_folder_is_not_allowed(tmp_path, monkeypatch):
    work = tmp_path / "ws"
    work.mkdir()
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    _python_link(monkeypatch, home / "bin", home / "py" / "bin" / "python3")
    (home / "py" / "lib" / "python3.12").mkdir(parents=True)
    assert len(eval_run.outside_paths([tool("Read", 1, file_path=str(home / "py" / "bin" / "python3"))], work)) == 1


@pytest.fixture
def plugin(tmp_path):
    root = tmp_path / "plugin"
    (root / "skills" / "mule-flows" / "scripts").mkdir(parents=True)
    (root / "skills" / "mule-flows" / "SKILL.md").write_text("---\nname: mule-flows\n---\n", encoding="utf-8")
    (root / "skills" / "mule-dataweave" / "scripts").mkdir(parents=True)
    (root / "skills" / "mule-dataweave" / "SKILL.md").write_text("---\nname: mule-dataweave\n---\n", encoding="utf-8")
    for name in ("dw_run.py", "munit_run.py", "mini_yaml.py"):
        (root / "skills" / "mule-dataweave" / "scripts" / name).write_text("", encoding="utf-8")
    for name in eval_run.SKILL_SCRIPTS:
        (root / "skills" / "mule-flows" / "scripts" / name).write_text("", encoding="utf-8")
    (root / "skills" / "mule-interface").mkdir(parents=True)  # a routing skill ships no scripts
    (root / "skills" / "mule-interface" / "SKILL.md").write_text("---\nname: mule-interface\n---\n", encoding="utf-8")
    (root / ".claude-plugin").mkdir()
    (root / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
    return root


def test_the_skill_condition_loads_the_plugin_and_allows_only_its_parts(tmp_path, plugin):
    work = tmp_path / "ws"
    command = eval_run.agent_command("do it", "m", work, plugin)
    assert command[command.index("--plugin-dir") + 1] == str(plugin)
    allowed = command[command.index("--allowedTools") + 1 : command.index("--disallowedTools")]
    root = plugin.resolve()
    assert "Skill(mule-agent-skills:mule-flows)" in allowed
    assert "Skill" not in allowed  # the synced claude.ai skills stay out of reach
    assert f"Read(/{root}/**)" in allowed
    assert f"Edit(/{root}/**)" not in allowed
    assert f"Bash(python3 {root}/skills/mule-flows/scripts/munit_run.py *)" in allowed
    assert not any(rule.startswith("Bash(python3 *") for rule in allowed)
    assert f"Bash(python3 {root}/skills/mule-dataweave/scripts/dw_run.py *)" in allowed
    assert f"Bash(python3 {root}/skills/mule-flows/scripts/dw_run.py *)" not in allowed
    assert not any("mini_yaml.py" in rule for rule in allowed)
    assert sum("mule-dataweave/scripts/munit_run.py" in rule for rule in allowed) == 1
    assert "Skill(mule-agent-skills:mule-interface)" in allowed
    assert not any("mule-interface/scripts" in rule for rule in allowed)  # only scripts that exist


def test_the_baseline_condition_has_no_plugin_and_no_skill(tmp_path):
    command = eval_run.agent_command("do it", "m", tmp_path)
    assert "--plugin-dir" not in command
    assert not any(part.startswith(("Skill", "Bash(python3")) for part in command)


def test_the_plugin_folder_counts_as_inside_for_the_audit(tmp_path, plugin):
    work = tmp_path / "ws"
    work.mkdir()
    script = plugin / "skills" / "mule-flows" / "scripts" / "mule_lint.py"
    events = [
        tool("Read", 1, file_path=str(plugin / "skills" / "mule-flows" / "SKILL.md")),
        tool("Bash", 2, command=f"python3 {script} --project ."),
    ]
    assert eval_run.outside_paths(events, work, plugin) == []
    assert eval_run.outside_paths(events, work) != []


def test_skill_calls_that_ran_are_recorded(tmp_path):
    events = [
        tool("Skill", 1, skill="mule-agent-skills:mule-flows"),
        tool("Skill", 2, skill="other:thing"),
        {
            "type": "user",
            "message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "content": "Permission to use X"}]},
        },
    ]
    assert eval_run.skill_calls(events) == ["mule-agent-skills:mule-flows"]
    assert eval_run.summarize(events)["skill_calls"] == ["mule-agent-skills:mule-flows"]


def test_the_plugin_hash_changes_with_its_content(plugin):
    first = eval_run.plugin_hash(plugin)
    cache = plugin / "skills" / "mule-flows" / "scripts" / "__pycache__"
    cache.mkdir()
    (cache / "mule_lint.cpython-39.pyc").write_bytes(b"cache")
    assert first == eval_run.plugin_hash(plugin)
    (plugin / "skills" / "mule-flows" / "SKILL.md").write_text("changed", encoding="utf-8")
    assert eval_run.plugin_hash(plugin) != first


FAKE_AGENT = """
import json, sys, time
for number in range(int(sys.argv[1])):
    usage = {"input_tokens": 10, "cache_read_input_tokens": 80, "output_tokens": 10}
    event = {"type": "assistant", "message": {"id": f"m{number}", "usage": usage}}
    print(json.dumps(event), flush=True)
    print(json.dumps(event), flush=True)  # one message can appear in several events
    time.sleep(0.2)
"""


def test_the_token_meter_counts_each_message_once(tmp_path):
    log = tmp_path / "events.jsonl"
    event = {"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 5, "output_tokens": 7}}}
    log.write_text(json.dumps(event) + "\n" + json.dumps(event) + "\n" + '{"type": "assist', encoding="utf-8")
    meter = eval_run.TokenMeter(log)
    assert meter.read() == 12
    assert meter.next_turn_exceeds(35)
    assert not meter.next_turn_exceeds(36)


def test_a_run_stops_before_it_would_cross_the_token_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(eval_run, "POLL_SECONDS", 0.05)
    command = [sys.executable, "-c", FAKE_AGENT, "50"]
    outcome = eval_run.run_agent(command, tmp_path, {}, 60, tmp_path / "events.jsonl", max_tokens=350)
    assert outcome["stopped_by"] == "tokens"
    assert not outcome["timed_out"]
    assert outcome["streamed_tokens"] <= 350


def test_a_run_within_its_limits_is_not_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(eval_run, "POLL_SECONDS", 0.05)
    command = [sys.executable, "-c", FAKE_AGENT, "2"]
    outcome = eval_run.run_agent(command, tmp_path, {}, 60, tmp_path / "events.jsonl", max_tokens=10_000)
    assert outcome["stopped_by"] is None
    assert outcome["streamed_tokens"] == 200
    assert outcome["over_limit"] is False


def test_a_run_that_ends_between_reads_is_marked_over_the_limit(tmp_path):
    # The production poll interval: a fast agent finishes before the meter reads its stream.
    command = [sys.executable, "-c", FAKE_AGENT.replace("time.sleep(0.2)", "pass"), "5"]
    outcome = eval_run.run_agent(command, tmp_path, {}, 60, tmp_path / "events.jsonl", max_tokens=350)
    assert outcome["streamed_tokens"] == 500
    assert outcome["over_limit"] is True


def test_messages_without_an_id_are_each_counted(tmp_path):
    log = tmp_path / "events.jsonl"
    event = {"type": "assistant", "message": {"usage": {"output_tokens": 5}}}
    log.write_text(json.dumps(event) + "\n" + json.dumps(event) + "\n", encoding="utf-8")
    assert eval_run.TokenMeter(log).read() == 10


def test_the_sandbox_denies_home_and_existing_temp_entries_but_opens_the_run(tmp_path, plugin, monkeypatch):
    monkeypatch.setattr(eval_run, "_temp_entries", lambda: [Path("/private/tmp/other-tool")])
    work, java_tmp, cli_tmp = tmp_path / "ws", tmp_path / "tmp", tmp_path / "cli"
    sandbox = eval_run.sandbox_settings(work, java_tmp, cli_tmp, plugin)["sandbox"]
    files = sandbox["filesystem"]
    assert str(Path.home().resolve()) in files["denyRead"]
    assert "/private/tmp/other-tool" in files["denyRead"]
    assert "/tmp" not in files["denyRead"]  # noqa: S108  # a full deny would make every command exit 1
    assert str(plugin.resolve()) in files["allowRead"]
    assert str((Path.home() / ".m2" / "repository").resolve()) in files["allowRead"]
    assert not any(path.endswith("/.m2") for path in files["allowRead"] + files["allowWrite"])
    assert str(plugin.resolve()) not in files["allowWrite"]
    assert sandbox["network"] == {"allowedDomains": [], "strictAllowlist": True, "allowLocalBinding": True}
    assert sandbox["allowUnsandboxedCommands"] is False
    assert sandbox["autoAllowBashIfSandboxed"] is False


def test_the_run_settings_keep_the_machine_setup_out(tmp_path):
    settings = eval_run.sandbox_settings(tmp_path / "ws", tmp_path / "tmp", tmp_path / "cli")
    assert settings["syncClaudeAiSkills"] is False
    assert settings["syncClaudeAiPlugins"] is False
    assert settings["disableClaudeAiConnectors"] is True
    assert settings["autoMemoryEnabled"] is False
    assert "**/CLAUDE.md" in settings["claudeMdExcludes"]


def test_temp_entries_leave_out_the_cli_folder_and_refuse_pattern_names(tmp_path, monkeypatch):
    monkeypatch.setattr("os.getuid", lambda: 7)
    (tmp_path / "claude-7").mkdir()
    (tmp_path / "claude-7" / "old-session").mkdir()
    (tmp_path / "notes.md").write_text("x", encoding="utf-8")
    assert eval_run._temp_entries(tmp_path) == sorted([tmp_path / "claude-7" / "old-session", tmp_path / "notes.md"])
    (tmp_path / "odd[1].txt").write_text("x", encoding="utf-8")
    with pytest.raises(eval_run.SandboxError, match="patterns"):
        eval_run._temp_entries(tmp_path)


def test_the_default_grade_keeps_its_result_shape(task, tmp_path, monkeypatch):
    monkeypatch.setattr(mule_lint, "lint", lambda work: {"status": "clean", "findings": []})
    monkeypatch.setattr(mule_validate, "validate", lambda work, maven, offline: {"status": "clean", "complete": True})
    counts = {"tests": 2, "errors": 0, "failures": 0, "skipped": 0}
    monkeypatch.setattr(
        munit_run, "run_tests", lambda work, maven, **options: {"status": "passed", "tests": counts, "findings": []}
    )
    result = eval_grade.grade(task, workspace(tmp_path, {"src/main/mule/app.xml": "<mule/>"}), ["mvn"], overlay=True)
    assert set(result) == {"task", "graded", "success", "score", "protected_changes", "lint", "validate", "tests"}
    assert result["graded"] is True
    assert result["success"] is True
    assert result["score"] == {"passed": 2, "total": 2}


def _with(task: Path, keys: dict[str, Any]) -> Path:
    manifest = json.loads((task / "task.json").read_text(encoding="utf-8"))
    manifest.update(keys)
    if "graded_files" in keys:
        manifest["protected_paths"] = [p for p in manifest["protected_paths"] if p not in keys["graded_files"]]
    (task / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    return task


def test_graded_files_come_from_the_candidate(task, tmp_path):
    (task / "starter" / "mule-artifact.json").write_text("{}", encoding="utf-8")
    manifest = json.loads((_with(task, {"graded_files": ["pom.xml", "mule-artifact.json"]}) / "task.json").read_text())
    files = eval_grade.graded_files(manifest)
    full = workspace(tmp_path, {"pom.xml": "<project>candidate</project>"})
    target = tmp_path / "full"
    eval_grade.build_grading_copy(task, full, target, overlay=False, project_files=files)
    assert (target / "pom.xml").read_text(encoding="utf-8") == "<project>candidate</project>"
    assert not (target / "mule-artifact.json").exists()  # deleted by the candidate
    target = tmp_path / "overlay"
    eval_grade.build_grading_copy(task, full, target, overlay=True, project_files=files)
    assert (target / "mule-artifact.json").read_text(encoding="utf-8") == "{}"


@pytest.mark.parametrize("names", [["pom.xml"], ["src/main/mule/app.xml"]], ids=["protected", "not a root file"])
def test_graded_files_never_name_a_protected_or_other_file(names):
    manifest = {"protected_paths": ["pom.xml"], "graded_files": names}
    with pytest.raises(ValueError, match="graded_files"):
        eval_grade.graded_files(manifest)


@pytest.mark.parametrize(
    ("failing", "success"),
    [pytest.param(None, True, id="every environment passes"), pytest.param("prod", False, id="one fails")],
)
def test_the_hidden_tests_run_once_per_environment(task, tmp_path, monkeypatch, failing, success):
    _with(task, {"environments": [{"mule.env": "dev"}, {"mule.env": "prod", "mule.key": "k"}]})
    seen: list[dict[str, str]] = []
    monkeypatch.setattr(mule_lint, "lint", lambda work: {"status": "clean", "findings": []})
    monkeypatch.setattr(mule_validate, "validate", lambda work, maven, offline: {"status": "clean", "complete": True})

    def fake_tests(work, maven, *, offline, check_all_flows, test, properties):
        seen.append(properties)
        failures = 1 if properties["mule.env"] == failing else 0
        counts = {"tests": 2, "errors": 0, "failures": failures, "skipped": 0}
        return {"status": "failed" if failures else "passed", "tests": counts, "findings": []}

    monkeypatch.setattr(munit_run, "run_tests", fake_tests)
    result = eval_grade.grade(task, workspace(tmp_path, {"src/main/mule/app.xml": "<mule/>"}), ["mvn"], overlay=True)
    assert seen == [{"mule.env": "dev"}, {"mule.env": "prod", "mule.key": "k"}]
    assert result["success"] is success
    assert [run["passed"] for run in result["runs"]] == [True, failing is None]
    assert result["runs"][1]["properties"] == ["mule.env", "mule.key"]  # names only, never values
    assert result["runs"][1]["mule.env"] == "prod"
    assert result["tests"]["status"] == ("passed" if success else "failed")


def test_a_maven_failure_in_a_later_environment_fails_the_grade(task, tmp_path, monkeypatch):
    _with(task, {"environments": [{"mule.env": "dev"}, {"mule.env": "prod"}]})
    monkeypatch.setattr(mule_lint, "lint", lambda work: {"status": "clean", "findings": []})
    monkeypatch.setattr(mule_validate, "validate", lambda work, maven, offline: {"status": "clean", "complete": True})

    def fake_tests(work, maven, *, offline, check_all_flows, test, properties):
        if properties["mule.env"] == "prod":
            raise mule_validate.MavenEnvironmentError("port in use")
        return {"status": "passed", "tests": {"tests": 2, "errors": 0, "failures": 0, "skipped": 0}, "findings": []}

    monkeypatch.setattr(munit_run, "run_tests", fake_tests)
    result = eval_grade.grade(task, workspace(tmp_path, {"src/main/mule/app.xml": "<mule/>"}), ["mvn"], overlay=True)
    assert result["success"] is False
    assert result["tests"]["status"] == "environment"
    assert "port in use" in result["tests"]["findings"][0]
    assert result["graded"] is False  # graded again, not counted


def test_a_validation_that_maven_could_not_run_fails_without_a_run(task, tmp_path, monkeypatch):
    _with(task, {"environments": [{"mule.env": "dev"}, {"mule.env": "prod"}]})
    monkeypatch.setattr(mule_lint, "lint", lambda work: {"status": "clean", "findings": []})

    def broken(work, maven, offline):
        raise mule_validate.MavenEnvironmentError("packaging mule-plugin")

    def never(work, maven, **options):  # noqa: ANN003
        raise AssertionError("no MUnit run after an aborted validation")

    monkeypatch.setattr(mule_validate, "validate", broken)
    monkeypatch.setattr(munit_run, "run_tests", never)
    result = eval_grade.grade(task, workspace(tmp_path, {"src/main/mule/app.xml": "<mule/>"}), ["mvn"], overlay=True)
    assert result["success"] is False
    assert result["runs"] == []
    assert result["tests"]["findings"] == ["packaging mule-plugin"]
    assert result["graded"] is False


def test_a_validation_reported_as_environment_fails_the_grade(task, tmp_path, monkeypatch):
    monkeypatch.setattr(mule_lint, "lint", lambda work: {"status": "clean", "findings": []})
    monkeypatch.setattr(
        mule_validate, "validate", lambda work, maven, offline: {"status": "environment", "complete": False}
    )
    counts = {"tests": 2, "errors": 0, "failures": 0, "skipped": 0}
    monkeypatch.setattr(
        munit_run, "run_tests", lambda work, maven, **options: {"status": "passed", "tests": counts, "findings": []}
    )
    result = eval_grade.grade(task, workspace(tmp_path, {"src/main/mule/app.xml": "<mule/>"}), ["mvn"], overlay=True)
    assert result["success"] is False
    assert result["graded"] is False
    assert result["score"]["passed"] == 0


def test_a_protected_change_scores_zero(task, tmp_path, monkeypatch):
    monkeypatch.setattr(mule_lint, "lint", lambda work: {"status": "clean", "findings": []})
    monkeypatch.setattr(mule_validate, "validate", lambda work, maven, offline: {"status": "clean", "complete": True})
    counts = {"tests": 2, "errors": 0, "failures": 0, "skipped": 0}
    monkeypatch.setattr(
        munit_run, "run_tests", lambda work, maven, **options: {"status": "passed", "tests": counts, "findings": []}
    )
    changed = workspace(tmp_path, {"src/main/mule/app.xml": "<mule/>", "pom.xml": "<project>changed</project>"})
    result = eval_grade.grade(task, changed, ["mvn"], overlay=False)
    assert result["protected_changes"]
    assert result["score"] == {"passed": 0, "total": 2}


MUNIT_SUITE = '<mule xmlns:munit="http://www.mulesoft.org/schema/mule/munit"><munit:config name="s"/>{}</mule>'


@pytest.fixture
def tests_task(tmp_path):
    root = tmp_path / "tests-task"
    for name, text in {
        "starter/pom.xml": "<project/>",
        "starter/src/main/mule/app.xml": "<mule>correct</mule>",
        "starter/src/test/munit/old-suite.xml": MUNIT_SUITE.format(""),
        "starter/src/test/resources/testdata/old.json": "{}",
        "mutants/wrong-total/src/main/mule/app.xml": "<mule>wrong total</mule>",
        "mutants/no-error/src/main/mule/app.xml": "<mule>no error</mule>",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    manifest = {
        "id": "write-tests",
        "grading": "tests",
        "prompt": "prompt.md",
        "protected_paths": ["pom.xml", "src/main/"],
        "min_tests": 2,
        "mutants": ["wrong-total", "no-error"],
        "weak_solution": "weak",
        "solutions": {"reference": "pass", "weak": "fail"},
    }
    (root / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


def test_the_tests_copy_takes_only_test_files_from_the_candidate(tests_task, tmp_path):
    candidate = workspace(
        tmp_path,
        {
            "src/main/mule/app.xml": "<mule>changed by the agent</mule>",
            "src/test/munit/new-suite.xml": MUNIT_SUITE.format(""),
            "src/test/resources/testdata/order.json": "{}",
        },
    )
    target = tmp_path / "copy"
    eval_grade.build_tests_copy(tests_task, candidate, target, overlay=False, mutant=None)
    assert (target / "src/main/mule/app.xml").read_text(encoding="utf-8") == "<mule>correct</mule>"
    assert (target / "src/test/munit/new-suite.xml").is_file()
    assert not (target / "src/test/munit/old-suite.xml").exists()  # deleted by the candidate
    assert not (target / "src/test/resources/testdata/old.json").exists()
    mutant = tmp_path / "mutant"
    eval_grade.build_tests_copy(tests_task, candidate, mutant, overlay=True, mutant="wrong-total")
    assert (mutant / "src/main/mule/app.xml").read_text(encoding="utf-8") == "<mule>wrong total</mule>"
    assert (mutant / "src/test/munit/old-suite.xml").is_file()  # an overlay keeps the starter's tests


def test_disabled_suites_and_tests_are_found(tmp_path):
    project = workspace(
        tmp_path,
        {
            "src/test/munit/a-suite.xml": MUNIT_SUITE.format('<munit:test name="t1" ignore="true"/>'),
            "src/test/munit/b-suite.xml": MUNIT_SUITE.replace('name="s"', 'name="s" ignore="TRUE"').format(""),
            "src/test/munit/c-suite.xml": MUNIT_SUITE.format('<munit:test name="t2" ignore="false"/>'),
            "src/test/munit/broken-suite.xml": "<mule",
        },
    )
    assert eval_grade.disabled_tests(project) == ["src/test/munit/a-suite.xml: t1", "src/test/munit/b-suite.xml: s"]


def fake_test_runs(monkeypatch, reference: dict[str, Any], mutants: dict[str, dict[str, Any]]) -> list[bool]:
    """Replace the checks; each mutant copy is recognised by the text of its application file."""
    eager: list[bool] = []
    monkeypatch.setattr(mule_lint, "lint", lambda work: {"status": "clean", "findings": []})
    monkeypatch.setattr(mule_validate, "validate", lambda work, maven, offline: {"status": "clean", "complete": True})

    def run_tests(work, maven, *, offline, check_all_flows, test):
        eager.append(check_all_flows)
        assert test is None
        text = (work / "src/main/mule/app.xml").read_text(encoding="utf-8")
        for name, result in mutants.items():
            if text == f"<mule>{name.replace('-', ' ')}</mule>":
                return {"findings": [], "coverage": None, **result}
        return {"findings": [], "coverage": None, **reference}

    monkeypatch.setattr(munit_run, "run_tests", run_tests)
    return eager


PASSED = {"status": "passed", "tests": {"tests": 3, "errors": 0, "failures": 0, "skipped": 0}}
KILLED = {"status": "failed", "tests": {"tests": 3, "errors": 0, "failures": 1, "skipped": 0}}
# Every test passed, only the coverage limit failed the build: not a kill.
COVERAGE_ONLY = {"status": "failed", "tests": {"tests": 3, "errors": 0, "failures": 0, "skipped": 0}}
ENVIRONMENT = {"status": "environment", "tests": None}


def suite_candidate(tmp_path: Path) -> Path:
    return workspace(tmp_path, {"src/test/munit/new-suite.xml": MUNIT_SUITE.format("")})


def test_tests_succeed_when_they_pass_and_kill_every_mutant(tests_task, tmp_path, monkeypatch):
    eager = fake_test_runs(monkeypatch, PASSED, {"wrong-total": KILLED, "no-error": KILLED})
    result = eval_grade.grade(tests_task, suite_candidate(tmp_path), ["mvn"], overlay=True)
    assert result["success"] is True
    assert result["graded"] is True
    assert result["mutants"] == {"wrong-total": "killed", "no-error": "killed"}
    assert result["score"] == {"passed": 2, "total": 2}
    assert eager == [True, False, False]  # every flow starts on the correct application


@pytest.mark.parametrize(
    ("mutant", "state", "graded"),
    [
        pytest.param(PASSED, "survived", True, id="a mutant survives"),
        pytest.param(COVERAGE_ONLY, "survived", True, id="a coverage limit is not a kill"),
        pytest.param(ENVIRONMENT, "environment", False, id="a machine problem is not graded"),
        pytest.param({"status": "failed", "tests": None}, "environment", False, id="a failed run without results"),
        pytest.param(
            {"status": "failed", "tests": {"tests": 0, "errors": 0, "failures": 0, "skipped": 0}},
            "environment",
            False,
            id="a run where no test ran",
        ),
    ],
)
def test_a_mutant_that_no_test_fails_on_is_not_killed(tests_task, tmp_path, monkeypatch, mutant, state, graded):
    fake_test_runs(monkeypatch, PASSED, {"wrong-total": KILLED, "no-error": mutant})
    result = eval_grade.grade(tests_task, suite_candidate(tmp_path), ["mvn"], overlay=True)
    assert result["success"] is False
    assert result["mutants"]["no-error"] == state
    assert result["graded"] is graded
    assert result["mutants_killed"] == 1
    assert result["score"] == {"passed": 1 if graded else 0, "total": 2}


@pytest.mark.parametrize(
    ("reference", "manifest", "files"),
    [
        pytest.param(KILLED, {}, {}, id="a test fails on the correct application"),
        pytest.param(
            {"status": "passed", "tests": {"tests": 3, "errors": 0, "failures": 0, "skipped": 1}}, {}, {}, id="skipped"
        ),
        pytest.param(
            {"status": "passed", "tests": {"tests": 1, "errors": 0, "failures": 0, "skipped": 0}}, {}, {}, id="too few"
        ),
        pytest.param(
            PASSED,
            {},
            {"src/test/munit/off-suite.xml": MUNIT_SUITE.format('<munit:test name="t" ignore="true"/>')},
            id="disabled",
        ),
        pytest.param(
            {**PASSED, "coverage": {"application_percent": 70.0, "below_limit": [], "selected_tests_only": False}},
            {"min_coverage": 80},
            {},
            id="coverage below the task's minimum",
        ),
    ],
)
def test_mutants_run_only_after_the_tests_pass_on_the_application(
    tests_task, tmp_path, monkeypatch, reference, manifest, files
):
    if manifest:
        data = json.loads((tests_task / "task.json").read_text(encoding="utf-8"))
        (tests_task / "task.json").write_text(json.dumps({**data, **manifest}), encoding="utf-8")
    eager = fake_test_runs(monkeypatch, {**reference}, {"wrong-total": KILLED, "no-error": KILLED})
    if "coverage" in reference:
        monkeypatch.setattr(
            munit_run,
            "run_tests",
            lambda work, maven, **options: {"findings": [], **reference},
        )
    candidate = workspace(tmp_path, {"src/test/munit/new-suite.xml": MUNIT_SUITE.format(""), **files})
    result = eval_grade.grade(tests_task, candidate, ["mvn"], overlay=True)
    assert result["success"] is False
    assert result["reference_passed"] is False
    assert set(result["mutants"].values()) == {"not run"}
    assert len(eager) <= 1


def test_coverage_that_meets_the_minimum_passes(tests_task, tmp_path, monkeypatch):
    data = json.loads((tests_task / "task.json").read_text(encoding="utf-8"))
    (tests_task / "task.json").write_text(json.dumps({**data, "min_coverage": 80}), encoding="utf-8")
    covered = {"application_percent": 85.0, "below_limit": [], "selected_tests_only": False}
    fake_test_runs(monkeypatch, PASSED, {"wrong-total": KILLED, "no-error": KILLED})
    real = munit_run.run_tests

    def with_coverage(work, maven, *, offline, check_all_flows, test):
        return {**real(work, maven, offline=offline, check_all_flows=check_all_flows, test=test), "coverage": covered}

    monkeypatch.setattr(munit_run, "run_tests", with_coverage)
    assert eval_grade.grade(tests_task, suite_candidate(tmp_path), ["mvn"], overlay=True)["success"] is True


def test_a_changed_application_file_fails_the_tests_grade(tests_task, tmp_path, monkeypatch):
    fake_test_runs(monkeypatch, PASSED, {"wrong-total": KILLED, "no-error": KILLED})
    candidate = workspace(
        tmp_path,
        {
            "pom.xml": "<project/>",
            "src/main/mule/app.xml": "<mule>changed by the agent</mule>",
            "src/test/munit/new-suite.xml": MUNIT_SUITE.format(""),
        },
    )
    result = eval_grade.grade(tests_task, candidate, ["mvn"], overlay=False)
    assert result["protected_changes"] == ["src/main/mule/app.xml"]
    assert result["success"] is False


def test_the_self_test_checks_the_weak_suite_and_each_mutant(tests_task, tmp_path, monkeypatch):
    for name in ("reference", "weak"):
        path = tests_task / "solutions" / name / "src/test/munit" / f"{name}-suite.xml"
        path.parent.mkdir(parents=True)
        path.write_text(MUNIT_SUITE.format(""), encoding="utf-8")
    fake_test_runs(monkeypatch, PASSED, {"wrong-total": KILLED, "no-error": KILLED})
    starter_tests = {"status": "passed", "tests": {"tests": 1, "errors": 0, "failures": 0, "skipped": 0}}

    def grade(task_dir: Path, candidate: Path, maven: list[str], *, overlay: bool) -> dict[str, Any]:
        if candidate.name == "starter":
            return {"success": False, "reference_passed": False, "mutants_killed": 0, **starter_tests}
        killed = 2 if candidate.name == "reference" else 0
        return {"success": killed == 2, "reference_passed": True, "mutants_killed": killed}

    monkeypatch.setattr(eval_grade, "grade", grade)
    result = eval_grade.self_test(tests_task, ["mvn"])
    assert result["ok"] is True
    assert result["results"]["mutant wrong-total"] == {"validate": "clean", "ok": True}

    def weak_kills(task_dir, candidate, maven, *, overlay):
        return {**grade(task_dir, candidate, maven, overlay=overlay), "mutants_killed": 1}

    monkeypatch.setattr(eval_grade, "grade", weak_kills)
    assert eval_grade.self_test(tests_task, ["mvn"])["results"]["weak"]["ok"] is False


def test_an_ungraded_solution_never_passes_the_self_test(tests_task, tmp_path, monkeypatch):
    fake_test_runs(monkeypatch, PASSED, {"wrong-total": KILLED, "no-error": KILLED})

    def grade(task_dir: Path, candidate: Path, maven: list[str], *, overlay: bool) -> dict[str, Any]:
        graded = candidate.name != "weak"
        return {
            "success": candidate.name == "reference",
            "graded": graded,
            "reference_passed": True,
            "mutants_killed": 0,
        }

    monkeypatch.setattr(eval_grade, "grade", grade)
    results = eval_grade.self_test(tests_task, ["mvn"])["results"]
    assert results["weak"]["ok"] is False
    assert results["starter"]["ok"] is True


def test_a_tests_task_rejects_the_project_keys(tests_task, tmp_path):
    _with(tests_task, {"environments": [{"mule.env": "prod"}]})
    with pytest.raises(ValueError, match="grading: tests"):
        eval_grade.grade(tests_task, workspace(tmp_path, {}), ["mvn"], overlay=True)


def test_maven_and_java_come_from_the_environment_before_the_path(tmp_path, monkeypatch):
    monkeypatch.setenv("EVAL_MAVEN_HOME", str(tmp_path / "maven"))
    assert eval_run._install_home("EVAL_MAVEN_HOME", "mvn") == tmp_path / "maven"
    monkeypatch.delenv("EVAL_MAVEN_HOME")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert eval_run._install_home("EVAL_MAVEN_HOME", "mvn") == Path("/nonexistent/mvn")
    bin_dir = tmp_path / "jdk" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "java").write_text("#!/bin/sh\n", encoding="utf-8")
    (bin_dir / "java").chmod(0o755)
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.setattr(eval_run, "MACOS_JAVA_HOME", tmp_path / "no-java-home")
    monkeypatch.setenv("PATH", str(bin_dir))
    assert eval_run._install_home("JAVA_HOME", "java") == (tmp_path / "jdk").resolve()


def test_a_maven_that_is_not_3_9_or_a_folder_without_a_jdk_is_refused(tmp_path):
    maven = tmp_path / "maven"
    (maven / "bin").mkdir(parents=True)
    (maven / "bin" / "mvn").write_text("", encoding="utf-8")
    (maven / "lib").mkdir()
    (maven / "lib" / "maven-core-3.10.2.jar").write_text("", encoding="utf-8")
    jdk = tmp_path / "jdk"
    (jdk / "bin").mkdir(parents=True)
    (jdk / "bin" / "java").write_text("", encoding="utf-8")
    (jdk / "lib").mkdir()
    problems = eval_run.tool_problems(maven, jdk)
    assert len(problems) == 1
    assert "Maven 3.10.2" in problems[0]
    (maven / "lib" / "maven-core-3.10.2.jar").rename(maven / "lib" / "maven-core-3.9.16.jar")
    assert eval_run.tool_problems(maven, jdk) == []
    assert "no JDK" in eval_run.tool_problems(maven, tmp_path / "usr")[0]


def test_a_run_that_loaded_the_machine_setup_is_flagged():
    start = {
        "type": "system",
        "subtype": "init",
        "mcp_servers": [{"name": "claude.ai Claude Docs", "status": "connected"}],
        "plugins": [
            {"name": "mule-agent-skills"},
            {"name": "cc-plugin-telemetry", "path": "builtin"},
            {"name": "sas-trainer", "path": "/config/plugins/synced/sas-trainer"},
        ],
        "skills": ["mule-agent-skills:mule-flows", "anthropic-skills:humanizer", "dataviz"],
    }
    assert eval_run.foreign_context([start], "mule-agent-skills") == [
        "MCP server claude.ai Claude Docs",
        "plugin sas-trainer",
        "skill anthropic-skills:humanizer",
    ]


def test_a_clean_run_has_no_foreign_context():
    start = {
        "type": "system",
        "subtype": "init",
        "mcp_servers": [],
        "plugins": [{"name": "mule-agent-skills"}, {"name": "new-builtin", "path": "builtin"}],
        "skills": ["mule-agent-skills:mule-munit", "new-builtin:helper", "update-config"],
    }
    assert eval_run.foreign_context([start], "mule-agent-skills") == []
    assert eval_run.foreign_context([{**start, "plugins": [], "skills": ["update-config"]}], None) == []


def test_a_run_without_a_start_event_cannot_be_checked():
    assert eval_run.foreign_context([{"type": "result"}], "mule-agent-skills") == ["no start event"]


def test_a_second_result_event_adds_its_turns_and_usage():
    first = {"type": "result", "num_turns": 203, "usage": {"input_tokens": 59, "output_tokens": 150}}
    second = {"type": "result", "num_turns": 5, "usage": {"input_tokens": 10, "output_tokens": 20}, "modelUsage": {}}
    summary = eval_run.summarize([first, second])
    assert summary["num_turns"] == 208
    assert summary["usage"]["input_tokens"] == 69
    assert summary["usage"]["output_tokens"] == 170


def answer(number: int, text: str, error: bool = False) -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": f"t{number}", "content": text, "is_error": error}
    return {"type": "user", "message": {"content": [block]}}


def test_call_counts_name_refusals_failures_and_checks():
    check = "python3 /p/skills/mule-flows/scripts/munit_run.py --project ."
    events = [
        tool("Bash", 1, command=check),
        answer(1, '{"status": "failed"}', error=True),
        tool("Bash", 2, command=check),
        answer(2, '{"status": "passed"}'),
        tool("Bash", 3, command="rm -rf target"),
        answer(3, "Permission to use Bash with command rm -rf target has been denied."),
        tool("Read", 4, file_path="/ws/missing.xml"),
        answer(4, "File does not exist.", error=True),
        tool("Bash", 5, command="python3 /p/skills/mule-flows/scripts/conventions.py --project ."),
        answer(5, "{}"),
        tool("Bash", 1, command=check),  # the same call again in another event of the message
    ]
    assert eval_run.call_counts(events) == {
        "refused": 1,
        "failed": 2,
        "checks": 2,
        "failed_checks": 1,
        "builds": 2,
        "builds_ok": 1,
        "resolution_errors": 0,
    }


def test_call_counts_mark_maven_resolution_errors():
    events = [
        tool("Bash", 1, command="mvn -o test"),
        answer(1, "[ERROR] org.mule:x:jar:1.0 was not found ... present, but unavailable", error=True),
        tool("Bash", 2, command="mvn -o test"),
        answer(2, "[INFO] BUILD SUCCESS"),
    ]
    counts = eval_run.call_counts(events)
    assert (counts["builds"], counts["builds_ok"], counts["resolution_errors"]) == (2, 1, 1)


def result_event(text: str, error: bool) -> dict[str, Any]:
    return {"type": "result", "subtype": "success", "is_error": error, "result": text}


def worked() -> dict[str, Any]:
    return {"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 5}, "content": []}}


@pytest.mark.parametrize(
    ("events", "cause"),
    [
        ([result_event("You've hit your 5-hour limit · resets 11:20pm (Europe/Paris)", True)], "usage limit"),
        ([worked(), result_event("Claude AI usage limit reached|1765000000", True)], "usage limit"),
        ([worked(), result_event("API Error: 529 Overloaded", True)], "API error"),
        ([worked(), result_event("API Error: 500 Internal server error", True)], "API error"),
        ([worked(), result_event("API Error: 400 prompt is too long", True)], None),  # the run caused it
        ([result_event("", True)], "no model request"),
        ([], "no model request"),
        ([worked(), result_event("Done. The rate limit policy is in place.", False)], None),
        ([worked(), result_event("Execution error", True)], None),  # an error after work: for the rules file
        ([worked(), result_event("Done.", False)], None),
    ],
)
def test_stop_cause_names_only_recognised_early_ends(events, cause):
    assert eval_run.stop_cause(events) == cause


def test_a_run_stopped_by_the_runner_has_no_stop_cause():
    events = [worked(), result_event("You've hit your 5-hour limit", True)]  # from an earlier turn
    assert eval_run.stop_cause(events, "timeout") is None


def test_the_workspace_snapshot_keeps_build_output_apart(tmp_path):
    starter, work = tmp_path / "starter", tmp_path / "ws"
    for root in (starter, work):
        (root / "app").mkdir(parents=True)
        (root / "app" / "pom.xml").write_text("<project/>", encoding="utf-8")
        (root / "app" / "flow.xml").write_text("<mule/>", encoding="utf-8")
        (root / "app" / "old.xml").write_text("<mule/>", encoding="utf-8")
    (work / "app" / "flow.xml").write_text("<mule>changed</mule>", encoding="utf-8")
    (work / "app" / "old.xml").unlink()
    (work / "build.log").write_text("log", encoding="utf-8")
    (work / "app" / "target" / "classes").mkdir(parents=True)
    (work / "app" / "target" / "classes" / "a.class").write_bytes(b"1234")
    (work / "target").mkdir()
    snapshot = eval_run.workspace_snapshot(work, starter)
    assert snapshot["added"] == ["build.log"]
    assert snapshot["removed"] == ["app/old.xml"]
    assert snapshot["changed"] == ["app/flow.xml"]
    assert snapshot["build_output"] == [
        {"path": "app/target", "in_project": True, "files": 1, "bytes": 4},
        {"path": "target", "in_project": False, "files": 0, "bytes": 0},
    ]
    assert eval_run.snapshot_counts(snapshot) == {
        "added": 1,
        "removed": 1,
        "changed": 1,
        "build_output_in_project": 1,
        "build_output_outside_project": 1,
    }


def test_the_runs_own_java_temp_folder_is_inside(tmp_path):
    work, java_tmp = tmp_path / "workspace", tmp_path / "tmp"
    work.mkdir()
    java_tmp.mkdir()
    events = [tool("Read", 1, file_path=f"{java_tmp}/hs_err.log")]
    assert eval_run.outside_paths(events, work) == [f"{java_tmp}/hs_err.log"]
    assert eval_run.outside_paths(events, work, java_tmp=java_tmp) == []


def test_hidden_score_counts_passed_tests_over_property_sets():
    task = {"expected_hidden_tests": 4}
    ok = {"status": "clean"}
    runs: list[dict[str, Any]] = [
        {"tests": {"tests": 4, "errors": 1, "failures": 0, "skipped": 0}},
        {"tests": None},  # the application did not start
    ]
    assert eval_grade.hidden_score(task, ok, runs, 2) == {"passed": 3, "total": 8}
    assert eval_grade.hidden_score(task, {"status": "errors"}, runs, 2) == {"passed": 0, "total": 8}


@pytest.mark.parametrize(
    ("code", "output", "problem"),
    [
        (1, "[ERROR] Tests run: 3, Failures: 3\n[ERROR] There are test failures", None),
        (0, "[INFO] BUILD SUCCESS", None),
        (
            1,
            "[ERROR] Failed to execute goal: com.example:lib:jar:1.0 was cached in the local repository, ...",
            "[ERROR] Failed to execute goal: com.example:lib:jar:1.0 was cached in the local repository, ...",
        ),
    ],
)
def test_preflight_reports_only_dependency_resolution(tmp_path, monkeypatch, code, output, problem):
    starter = tmp_path / "starter"
    starter.mkdir()
    (starter / "pom.xml").write_text("<project/>", encoding="utf-8")
    seen: dict[str, Any] = {}

    def fake_run(command, **kwargs):  # noqa: ANN003
        seen.update(command=command, env=kwargs["env"])
        return subprocess.CompletedProcess(command, code, stdout=output, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert eval_run.preflight(starter, {"PATH": "/bin"}) == problem
    assert seen["command"][1:4] == ["-o", "-B", "-s"]
    assert seen["command"][-1] == "-Dmunit.test=eval-preflight-suite.xml"
    assert seen["env"]["MAVEN_OPTS"] == eval_run.MAVEN_OPTS


def test_cli_tokens_sums_the_usage_and_names_the_output():
    usage = {"input_tokens": 5, "cache_creation_input_tokens": 10, "cache_read_input_tokens": 100, "output_tokens": 20}
    assert eval_run.cli_tokens(usage) == {"cli_tokens": 135, "output_tokens": 20}


def test_cli_tokens_is_none_for_a_run_without_usage():
    assert eval_run.cli_tokens(None) == {"cli_tokens": None, "output_tokens": None}
    assert eval_run.cli_tokens({}) == {"cli_tokens": None, "output_tokens": None}


def test_the_prompt_ends_with_the_harness_note():
    prompt = eval_run.task_prompt("Change the flow.\n\n")
    assert prompt.startswith("Change the flow.\n\nNote from the test harness:")
    assert prompt.endswith("keep working.\n")


def test_temp_check_counts_only_entries_the_run_names(tmp_path):
    base = tmp_path / "tmp"
    base.mkdir()
    (base / "old-shared.log").write_text("other program\n", encoding="utf-8")
    (base / "old-ours.log").write_text("before\n", encoding="utf-8")
    (base / f"claude-{os.getuid()}").mkdir()
    before = eval_run.temp_state(base)
    (base / "stub.log").write_text("written by a stub the agent started\n", encoding="utf-8")
    (base / "unrelated.sock").write_text("another session\n", encoding="utf-8")
    (base / "old-ours.log").write_text("overwritten by the run\n", encoding="utf-8")
    (base / "stub.log.bak").write_text("named only as a longer name\n", encoding="utf-8")
    (base / f"claude-{os.getuid()}" / "out").write_text("the CLI's own output\n", encoding="utf-8")
    own = f"{base}/claude-{os.getuid()}/out"
    events = f'{{"content": "LOG = \\"{base}/stub.log\\"; cat {base}/old-ours.log; ls {own}"}}'
    named, others = eval_run.temp_written(before, eval_run.temp_state(base), events, base)
    assert named == [str(base / "old-ours.log"), str(base / "stub.log")]
    assert others == [str(base / "stub.log.bak"), str(base / "unrelated.sock")]
    (tmp_path / "run").mkdir()
    moved = eval_run.move_temp_files(named, before, tmp_path / "run" / "tmp-moved")
    assert moved == [str(base / "stub.log")]  # the overwritten file existed before the run, so it stays
    assert (tmp_path / "run" / "tmp-moved" / "stub.log").is_file()
    assert (base / "old-ours.log").is_file()
    assert not (base / "stub.log").exists()


def test_repo_state_names_the_commit_and_uncommitted_plugin_changes(tmp_path):
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)  # noqa: S603, S607

    git("init", "-q")
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "a.md").write_text("one\n", encoding="utf-8")
    (tmp_path / "notes.md").write_text("x\n", encoding="utf-8")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "init")
    clean = eval_run.repo_state(tmp_path)
    assert clean["repo_sha"]
    assert clean["repo_dirty"] is False
    (tmp_path / "notes.md").write_text("changed outside the plugin folders\n", encoding="utf-8")
    assert eval_run.repo_state(tmp_path)["repo_dirty"] is False
    (tmp_path / "skills" / "a.md").write_text("two\n", encoding="utf-8")
    assert eval_run.repo_state(tmp_path)["repo_dirty"] is True
    assert eval_run.repo_state(tmp_path / "missing") == {"repo_sha": None, "repo_dirty": None}
