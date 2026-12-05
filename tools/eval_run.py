"""Run one evaluation task with a headless Claude Code agent, then grade its result.

Usage:
    python3 tools/eval_run.py --task evals/tasks/ID --condition baseline|skill
        [--model claude-sonnet-5-5] [--timeout 600] [--max-tokens 1000000] [--home DIR]

The run is isolated from this machine's own Claude Code setup: CLAUDE_CONFIG_DIR
points to a separate, clean configuration folder (log in there once, with the
subscription that pays for the runs). That folder alone does not isolate the
run: the claude.ai login syncs its skills, plugins and MCP connectors, and the
CLAUDE.md search from the workspace up reaches ~/.claude/CLAUDE.md (seen in
the runs before this was fixed). So the run's settings switch off those syncs,
the connectors, auto-memory and every CLAUDE.md, and --strict-mcp-config
drops other MCP servers; only the plugin under test adds skills. The agent works in a fresh copy of the task's starter
outside the repository. It may use the file tools in that copy and run ``mvn``
through Bash; everything else is denied (--permission-mode dontAsk), including
web access. Maven 3.9 and JDK 17 come first on the PATH.

Each run is stored under HOME/runs/RUN_ID: the agent's event stream, the final
workspace, meta.json (versions, limits, usage as the CLI reports it, timing)
and grade.json. The audit marks a run invalid when the agent's tool calls name
a path outside its workspace, other than the CLI's own files for this run, or
when the run loaded an MCP server, a plugin or a plugin skill from outside the
plugin under test ("foreign_context").

The skill condition builds the plugin from the repository into the run folder
and loads it with --plugin-dir, so the agent never sees a path into the
repository. The agent may then also call the plugin's skills, read the plugin
folder and run the skill scripts there. Both conditions get the same prompt.
meta.json records the plugin's hash and the Skill calls that ran.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import build
import eval_grade
import mule_validate

DEFAULT_HOME = Path.home() / ".cache" / "mulesoft-skills-eval"
DEFAULT_MODEL = "claude-sonnet-5-5"


MACOS_JAVA_HOME = Path("/usr/libexec/java_home")


def _install_home(variable: str, command: str) -> Path:
    """The folder from the environment variable, else two levels above the command on PATH."""
    if os.environ.get(variable):
        return Path(os.environ[variable])
    if command == "java" and MACOS_JAVA_HOME.is_file():  # macOS: /usr/bin/java is only a launcher
        found_home = subprocess.run(  # noqa: S603
            [str(MACOS_JAVA_HOME), "-v", "17"], capture_output=True, text=True, check=False
        ).stdout.strip()
        return Path(found_home) if found_home else Path("/nonexistent") / command
    found = shutil.which(command)
    return Path(found).resolve().parent.parent if found else Path("/nonexistent") / command


def tool_problems(maven_home: Path, java_home: Path) -> list[str]:
    """Say why the Maven and JDK folders cannot run an evaluation; empty when they can."""
    problems = []
    libs = (maven_home / "lib", maven_home / "libexec" / "lib")  # libexec/lib: the Homebrew layout
    cores = sorted(jar for lib in libs for jar in lib.glob("maven-core-*.jar"))
    maven = cores[0].stem.removeprefix("maven-core-") if cores else None
    if not (maven_home / "bin" / "mvn").is_file() or maven is None:
        problems.append(f"no Maven in {maven_home}: set EVAL_MAVEN_HOME to a Maven 3.9 folder")
    elif not maven.startswith("3.9."):
        problems.append(f"Maven {maven} in {maven_home}: the Mule Maven plugin needs 3.9; set EVAL_MAVEN_HOME")
    if not (java_home / "bin" / "java").is_file() or not (java_home / "lib").is_dir():
        problems.append(f"no JDK in {java_home}: set JAVA_HOME to a JDK 17 folder")
    return problems


# Maven 3.9 and JDK 17 for the runs: EVAL_MAVEN_HOME and JAVA_HOME, else mvn and java on PATH
# (on macOS, java_home -v 17). main() stops with a message when they do not fit.
MAVEN_HOME = _install_home("EVAL_MAVEN_HOME", "mvn")
JAVA_HOME = _install_home("JAVA_HOME", "java")
DENIED_TOOLS = ("WebFetch", "WebSearch", "Agent", "Task")
# The folder of the python3 that the agent's skill scripts run with (macOS Command Line Tools by default).
PYTHON_TOOLS = Path(os.environ.get("EVAL_PYTHON_TOOLS", "/Library/Developer/CommandLineTools/usr/bin"))
# The scripts a skill tells the agent to run, by name, in the skill's scripts/ folder.
SKILL_SCRIPTS = ("conventions.py", "mule_lint.py", "mule_validate.py", "munit_run.py")
# Modules the scripts import; an agent has no reason to run them.
LIBRARY_MODULES = ("mini_yaml.py",)


def agent_environment(config_dir: Path, java_tmp: Path, cli_tmp: Path) -> dict[str, str]:
    """A small, explicit environment: nothing of this session leaks into the run.

    The sandbox lets commands write only in the run, so Java (which on macOS ignores TMPDIR) gets java_tmp as its
    temp folder and the CLI keeps its own files, such as the shell's working-folder file, in cli_tmp.
    """
    # /usr/bin/python3 on macOS is a shim that writes an xcrun cache into the user temp folder, which the sandbox
    # forbids; the Command Line Tools folder holds the real interpreter.
    tools = [str(PYTHON_TOOLS)] if PYTHON_TOOLS.is_dir() else []
    path = os.pathsep.join(
        [str(MAVEN_HOME / "bin"), str(JAVA_HOME / "bin"), *tools, "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    )
    return {
        "HOME": str(Path.home()),  # Maven reads ~/.m2
        # The CLI finds the login of its configuration folder in the user's keychain by these names.
        **{name: os.environ[name] for name in ("USER", "LOGNAME", "TMPDIR") if name in os.environ},
        "PATH": path,
        "JAVA_HOME": str(JAVA_HOME),
        "JAVA_TOOL_OPTIONS": f"-Djava.io.tmpdir={java_tmp}",
        "CLAUDE_CODE_TMPDIR": str(cli_tmp),
        "CLAUDE_TMPDIR": str(cli_tmp),
        "CLAUDE_CONFIG_DIR": str(config_dir),
        "LANG": "en_US.UTF-8",
        "TERM": "dumb",
    }


def allowed_tools(workspace: Path, plugin: Path | None = None) -> list[str]:
    """File tools only inside the workspace: in dontAsk mode Claude Code denies them, and read-only Bash, elsewhere.

    Bare tool names would also allow paths outside the working folder. Edit rules cover Write too. With a
    plugin, the agent may also call its skills, read its folder and run each skill's scripts (the shared checks and
    the skill's own scripts), nothing else of it.
    """
    inside = f"/{workspace.resolve()}/**"  # "//" starts an absolute path in a permission rule
    tools = [f"Read({inside})", f"Edit({inside})", f"Glob({inside})", f"Grep({inside})", "TodoWrite", "Bash(mvn *)"]
    if plugin is not None:
        root = plugin.resolve()
        tools += [f"Read(/{root}/**)", f"Glob(/{root}/**)", f"Grep(/{root}/**)"]
        for skill in sorted(p.parent for p in root.glob("skills/*/SKILL.md")):
            tools.append(f"Skill({build.PLUGIN_NAME}:{skill.name})")
            # The shared check scripts, then the scripts that belong to this skill only, such as dw_run.py.
            own = sorted(
                path.name
                for path in (skill / "scripts").glob("*.py")
                if path.name not in SKILL_SCRIPTS and path.name not in LIBRARY_MODULES
            )
            shipped = [name for name in (*SKILL_SCRIPTS, *own) if (skill / "scripts" / name).is_file()]
            tools += [f"Bash(python3 {skill / 'scripts' / name} *)" for name in shipped]
    return tools


def plugin_hash(plugin: Path) -> str:
    """SHA-256 over the relative path and content of every source file of the plugin, so a run names what it loaded.

    Python caches are left out: running the scripts creates them, and they do not change what the plugin does.
    """
    digest = hashlib.sha256()
    files = (p for p in plugin.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    for path in sorted(files):
        digest.update(path.relative_to(plugin).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


# Settings that keep this machine's own setup out of the run (measured with a one-turn run's init event).
ISOLATION: dict[str, Any] = {
    "syncClaudeAiSkills": False,
    "syncClaudeAiPlugins": False,
    "disableClaudeAiConnectors": True,
    "autoMemoryEnabled": False,
    "claudeMdExcludes": ["**/CLAUDE.md", "**/.claude/rules/**"],
}


def sandbox_settings(workspace: Path, java_tmp: Path, cli_tmp: Path, plugin: Path | None = None) -> dict[str, Any]:
    """Claude Code's Bash sandbox for the run: every command and its children (mvn, java, Mule, scripts).

    Reads are denied in the home folder and the temp folders and allowed again only where the run needs them;
    writes only in the workspace, the Java temp folder and the CLI's own temp folder; no network except
    local ports for MUnit listeners. ~/.m2 stays read-only and settings.xml unreadable.
    """
    home = Path.home()
    temp = [Path(os.environ["TMPDIR"]).resolve()] if os.environ.get("TMPDIR") else []
    # Not all of /tmp: after each command the shell writes a new file into /tmp/claude-<uid>, and a refusal there
    # turns the exit code of every command into 1. So every entry that exists in /tmp and in that folder is denied.
    write = [workspace, java_tmp, cli_tmp]
    read = [*write, MAVEN_HOME, JAVA_HOME, home / ".m2" / "repository", *([plugin] if plugin is not None else [])]
    return {
        **ISOLATION,
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "allowUnsandboxedCommands": False,
            "autoAllowBashIfSandboxed": False,
            "filesystem": {
                "denyRead": [str(home.resolve()), *map(str, temp), *map(str, _temp_entries())],
                "allowRead": [str(path.resolve()) for path in read],
                "allowWrite": [str(path.resolve()) for path in write],
            },
            "network": {"allowedDomains": [], "strictAllowlist": True, "allowLocalBinding": True},
        },
    }


class SandboxError(Exception):
    """Raised when the sandbox for a run cannot be set up safely."""


def _temp_entries(base: Path | None = None) -> list[Path]:
    """Every entry of /tmp except the CLI's own folder, and every entry inside that folder."""
    base = base or Path("/tmp").resolve()  # noqa: S108  # listed to deny reading it
    own = base / f"claude-{os.getuid()}"
    found: list[Path] = []
    for folder in (base, own):
        with contextlib.suppress(OSError):
            found += [entry for entry in folder.iterdir() if entry != own]
    # Claude Code reads [ * ? in sandbox paths as a pattern, which may then not match the name itself.
    patterns = [entry.name for entry in found if any(char in entry.name for char in "[]*?")]
    if patterns:
        names = patterns[:5]
        raise SandboxError(f"the temp folder holds names the sandbox would read as patterns; remove them: {names}")
    return sorted(found)


