"""Run an evaluation with GitHub Copilot CLI instead of Claude Code: command, environment and event translation.

eval_run.py uses this module with --agent copilot. The isolation differs from the Claude runs, because Copilot's
own command sandbox (Seatbelt on macOS) refuses every socket bind, also on loopback, and MUnit then cannot start an
HTTP listener (measured with Copilot CLI 1.0.128). So the sandbox stays off, and the run is held by these rules:

- a fresh COPILOT_HOME for each run, with personal skill folders ignored, built-in MCP servers off and no custom
  instructions; the login comes from COPILOT_GITHUB_TOKEN, which Copilot does not pass to the agent's commands;
- Copilot's path rules: tools and commands may use only the workspace, the plugin folder (--add-dir) and the run's
  own temp folder; a request for another path needs a user, so in -p mode it is refused;
- shell commands: only Maven, python3 and mkdir are allowed; curl, wget, gh and git are denied; read-only commands run;
- Maven runs offline with an empty settings file (MAVEN_ARGS), so it neither downloads nor reads ~/.m2/settings.xml;
- tools that reach the web, start subagents or keep data outside the run are excluded.

The weak point against the Claude sandbox: python3 is allowed as a whole, so a script could open a network
connection. The audit lists the python3 commands that are not plugin checks (other_python).

Copilot's event stream (--output-format json) has another shape than Claude Code's. normalize() turns it into the
Claude shape, so eval_run's audit (outside paths, foreign context, call counts, skill calls, stop cause) runs
unchanged. The stream has no input token counts per request, so the token meter does not apply; the totals come
from the file of --usage-output-file. A run has no AI credit cap by default: with --max-ai-credits, Copilot shows the
agent the share of the cap it has used after each tool call, and a model can stop early to save credits.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

# Copilot tools that reach the web, start subagents or workflows, or keep data outside the run, and the code search
# tools that Claude Code does not have (they are deferred, so excluding them also drops the tool search prompt).
EXCLUDED_TOOLS = (
    "web_fetch",
    "fetch_copilot_cli_documentation",
    "task",
    "read_agent",
    "list_agents",
    "write_agent",
    "run_dynamic_workflow",
    "dynamic_workflows_manage",
    "sql",
    "session_store_sql",
    "image_generation",
    "tool_search_tool",
    "lexical_code_search",
    "semantic_code_search",
)
# "shell(mvn)" alone allows only a bare "mvn": Copilot names Maven calls with their goal, so ":*" is needed.
# Copilot's create tool does not make missing folders, as Claude Code's Write does, so mkdir is allowed too.
ALLOWED_TOOLS = ("write", "shell(mvn:*)", "shell(python3:*)", "shell(mkdir:*)")
DENIED_TOOLS = ("shell(curl)", "shell(wget)", "shell(gh)", "shell(git)")

# Copilot tool names in the Claude names the audit knows; the input keys are mapped in _claude_input.
TOOL_NAMES = {
    "bash": "Bash",
    "view": "Read",
    "create": "Write",
    "edit": "Edit",
    "apply_patch": "Edit",
    "grep": "Grep",
    "rg": "Grep",
    "glob": "Glob",
    "skill": "Skill",
}
# The texts of a refused tool call: by a deny rule, or by a rule that needs a user who is not there in -p mode.
REFUSALS = ("Permission to run this tool was denied", "Permission denied because no interactive user response")
# A bash call in async mode returns at once; read_bash (or a later call) shows the exit of the shell it started.
SHELL_STARTED = re.compile(r"<command started in background with shellId: ([^\s>]+)>")
SHELL_TOOLS = ("bash", "read_bash", "write_bash", "stop_bash")
SHELL_DONE = re.compile(r"<shellId: (\S+) completed with exit code (\d+)>")
PATCH_FILE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", re.MULTILINE)


def settings(home: Path) -> dict[str, Any]:
    """The settings.json of the run's COPILOT_HOME: no personal skills, no command sandbox (see the module text)."""
    return {
        "ignoredSkillsLocations": [str(home / ".agents" / "skills"), str(home / ".copilot" / "skills")],
        "autoUpdate": False,
        "sandbox": {"enabled": False},
    }


