from __future__ import annotations

from pathlib import Path
from typing import Any

import eval_copilot
import eval_run
import pytest

DENIED_RULE = "Permission to run this tool was denied due to the following rules: `shell(curl)`"
DENIED_ASK = "Permission denied because no interactive user response was available. Retry in an interactive session."


def _start(
    skills: list[dict[str, Any]] | None = None, servers: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    return [
        {
            "type": "session.start",
            "data": {"copilotVersion": "1.0.128", "selectedModel": "claude-haiku-5.5", "reasoningEffort": "medium"},
        },
        {
            "type": "session.skills_loaded",
            "data": {
                "skills": skills
                if skills is not None
                else [
                    {"name": "mule-flows", "commandName": "mule-agent-skills:mule-flows", "source": "plugin"},
                    {"name": "pr-stack", "commandName": "pr-stack", "source": "builtin"},
                ]
            },
        },
        {
            "type": "session.mcp_servers_loaded",
            "data": {
                "servers": servers if servers is not None else [{"name": "github-mcp-server", "status": "disabled"}]
            },
        },
    ]


def _call(call_id: str, name: str, arguments: object, text: str, success: bool = True) -> list[dict[str, Any]]:
    return [
        {"type": "assistant.turn_start", "data": {}},
        {
            "type": "assistant.message",
            "data": {
                "messageId": f"m-{call_id}",
                "content": "",
                "outputTokens": 10,
                "toolRequests": [{"toolCallId": call_id, "name": name, "arguments": arguments}],
            },
        },
        {
            "type": "tool.execution_complete",
            "data": {"toolCallId": call_id, "success": success, "result": {"content": text}},
        },
    ]


def _end(exit_code: int = 0) -> list[dict[str, Any]]:
    return [
        {"type": "assistant.message", "data": {"messageId": "m-end", "content": "Done.", "outputTokens": 5}},
        {"type": "result", "exitCode": exit_code},
    ]


REPORT = {
    "totalNanoAiu": 2_197_084_500,
    "modelMetrics": {
        "claude-haiku-5.5": {
            "tokenDetails": {
                "input": {"tokenCount": 42},
                "cache_read": {"tokenCount": 861_127},
                "cache_write": {"tokenCount": 42_575},
                "output": {"tokenCount": 16_067},
            }
        }
    },
}


def test_outside_path_in_a_copilot_shell_call_makes_the_run_invalid(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("x", encoding="utf-8")
    raw = [
        *_start(),
        *_call("c1", "bash", {"command": f"cat {outside}"}, "x\n<shellId: 1 completed with exit code 0>"),
        *_end(),
    ]
    events = eval_copilot.normalize(raw, REPORT)
    assert eval_run.outside_paths(events, workspace) == [str(outside)]


def test_refused_calls_never_ran(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("x", encoding="utf-8")
    raw = [
        *_start(),
        *_call("c1", "bash", {"command": "curl -s https://example.com"}, DENIED_RULE, success=False),
        *_call("c2", "view", {"path": str(outside)}, DENIED_ASK, success=False),
        *_end(),
    ]
    events = eval_copilot.normalize(raw, REPORT)
    assert eval_run.outside_paths(events, workspace) == []
    assert eval_run.call_counts(events)["refused"] == 2


def test_shell_exit_code_decides_an_error_and_a_build():
    raw = [
        *_start(),
        *_call("c1", "bash", {"command": "mvn -B test"}, "BUILD FAILURE\n<shellId: 1 completed with exit code 1>"),
        *_call("c2", "bash", {"command": "mvn -B test"}, "BUILD SUCCESS\n<shellId: 2 completed with exit code 0>"),
        *_end(),
    ]
    counts = eval_run.call_counts(eval_copilot.normalize(raw, REPORT))
    assert (counts["builds"], counts["builds_ok"], counts["failed"]) == (2, 1, 1)


RESOLVED_A = "a.jar could not be resolved\n<shellId: a completed with exit code 1>"


def test_a_background_build_gets_its_exit_from_read_bash():
    def background(call_id: str, shell: str) -> list[dict[str, Any]]:
        arguments = {"command": "mvn -q test", "mode": "async", "shellId": shell}
        return _call(call_id, "bash", arguments, f"<command started in background with shellId: {shell}>")

    raw = [
        *_start(),
        *background("c1", "a"),
        *_call("c2", "read_bash", {"shellId": "a"}, RESOLVED_A),
        *_call("c2b", "read_bash", {"shellId": "a"}, "BUILD FAILURE\n<shellId: a completed with exit code 1>"),
        *background("c3", "b"),
        *_call(
            "c4",
            "bash",
            {"command": "mvn -q verify"},
            "<shellId: b completed with exit code 0>\n<shellId: 7 completed with exit code 1>",
        ),
        *_call("c5", "view", {"path": "log.txt"}, "<shellId: x completed with exit code 1>"),
        *_end(),
    ]
    events = eval_copilot.normalize(raw, REPORT)
    counts = eval_run.call_counts(events)
    assert (counts["builds"], counts["builds_ok"], counts["failed"]) == (3, 1, 2)
    assert counts["resolution_errors"] == 1
    results = [b for e in events if e["type"] == "user" for b in e["message"]["content"]]
    assert [b["content"] for b in results if b["tool_use_id"] == "c1"][-1] == "<shellId: a completed with exit code 1>"


def test_apply_patch_names_each_file(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (tmp_path / "other").mkdir()
    patch = "*** Begin Patch\n*** Add File: pom.xml\n+<project/>\n*** Update File: ../other\n@@\n*** End Patch\n"
    raw = [*_start(), *_call("c1", "apply_patch", patch, "Added 1 file(s), updated 1 file(s)"), *_end()]
    events = eval_copilot.normalize(raw, REPORT)
    blocks = [b for e in events if e["type"] == "assistant" for b in e["message"]["content"]]
    assert [(b["name"], b["input"]) for b in blocks] == [
        ("Edit", {"file_path": "pom.xml"}),
        ("Edit", {"file_path": "../other"}),
    ]
    assert eval_run.outside_paths(events, workspace) == ["../other"]


def test_search_paths_are_checked(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (tmp_path / "other").mkdir()
    raw = [
        *_start(),
        *_call("c1", "rg", {"pattern": "flow", "paths": ["src", str(tmp_path / "other")]}, "No matches"),
        *_call("c2", "glob", {"pattern": "**/*.xml", "paths": "../other"}, "No files"),
        *_call("c3", "grep", {"pattern": "x", "path": "../other/a", "paths": ["src"]}, "No matches"),
        *_end(),
    ]
    events = eval_copilot.normalize(raw, REPORT)
    expected = [str(tmp_path / "other"), "../other", "../other/a"]
    assert sorted(eval_run.outside_paths(events, workspace)) == sorted(expected)


def test_skill_calls_get_the_plugin_name():
    raw = [
        *_start(),
        *_call("c1", "skill", {"skill": "mule-flows"}, 'Skill "mule-flows" loaded successfully.'),
        *_end(),
    ]
    assert eval_run.skill_calls(eval_copilot.normalize(raw, REPORT)) == ["mule-agent-skills:mule-flows"]


def test_foreign_context_lists_personal_skills_and_enabled_mcp_servers():
    skills = [
        {"name": "mule-flows", "commandName": "mule-agent-skills:mule-flows", "source": "plugin"},
        {"name": "pr-stack", "commandName": "pr-stack", "source": "builtin"},
        {"name": "find-skills", "commandName": "find-skills", "source": "inherited"},
    ]
    servers = [{"name": "github-mcp-server", "status": "disabled"}, {"name": "WorkIQ", "status": "connected"}]
    events = eval_copilot.normalize([*_start(skills, servers), *_end()], REPORT)
    assert eval_run.foreign_context(events, "mule-agent-skills") == ["MCP server WorkIQ", "skill inherited:find-skills"]
    clean = eval_copilot.normalize([*_start(), *_end()], REPORT)
    assert eval_run.foreign_context(clean, "mule-agent-skills") == []
    assert eval_run.foreign_context(clean, None) == ["plugin mule-agent-skills", "skill mule-agent-skills:mule-flows"]


def test_usage_and_credits_come_from_the_usage_file():
    events = eval_copilot.normalize([*_start(), *_end()], REPORT)
    summary = eval_run.summarize(events)
    assert eval_run.cli_tokens(summary["usage"]) == {"cli_tokens": 919_811, "output_tokens": 16_067}
    assert eval_copilot.ai_credits(REPORT) == 2.1971
    assert eval_copilot.usage(None) is None
    assert eval_run.stop_cause(events) is None


def test_a_run_without_a_model_reply_counts_as_stopped():
    raw = [*_start(), {"type": "session.error", "data": {"message": 'Model "x" is not available.'}}, *_end(1)[1:]]
    events = eval_copilot.normalize(raw, None)
    assert eval_run.stop_cause(events) == "no model request"
    assert events[-1]["result"] == 'Model "x" is not available.'


def test_other_python_lists_python_that_is_not_a_check():
    raw = [
        *_start(),
        *_call(
            "c1", "bash", {"command": "python3 -c 'import urllib.request'"}, "<shellId: 1 completed with exit code 0>"
        ),
        *_call("c2", "bash", {"command": "python3 /p/skills/mule-flows/scripts/mule_lint.py ."}, "ok"),
        *_call("c13", "bash", {"command": "python3 /p/scripts/mule_schema.py describe http:request"}, "ok"),
        *_call("c3", "bash", {"command": "python3 /p/scripts/dw_run.py --name a\\ b"}, "ok"),
        *_call("c4", "bash", {"command": "python3 /p/scripts/dw_run.py a\\; python3 -c 1"}, "ok"),
        *_call("c5", "bash", {"command": "python3 /p/scripts/dw_run.py a\\ b && python3 -c 1"}, "ok"),
        *_call("c6", "bash", {"command": "python3 /p/scripts/dw_run.py a\\ #; python3 -c 1"}, "ok"),
        *_call("c7", "bash", {"command": "python3 /p/scripts/dw_run.py `python3 -c 1`"}, "ok"),
        *_call("c9", "bash", {"command": "p=python3; $p -c 'import urllib.request'"}, "ok"),
        *_call("c10", "bash", {"command": 'python3 /p/mule_lint.py . # "\npython3 -c 1\n# "'}, "ok"),
        *_call("c11", "bash", {"command": 'python3 /p/dw_run.py "a"#; python3 -c 1'}, "ok"),
        *_call("c12", "bash", {"command": 'python3 /p/dw_run.py "$(python3 -c 1)"'}, "ok"),
        *_call("c8", "bash", {"command": "cd /p && PYTHONPATH=x python3 -B scripts/mule_lint.py . # python3 -c"}, "ok"),
        *_end(),
    ]
    assert eval_run.other_python(eval_copilot.normalize(raw, REPORT)) == [
        "python3 -c 'import urllib.request'",
        "python3 /p/scripts/dw_run.py a\\; python3 -c 1",
        "python3 /p/scripts/dw_run.py a\\ b && python3 -c 1",
        "python3 /p/scripts/dw_run.py a\\ #; python3 -c 1",
        "python3 /p/scripts/dw_run.py `python3 -c 1`",
        "p=python3; $p -c 'import urllib.request'",
        'python3 /p/mule_lint.py . # "\npython3 -c 1\n# "',
        'python3 /p/dw_run.py "a"#; python3 -c 1',
        'python3 /p/dw_run.py "$(python3 -c 1)"',
    ]


def test_command_keeps_the_agent_to_the_run(tmp_path: Path):
    plugin = tmp_path / "plugin"
    command = eval_copilot.command("copilot", "Do it.", "m", "high", plugin, tmp_path / "u.json", 300)
    assert command[:3] == ["copilot", "-p", "Do it."]
    assert command[command.index("--add-dir") + 1] == str(plugin)
    assert "--allow-tool=shell(mvn:*)" in command
    assert "--allow-tool=shell(mkdir:*)" in command
    assert "--deny-tool=shell(curl)" in command
    assert "web_fetch" in command
    assert "task" in command
    assert not any(part.startswith(("--allow-all", "--yolo")) for part in command)
    assert command[command.index("--max-ai-credits") + 1] == "300"
    plain = eval_copilot.command("copilot", "x", "m", None, None, tmp_path / "u.json", None)
    assert "--plugin-dir" not in plain
    assert "--max-ai-credits" not in plain


@pytest.mark.parametrize("key", ["CLAUDE_CONFIG_DIR", "CLAUDE_TMPDIR"])
def test_environment_drops_claude_settings_and_holds_maven_offline(tmp_path, key):
    base = {"PATH": "/maven/bin:/usr/bin", key: "x", "TMPDIR": "user-temp"}
    env = eval_copilot.environment(base, tmp_path / "home", tmp_path / "cli-tmp", tmp_path / "s.xml", "token")
    assert key not in env
    assert env["MAVEN_ARGS"] == f"-o -s {tmp_path / 's.xml'}"
    assert env["TMPDIR"] == str(tmp_path / "cli-tmp")
    assert env["COPILOT_DISABLE_LOGIN_SHELL_ENV"] == "1"
    assert env["PATH"] == "/maven/bin:/usr/bin"