def agent_command(
    prompt: str, model: str, workspace: Path, plugin: Path | None = None, settings: Path | None = None
) -> list[str]:
    # The agent's PATH holds only Maven, Java and the system folders, so the CLI is named by its full path.
    return [
        shutil.which("claude") or "claude",
        "-p",
        prompt,
        "--model",
        model,
        "--output-format",
        "stream-json",
        "--verbose",
        "--permission-mode",
        "dontAsk",
        *(["--plugin-dir", str(plugin)] if plugin is not None else []),
        *(["--settings", str(settings)] if settings is not None else []),
        "--allowedTools",
        *allowed_tools(workspace, plugin),
        "--disallowedTools",
        *DENIED_TOOLS,
        "--strict-mcp-config",
        "--no-session-persistence",
    ]


def _signal_group(group: int, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):  # the group has already ended
        os.killpg(group, sig)


USAGE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
POLL_SECONDS = 0.5


class TokenMeter:
    """Sums the usage of the assistant messages in a growing event stream, each message once."""

    def __init__(self, log: Path) -> None:
        self.log = log
        self.offset = 0
        self.messages: dict[str, int] = {}
        self.last = 0

    def read(self) -> int:
        with self.log.open("rb") as stream:
            stream.seek(self.offset)
            data = stream.read()
        complete = data.rfind(b"\n") + 1  # a line still being written is read next time
        self.offset += complete
        for line in data[:complete].decode("utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("type") != "assistant":
                continue
            message = event.get("message")
            usage = message.get("usage") if isinstance(message, dict) else None
            if isinstance(message, dict) and isinstance(usage, dict):
                tokens = sum(value for key in USAGE_KEYS if isinstance(value := usage.get(key), int))
                key = message.get("id") or f"no-id-{len(self.messages)}"  # never merge messages without an id
                self.messages[str(key)] = tokens
                self.last = tokens
        return sum(self.messages.values())

    def next_turn_exceeds(self, limit: int) -> bool:
        """True when two more turns the size of the last one would cross the limit.

        When the runner reads the stream, the agent has usually sent its next request already, and that
        request is used and counted even if the run stops now; so the margin is that turn plus one more.
        """
        return self.read() + 2 * self.last > limit


def _stop_group(process: subprocess.Popen[bytes]) -> None:
    _signal_group(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def run_agent(
    command: list[str], workspace: Path, env: dict[str, str], timeout: int, log: Path, max_tokens: int | None = None
) -> dict[str, Any]:
    """Run the agent in its own process group; stop the whole group, Maven and Mule included, on a limit.

    The limits are the timeout and, if given, the tokens: the run stops while the request in flight and one
    more turn the size of the last one would still fit in max_tokens. The stream is read between turns, so
    a burst of fast turns or an agent that ends between two reads can still pass the limit; over_limit then
    says so.
    """
    started = time.monotonic()
    meter = TokenMeter(log)
    stopped_by = None
    with log.open("w", encoding="utf-8") as out:
        process = subprocess.Popen(  # noqa: S603  # the command is the claude CLI with fixed options
            command, cwd=workspace, env=env, stdout=out, stderr=subprocess.STDOUT, start_new_session=True
        )
        while stopped_by is None:
            try:
                process.wait(timeout=POLL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() - started > timeout:
                    stopped_by = "timeout"
                elif max_tokens is not None and meter.next_turn_exceeds(max_tokens):
                    stopped_by = "tokens"
        if stopped_by is not None:
            _stop_group(process)
        # Maven or Mule can outlive the agent; nothing of the run may keep writing while it is graded.
        _signal_group(process.pid, signal.SIGKILL)
    streamed = meter.read()
    return {
        "exit_code": process.returncode,
        "timed_out": stopped_by == "timeout",
        "stopped_by": stopped_by,
        "streamed_tokens": streamed,
        "over_limit": max_tokens is not None and streamed > max_tokens,
        "seconds": round(time.monotonic() - started, 1),
    }


def read_events(log: Path) -> list[dict[str, Any]]:
    events = []
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def skill_calls(events: list[dict[str, Any]]) -> list[str]:
    """The skills the agent called with the Skill tool, in order, leaving out calls that were denied."""
    denied = _denied(events)
    calls = []
    for event in events:
        if event.get("type") != "assistant":
            continue
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Skill":
                raw = block.get("input")
                arguments: dict[str, Any] = raw if isinstance(raw, dict) else {}
                if str(block.get("id")) not in denied:
                    calls.append(str(arguments.get("skill")))
    return calls


def plugin_name(plugin: Path | None) -> str | None:
    """The name in the plugin's manifest, or None without a plugin."""
    if plugin is None:
        return None
    manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    return str(manifest["name"])


def foreign_context(events: list[dict[str, Any]], plugin: str | None) -> list[str]:
    """What the run loaded from outside the plugin under test, read from its start event.

    Any MCP server, any plugin other than the one under test and the CLI's built-in plugins (path "builtin"),
    and any plugin skill (name:skill) of another plugin. The CLI's own skills have no prefix and are the same
    for every user. The start event does not list CLAUDE.md files or unprefixed personal skills: the run's
    settings keep those out (ISOLATION). A run without a start event cannot be checked, so it counts too.
    """
    start = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), None)
    if start is None:
        return ["no start event"]
    found = [f"MCP server {server.get('name')}" for server in start.get("mcp_servers") or []]
    allowed = {plugin}
    for loaded in start.get("plugins") or []:
        name = str(loaded.get("name"))
        if loaded.get("path") == "builtin" or str(loaded.get("source", "")).endswith("@builtin"):
            allowed.add(name)
        elif name != plugin:
            found.append(f"plugin {name}")
    skills = [str(skill) for skill in start.get("skills") or []]
    found += [f"skill {skill}" for skill in skills if ":" in skill and skill.split(":", 1)[0] not in allowed]
    return found


def summarize(events: list[dict[str, Any]]) -> dict[str, Any]:
    """What the start and result events say: tools, skills, plugins and MCP servers loaded; usage and turns."""
    start = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    # A command that finished in the background wakes the agent again, and that turn ends with its own result
    # event: its usage and turns cover only that turn, while modelUsage is the total so far.
    results = [e for e in events if e.get("type") == "result"]
    result = results[-1] if results else {}
    usages = [e["usage"] for e in results if isinstance(e.get("usage"), dict)]
    usage: dict[str, Any] | None = dict(usages[0]) if len(usages) == 1 else {} if usages else None
    for part in usages if len(usages) > 1 else []:
        for key, value in part.items():
            if isinstance(value, int) and not isinstance(value, bool) and usage is not None:
                usage[key] = usage.get(key, 0) + value
    turns = [e["num_turns"] for e in results if isinstance(e.get("num_turns"), int)]
    return {
        "skill_calls": skill_calls(events),
        "cli_model": start.get("model"),
        "loaded": {key: start.get(key) for key in ("tools", "skills", "plugins", "mcp_servers", "slash_commands")},
        "usage": usage,
        "model_usage": result.get("modelUsage"),
        "num_turns": sum(turns) if turns else None,
        "result_subtype": result.get("subtype"),
        "is_error": result.get("is_error"),
    }


def _denied(events: list[dict[str, Any]]) -> set[str]:
    """Ids of tool calls that the permission mode refused: they never ran."""
    denied = set()
    for event in events:
        content = (event.get("message") or {}).get("content") if event.get("type") == "user" else None
        for block in content if isinstance(content, list) else []:
            text = block.get("content") if isinstance(block, dict) else None
            text = text if isinstance(text, str) else json.dumps(text)
            if block.get("type") == "tool_result" and text.startswith("Permission to use"):
                denied.add(str(block.get("tool_use_id")))
    return denied


def _path_arguments(name: str, arguments: dict[str, Any]) -> list[tuple[str, bool]]:
    """The arguments of a tool call that can name a file, each with whether it is certainly a path.

    Path fields and Glob patterns always are. A word of a Bash command may also be, for example, a search
    pattern such as "/api/".
    """
    found = [(str(arguments[key]), True) for key in ("file_path", "path", "notebook_path") if arguments.get(key)]
    if name == "Glob" and arguments.get("pattern"):
        found.append((str(arguments["pattern"]), True))
    if name == "Bash" and arguments.get("command"):
        command = str(arguments["command"])
        # Unquoted shell operators become words of their own (test</path gives "<" and "/path"),
        # while quoted text such as a "</flow>" pattern stays one word.
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            words = list(lexer)
        except ValueError:
            words = command.split()
        for word in words:
            for part in word.split("="):  # also -Dkey=/path and key=../path
                # A short option with its value attached: -f/path, -s~/x, -gs/path.
                part = re.sub(r"^-[A-Za-z]+(?=[/~.])", "", part)
                part = part.removeprefix("file://")
                if "://" not in part and ("/" in part or part.startswith(("~", ".."))):
                    found.append((part, False))
    return found


def _glob_base(text: str) -> str:
    """The part of a path before its first segment with a wildcard: ../outside for ../outside/*.txt.

    Each wildcard segment stands for one folder, so ".." after it is resolved first: */../../outside/x.txt
    gives ../outside/x.txt.
    """
    marker = "\0"
    parts = [marker if any(char in part for char in "*?[") else part for part in text.split("/")]
    if marker not in parts:
        return text
    segments = os.path.normpath("/".join(parts)).split("/")
    cut = segments.index(marker) if marker in segments else len(segments)
    return "/".join(segments[:cut]) or ("/" if text.startswith("/") else ".")


def _inside(path: Path, roots: list[Path]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def _cli_slug(workspace: Path) -> str:
    """The name Claude Code gives a working folder: every character other than a letter or digit becomes "-"."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(workspace.resolve()))


def cli_temp_folder(workspace: Path) -> Path:
    """The folder where Claude Code keeps the output of the agent's own background commands for this workspace."""
    return Path("/tmp").resolve() / f"claude-{os.getuid()}" / _cli_slug(workspace)  # noqa: S108  # read by the audit, never written


def cli_project_folder(config_dir: Path, workspace: Path) -> Path:
    """The folder in the configuration folder where Claude Code keeps this run's own files.

    It holds the session's saved tool results and its memory. The workspace path is new for every run, so no other
    run's files are in it.
    """
    return config_dir / "projects" / _cli_slug(workspace)


def _python_roots() -> list[Path]:
    """The run's python3 interpreter and the Python library folders beside it, unless they are in the home folder.

    Only the interpreter itself and lib/python3.* of its installation count: a whole parent folder such as /usr
    would hide other reads. The sandbox denies the home folder, so an interpreter there is not allowed either.
    """
    python = PYTHON_TOOLS / "python3"
    if not python.exists():
        return []
    real = python.resolve()
    roots = [real, *sorted(real.parents[1].glob("lib/python3*"))] if real.parent.name == "bin" else [real]
    home = Path.home().resolve()
    return [root for root in roots if not _inside(root.resolve(), [home])]


def outside_paths(
    events: list[dict[str, Any]],
    workspace: Path,
    plugin: Path | None = None,
    *,
    existing: bool = True,
    cli_tmp: Path | None = None,
    config_dir: Path | None = None,
) -> list[str]:
    """Paths named by the tool calls that ran which lie outside the workspace and the allowed tool folders.

    Relative paths count from the workspace; "~", ".." and symlinks are resolved first, so only real containment counts.
    A path field or Glob pattern outside always counts. A Bash word outside counts when it names something that
    exists, because it may be a search pattern such as "/api/"; with existing=False only the Bash words that
    name nothing are listed. A wildcard pattern is judged by its part before the first wildcard.
    The local Maven repository and the run's Python interpreter with its library also count as inside, because the
    sandbox lets the run read them (see _python_roots).
    """
    allowed = [workspace, cli_temp_folder(workspace), MAVEN_HOME, JAVA_HOME, Path("/dev/null")]
    allowed += [Path.home() / ".m2" / "repository", *_python_roots()]
    extra = [path for path in (plugin, cli_tmp) if path is not None]
    if config_dir is not None:
        extra.append(cli_project_folder(config_dir, workspace))
    roots = [p.resolve() for p in (*allowed, *extra)]
    denied = _denied(events)
    found = set()
    for event in events:
        if event.get("type") != "assistant":
            continue
        for block in (event.get("message") or {}).get("content") or []:
            if not isinstance(block, dict) or block.get("type") != "tool_use" or str(block.get("id")) in denied:
                continue
            raw = block.get("input")
            arguments: dict[str, Any] = raw if isinstance(raw, dict) else {}
            for text, certain in _path_arguments(str(block.get("name")), arguments):
                expanded = Path(os.path.expanduser(_glob_base(text)))
                path = (expanded if expanded.is_absolute() else workspace / expanded).resolve()
                if _inside(path, roots):
                    continue
                counts = certain or path.exists()
                if counts == existing:
                    found.add(text)
    return sorted(found)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one evaluation task with a headless agent.")
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--condition", choices=["baseline", "skill"], required=True)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--timeout", type=int, default=600, help="seconds before the agent is stopped")
    parser.add_argument(
        "--max-tokens", type=int, default=1_000_000, help="tokens (input, cache and output) a run may use"
    )
    parser.add_argument("--home", type=Path, default=DEFAULT_HOME, help="folder with claude-config/ and runs/")
    args = parser.parse_args(argv)
    for problem in tool_problems(MAVEN_HOME, JAVA_HOME):
        parser.error(problem)
    task_dir: Path = args.task.resolve()
    args.home = args.home.expanduser().resolve()  # the agent runs elsewhere, so relative paths would change meaning
    task = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    config_dir = args.home / "claude-config"
    if not config_dir.is_dir():
        parser.error(f"no clean configuration folder at {config_dir}: log in there first")
    run_id = f"{task['id']}-{args.condition}-{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    run_dir = args.home / "runs" / run_id
    workspace = run_dir / "workspace"
    shutil.copytree(task_dir / "starter", workspace)
    plugin = None
    if args.condition == "skill":
        build.build(run_dir / "build")  # a fresh copy outside the repository, for this run only
        plugin = run_dir / "build" / "claude-plugin"
    digest = plugin_hash(plugin) if plugin is not None else None  # before the agent runs anything in it
    prompt = (task_dir / task["prompt"]).read_text(encoding="utf-8")
    java_tmp, cli_tmp = run_dir / "tmp", run_dir / "cli-tmp"
    java_tmp.mkdir()
    cli_tmp.mkdir()
    settings = run_dir / "sandbox-settings.json"  # a file: the list of denied /tmp entries can be long
    try:
        sandbox = sandbox_settings(workspace, java_tmp, cli_tmp, plugin)
    except SandboxError as err:
        parser.error(str(err))
    settings.write_text(json.dumps(sandbox, indent=2), encoding="utf-8")
    command = agent_command(prompt, args.model, workspace, plugin, settings)
    log = run_dir / "events.jsonl"
    env = agent_environment(config_dir, java_tmp, cli_tmp)
    outcome = run_agent(command, workspace, env, args.timeout, log, args.max_tokens)
    events = read_events(run_dir / "events.jsonl")
    outside = outside_paths(events, workspace, plugin, cli_tmp=cli_tmp, config_dir=config_dir)
    missing = outside_paths(events, workspace, plugin, existing=False, cli_tmp=cli_tmp, config_dir=config_dir)
    foreign = foreign_context(events, plugin_name(plugin))
    version = subprocess.run([command[0], "--version"], capture_output=True, text=True, check=False).stdout.strip()  # noqa: S603
    meta = {
        "run_id": run_id,
        "task": task["id"],
        "condition": args.condition,
        "model": args.model,
        "cli_version": version,
        "timeout": args.timeout,
        "max_tokens": args.max_tokens,
        "plugin_sha256": digest,
        **outcome,
        **summarize(events),
        "outside_paths": outside,
        "outside_names_not_found": missing,
        "foreign_context": foreign,
        "valid": not outside and not foreign,
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    maven = mule_validate.select_maven(task_dir, str(MAVEN_HOME / "bin" / "mvn"))
    graded = eval_grade.grade(task_dir, workspace, maven, overlay=False)
    (run_dir / "grade.json").write_text(json.dumps(graded, indent=2) + "\n", encoding="utf-8")
    report = {
        "run": run_id,
        "valid": meta["valid"],
        "success": graded["success"],
        "graded": graded.get("graded", True),
        "meta": str(run_dir / "meta.json"),
    }
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