def environment(
    base: dict[str, str], copilot_home: Path, cli_tmp: Path, maven_settings: Path, token: str
) -> dict[str, str]:
    """The run's environment: eval_run's base (PATH with Maven 3.9 first, Java, temp folders) plus Copilot's own.

    COPILOT_DISABLE_LOGIN_SHELL_ENV keeps Copilot from reading the login shell, which would put the user's PATH,
    and another Maven, back in front. TMPDIR points to the run's own folder, because Copilot lets the agent use the
    temp folder and keeps the full output of long commands there.
    """
    kept = {key: value for key, value in base.items() if not key.startswith("CLAUDE")}
    return {
        **kept,
        "TMPDIR": str(cli_tmp),
        "MAVEN_ARGS": f"-o -s {maven_settings}",
        "COPILOT_HOME": str(copilot_home),
        "COPILOT_AUTO_UPDATE": "false",
        "COPILOT_DISABLE_LOGIN_SHELL_ENV": "1",
        "COPILOT_GITHUB_TOKEN": token,
    }


def command(
    executable: str,
    prompt: str,
    model: str,
    effort: str | None,
    plugin: Path | None,
    usage_file: Path,
    max_credits: int | None,
) -> list[str]:
    return [
        executable,
        "-p",
        prompt,
        "--model",
        model,
        *(["--reasoning-effort", effort] if effort else []),
        "--output-format",
        "json",
        "--no-ask-user",
        "--no-custom-instructions",
        "--disable-builtin-mcps",
        "--no-auto-update",
        *(["--plugin-dir", str(plugin), "--add-dir", str(plugin)] if plugin is not None else []),
        "--excluded-tools",
        *EXCLUDED_TOOLS,
        *[f"--allow-tool={rule}" for rule in ALLOWED_TOOLS],
        *[f"--deny-tool={rule}" for rule in DENIED_TOOLS],
        "--usage-output-file",
        str(usage_file),
        *(["--max-ai-credits", str(max_credits)] if max_credits else []),
    ]


def _text(result: object) -> str:
    content = result.get("content") if isinstance(result, dict) else result
    return content if isinstance(content, str) else json.dumps(content) if content is not None else ""


def _claude_input(name: str, arguments: object, skill_names: dict[str, str]) -> list[dict[str, Any]]:
    """The Claude-shaped input of one Copilot call; apply_patch, grep, rg and glob give one for each path."""
    if name == "apply_patch":
        texts = arguments.values() if isinstance(arguments, dict) else [arguments]
        patch = "\n".join(text for text in texts if isinstance(text, str))
        return [{"file_path": path.strip()} for path in PATCH_FILE.findall(patch)] or [{}]
    given: dict[str, Any] = dict(arguments) if isinstance(arguments, dict) else {}
    if name in ("view", "create", "edit") and "path" in given:
        given["file_path"] = given.pop("path")
    if name == "skill" and "skill" in given:
        given["skill"] = skill_names.get(str(given["skill"]), given["skill"])
    if name in ("grep", "rg", "glob") and "paths" in given:  # one input for each folder or file it searches
        paths = given.pop("paths")
        paths = [*([given.pop("path")] if "path" in given else []), *(paths if isinstance(paths, list) else [paths])]
        return [{**given, "path": path} for path in paths] or [given]
    return [given]


def _init_event(start: dict[str, Any], skills: list[dict[str, Any]], servers: list[dict[str, Any]]) -> dict[str, Any]:
    """Claude's init event from Copilot's start, skill and MCP events, for eval_run.foreign_context.

    A plugin skill keeps its "plugin:skill" name, a skill from any other source than the plugins and Copilot's
    built-in ones gets its source as prefix (for example "inherited:name"), so foreign_context lists it. Only the
    MCP servers that are not disabled count.
    """
    names, plugins = [], []
    for skill in skills:
        source, name = str(skill.get("source")), str(skill.get("name"))
        if source == "plugin":
            names.append(str(skill.get("commandName") or name))
            plugin = names[-1].split(":", 1)[0] if ":" in names[-1] else name
            if plugin not in plugins:
                plugins.append(plugin)
        elif source == "builtin":
            names.append(name)
        else:
            names.append(f"{source}:{name}")
    return {
        "type": "system",
        "subtype": "init",
        "model": start.get("selectedModel"),
        "copilot_version": start.get("copilotVersion"),
        "reasoning_effort": start.get("reasoningEffort"),
        "skills": names,
        "plugins": [{"name": name} for name in plugins],
        "mcp_servers": [server for server in servers if server.get("status") != "disabled"],
        "tools": [],
    }


def usage(report: dict[str, Any] | None) -> dict[str, int] | None:
    """The token totals of --usage-output-file in Claude's usage keys, summed over the models; None without a report."""
    if not report:
        return None
    totals = {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0}
    for metrics in (report.get("modelMetrics") or {}).values():
        details = (metrics or {}).get("tokenDetails") or {}
        for key, part in (
            ("input_tokens", "input"),
            ("cache_creation_input_tokens", "cache_write"),
            ("cache_read_input_tokens", "cache_read"),
            ("output_tokens", "output"),
        ):
            count = (details.get(part) or {}).get("tokenCount")
            totals[key] += count if isinstance(count, int) else 0
    return totals


def ai_credits(report: dict[str, Any] | None) -> float | None:
    """The AI credits of the run: Copilot reports nano AI units."""
    nano = (report or {}).get("totalNanoAiu")
    return round(nano / 1e9, 4) if isinstance(nano, (int, float)) else None


def normalize(events: list[dict[str, Any]], report: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Copilot's events in Claude Code's stream-json shape: init, assistant tool calls, tool results, result.

    A tool result is an error when Copilot says the call failed or a shell command ended with a non-zero exit code.
    A refusal gets Claude's refusal text in front, so eval_run treats it as a call that never ran. The exit of a
    command started in the background is the bash call's own: when a later shell tool result shows it, the bash call
    gets a second result with only that exit tag. Only a bash call's own exit makes it an error; for read_bash and
    the other tools it is what Copilot says. A background command whose exit is never shown counts as no error.
    """
    start = next((e.get("data") or {} for e in events if e.get("type") == "session.start"), None)
    skills = next(
        ((e.get("data") or {}).get("skills") or [] for e in events if e.get("type") == "session.skills_loaded"), []
    )
    servers = next(
        ((e.get("data") or {}).get("servers") or [] for e in events if e.get("type") == "session.mcp_servers_loaded"),
        [],
    )
    skill_names = {str(s.get("name")): str(s.get("commandName")) for s in skills if s.get("source") == "plugin"}
    out: list[dict[str, Any]] = [] if start is None else [_init_event(start, skills, servers)]
    calls: dict[str, int] = {}  # Copilot call id -> how many Claude calls it became
    names: dict[str, str] = {}  # Copilot call id -> Copilot tool name
    background: dict[str, str] = {}  # shell id -> the bash call that started it
    turns, last_text, error = 0, "", ""
    for event in events:
        kind, data = event.get("type"), event.get("data") or {}
        if kind == "assistant.turn_start":
            turns += 1
        elif kind == "assistant.message":
            blocks = []
            for request in data.get("toolRequests") or []:
                name, call = str(request.get("name")), str(request.get("toolCallId"))
                inputs = _claude_input(name, request.get("arguments"), skill_names)
                calls[call], names[call] = len(inputs), name
                for index, given in enumerate(inputs):
                    block_id = call if index == 0 else f"{call}#{index}"
                    blocks.append(
                        {"type": "tool_use", "id": block_id, "name": TOOL_NAMES.get(name, name), "input": given}
                    )
            if data.get("content"):
                last_text = str(data["content"])
            output = data.get("outputTokens")
            out.append(
                {
                    "type": "assistant",
                    "message": {
                        "id": data.get("messageId"),
                        "content": blocks,
                        "usage": {"output_tokens": output if isinstance(output, int) else 0},
                    },
                }
            )
        elif kind == "tool.execution_complete":
            call = str(data.get("toolCallId"))
            text = _text(data.get("result") or data.get("error"))
            tool, exits = names.get(call, ""), []
            started = SHELL_STARTED.search(text)
            if started and tool == "bash":
                background[started.group(1)] = call
            for shell, code in SHELL_DONE.findall(text) if tool in SHELL_TOOLS else []:
                owner = background.pop(shell, call)
                if owner == call:
                    exits.append(code)
                else:
                    tag = f"<shellId: {shell} completed with exit code {code}>"
                    result = {"type": "tool_result", "tool_use_id": owner, "is_error": code != "0", "content": tag}
                    out.append({"type": "user", "message": {"content": [result]}})
            own = tool == "bash" and bool(exits) and exits[-1] != "0"
            failed = data.get("success") is not True or own
            if text.startswith(REFUSALS):
                text = "Permission to use this tool was denied: " + text
            for index in range(calls.get(call, 1)):
                block_id = call if index == 0 else f"{call}#{index}"
                result = {"type": "tool_result", "tool_use_id": block_id, "is_error": failed, "content": text}
                out.append({"type": "user", "message": {"content": [result]}})
        elif kind == "session.error":
            error = str(data.get("message") or "")
        elif kind == "result":
            out.append(
                {
                    "type": "result",
                    "subtype": "success" if event.get("exitCode") == 0 else "error",
                    "is_error": event.get("exitCode") != 0,
                    "result": error or last_text,
                    "num_turns": turns,
                    "usage": usage(report),
                    "modelUsage": (report or {}).get("modelMetrics"),
                }
            )
    return out
