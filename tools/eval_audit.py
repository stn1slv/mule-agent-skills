"""Audit where the tokens of saved evaluation runs go, without showing what the agent read or ran.

Usage:
    python3 tools/eval_audit.py RUN_DIR [RUN_DIR ...] [--results RESULTS.jsonl ...] [--runs-out FILE] [--json]

Each RUN_DIR is a folder that tools/eval_run.py wrote: `meta.json` and `events.jsonl`, the plugin in
`build/` and the agent's files in `workspace/`. For each run the tool reads the usage of every
model request once (by message id, as the runner counts it) and checks that the sum equals the
`streamed_tokens` in `meta.json`; a run that does not reconcile, or whose context shrinks
between two requests, is reported and left out of the breakdown. A model request sends the whole
conversation again, so the tokens of a run are about its context size times its number of
requests. The tool reports:

- the context of the first request: what the agent loads before it does anything;
- the number of requests;
- the growth of the context between two requests, given to the tool calls of the first one:
  skill loads, reads of skill files, reads of the workspace, check scripts, conventions.py, Maven, edits and
  other commands, counted once for every later request that sends it again. This is an
  estimate, not a measured cost per call: the growth also holds the model's own text and call
  arguments, and when one request makes several calls, its growth is split by the length of
  their results in characters. Refused calls have their own category;
- check commands: unchanged reruns (the same command again after it passed, with no edit, no
  other command and no other tool in between) and reruns after a failure or a refusal with no
  edit in between. A check counts when Python runs the script; only a check that is a single
  command can be a rerun, and a command chained with others makes the state unknown. Two
  calls in one request are not a rerun of each other.

It is task-blind by construction. A run is named by a hash of its folder name, because the
runner puts the task id into that name. The output holds only categories, counts, the names of
skills and files that exist in the built plugin, the names of a fixed list of programs and
tools (any other name shows as "other"), never a prompt, a command line, a path in the
workspace or a tool result. Result files are trusted input: their aliases, rounds and file names
are printed as they are, so they must not hold private task ids. With --results, each run gets
the task alias and round of the result record with the same condition, seconds and tokens; the
match must be one to one, and a run without one is left out.

Output: a Markdown summary per result file (batch) and condition, or JSON with --json; --runs-out writes one JSON line
per run. Exit codes: 0 done, 2 usage error. Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import statistics
import sys
from pathlib import Path
from typing import Any

from eval_run import USAGE_KEYS, _denied, read_events

CONTEXT_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
SCRIPTS = re.compile(r"(mule_lint|mule_validate|munit_run|dw_run|project_check|conventions)\.py")
PYTHON = re.compile(r"python(?:3(?:\.\d+)?)?")
CHAINED = re.compile(r"[;&|<>`\n]|\$\(")
OPERATORS = ";&|()<>\n"
# Program names shown as they are; any other name could come from the task, so it shows as "other".
PROGRAMS = {
    "awk",
    "bash",
    "cat",
    "cd",
    "cp",
    "curl",
    "diff",
    "echo",
    "find",
    "git",
    "grep",
    "head",
    "java",
    "jq",
    "ls",
    "mkdir",
    "mv",
    "python",
    "python3",
    "rg",
    "rm",
    "sed",
    "sh",
    "sort",
    "tail",
    "test",
    "touch",
    "tree",
    "unzip",
    "wc",
    "xmllint",
    "zip",
}
TOOLS = {"Agent", "BashOutput", "ExitPlanMode", "KillShell", "Task", "TodoWrite", "ToolSearch", "WebFetch", "WebSearch"}
EDITS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SEARCHES = {"Glob", "Grep", "LS"}


class AuditError(Exception):
    """A run folder or result file cannot be read."""


def _program(command: str) -> str:
    """The name of the program a command starts with, or "other" when it does not look like one."""
    for word in command.split():
        if "=" in word.split("/")[0]:  # VAR=value before the program
            continue
        name = word.rsplit("/", 1)[-1]
        return name if name in PROGRAMS else "other"
    return "other"


def run_name(run_dir: Path) -> str:
    """A name for the run that does not show the task id the runner puts into its folder name."""
    return "run-" + hashlib.sha256(run_dir.resolve().name.encode("utf-8")).hexdigest()[:12]


def _commands(command: str) -> list[list[str]]:
    """The simple commands of a shell line, each as its words without quotes; [] when it cannot be read.

    This reads only plain shell: a backslash or a here-document makes the line unknown, so text
    is never taken for a command that ran.
    """
    if "\\" in command or "<<" in command:
        return []
    lexer = shlex.shlex(command, posix=False, punctuation_chars=OPERATORS)  # keeps quotes, so ';' is a word
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        words = list(lexer)
    except ValueError:  # unbalanced quotes: not a command this tool can read
        return []
    commands: list[list[str]] = [[]]
    target = False
    for word in words:
        if set(word) <= set(OPERATORS) and ("<" in word or ">" in word):
            target = True  # the next word is a file, not a command
        elif set(word) <= set(OPERATORS):
            commands.append([])
        elif target:
            target = False
        else:
            commands[-1].append(word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in "'\"" else word)
    for words_ in commands:
        while words_ and "=" in words_[0].split("/")[0]:  # VAR=value before the program
            words_.pop(0)
    return [c for c in commands if c]


def _script(command: str) -> str | None:
    """The check script that one part of a command runs with Python, or None."""
    for words in _commands(command):
        if not PYTHON.fullmatch(os.path.basename(words[0])):
            continue
        arguments = words[1:]
        while arguments and arguments[0].startswith("-"):
            if not arguments[0].startswith("--") and set(arguments[0][1:]) & {"c", "m"}:
                arguments = []  # code or a module, not a script file
                break
            arguments.pop(0)
        found = SCRIPTS.fullmatch(os.path.basename(arguments[0])) if arguments else None
        if found:
            return found.group(1)
    return None


def classify(name: str, arguments: dict[str, Any], run_dir: Path) -> tuple[str, str]:
    """The category of a tool call and a detail that is safe to print."""
    build = (run_dir / "build").resolve()  # resolved, so a link cannot point a printed name elsewhere
    if name == "Skill":
        skill = str(arguments.get("skill", "")).split(":")[-1]
        target = (build / "claude-plugin" / "skills" / skill / "SKILL.md").resolve()
        known = skill and "/" not in skill and target.is_file() and target.is_relative_to(build)
        return "skill load", skill if known else "other"
    if name == "Read":
        path = Path(str(arguments.get("file_path", ""))).resolve()
        if path.is_relative_to(build):
            parts = path.relative_to(build).parts
            shipped = "skills" in parts and path.is_file()
            return "skill file read", "/".join(parts[-3:]) if shipped else "plugin"
        return "workspace read", ""
    if name in EDITS:
        return "edit", ""
    if name in SEARCHES:
        return "search", ""
    if name == "Bash":
        command = str(arguments.get("command", ""))
        script = _script(command)
        if script == "conventions":
            return "conventions", "conventions"
        if script:
            return "check", script
        if any(os.path.basename(words[0]) in ("mvn", "mvnw") for words in _commands(command)):
            return "maven", ""
        return "other command", _program(command)
    return "other tool", name if name in TOOLS else "other"


def _length(content: object) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(len(str(block.get("text", ""))) if isinstance(block, dict) else len(str(block)) for block in content)
    return 0


def audit_run(run_dir: Path) -> dict[str, Any]:
    try:
        meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
        events = read_events(run_dir / "events.jsonl")
    except OSError as err:
        raise AuditError(f"{run_name(run_dir)}: cannot read meta.json or events.jsonl ({err.strerror})") from err
    except ValueError as err:
        raise AuditError(f"{run_name(run_dir)}: meta.json or events.jsonl is not valid JSON") from err
    denied = _denied(events)
    seen_calls: set[str] = set()
    requests: list[dict[str, Any]] = []  # in order of first appearance
    by_id: dict[str, dict[str, Any]] = {}
    results: dict[str, dict[str, Any]] = {}
    for event in events:
        raw_message = event.get("message")
        message: dict[str, Any] = raw_message if isinstance(raw_message, dict) else {}
        if event.get("type") == "assistant":
            key = str(message.get("id") or f"no-id-{len(requests)}")
            request = by_id.get(key)
            if request is None:
                request = {"usage": {}, "calls": []}
                by_id[key] = request
                requests.append(request)
            if isinstance(message.get("usage"), dict):
                request["usage"] = message["usage"]
            for block in message.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    call_id = str(block.get("id") or f"no-id-{len(seen_calls)}")
                    if call_id in seen_calls:  # the same call repeated in another event of the message
                        continue
                    seen_calls.add(call_id)
                    raw = block.get("input")
                    arguments: dict[str, Any] = raw if isinstance(raw, dict) else {}
                    category, detail = classify(str(block.get("name")), arguments, run_dir)
                    command = str(arguments.get("command", "")).strip()
                    chained = bool(CHAINED.search(command))
                    key_text = command if category == "check" and not chained else ""
                    if call_id in denied:
                        category, detail = "refused", ""
                    request["calls"].append(
                        {"id": call_id, "category": category, "detail": detail, "key": key_text, "chained": chained}
                    )
        elif event.get("type") == "user":
            for block in message.get("content") or [] if isinstance(message.get("content"), list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    results[str(block.get("tool_use_id"))] = {
                        "size": _length(block.get("content")),
                        "error": bool(block.get("is_error")),
                    }

    def total(usage: dict[str, Any], keys: tuple[str, ...]) -> int:
        return sum(value for key in keys if isinstance(value := usage.get(key), int))

    tokens = sum(total(r["usage"], USAGE_KEYS) for r in requests)
    contexts = [total(r["usage"], CONTEXT_KEYS) for r in requests]
    growth: dict[str, float] = {}
    cost: dict[str, float] = {}  # growth times the number of later requests that send it again
    shrink = 0
    for index, request in enumerate(requests[:-1]):
        delta = contexts[index + 1] - contexts[index]
        if delta < 0:
            shrink += 1
            continue
        later = len(requests) - index - 1
        calls = request["calls"] or [{"id": "", "category": "model output only", "detail": ""}]
        sizes = [results.get(c["id"], {}).get("size", 0) + 1 for c in calls]
        for call, size in zip(calls, sizes):
            share = delta * size / sum(sizes)
            growth[call["category"]] = growth.get(call["category"], 0.0) + share
            cost[call["category"]] = cost.get(call["category"], 0.0) + share * later
    output = sum(total(r["usage"], ("output_tokens",)) for r in requests)

    counts: dict[str, int] = {}
    details: dict[str, int] = {}
    checks = {"runs": 0, "unchanged_reruns": 0, "recovery_reruns": 0}
    last: dict[str, tuple[bool, int]] = {}  # single check command -> (it passed, request), since the last change
    for number, request in enumerate(requests):
        for call in request["calls"]:
            category = call["category"]
            counts[category] = counts.get(category, 0) + 1
            if category == "refused":
                if call["key"]:
                    last[call["key"]] = (False, number)  # a retry of a refused check is recovery
                continue
            if call["detail"] and category in (
                "skill load",
                "skill file read",
                "check",
                "conventions",
                "other command",
                "other tool",
            ):
                label = f"{category}: {call['detail']}"
                details[label] = details.get(label, 0) + 1
            if category == "check":
                checks["runs"] += 1
            if category in ("edit", "other command", "maven", "other tool") or call["chained"]:
                last.clear()  # anything may have changed
            elif category == "check":
                previous = last.get(call["key"])
                if previous and previous[1] < number:  # a call of the same request is not a rerun
                    checks["unchanged_reruns" if previous[0] else "recovery_reruns"] += 1
                result = results.get(call["id"])
                if result is None:  # no result: neither a pass nor a failure is known
                    last.pop(call["key"], None)
                else:
                    last[call["key"]] = (not result["error"], number)
    reconciled = tokens == meta.get("streamed_tokens")
    left_out = None
    if not reconciled:
        left_out = "usage does not reconcile with meta.json"
    elif shrink:
        left_out = "the context shrank between two requests, so the breakdown does not add up"
    return {
        "run": run_name(run_dir),
        "condition": meta.get("condition"),
        "seconds": meta.get("seconds"),
        "streamed_tokens": meta.get("streamed_tokens"),
        "reconciled": reconciled,
        "left_out": left_out,
        "tokens": tokens,
        "requests": len(requests),
        "first_context": contexts[0] if contexts else 0,
        "growth": {k: round(v) for k, v in sorted(growth.items())},
        "cost": {
            "first context, every request": (contexts[0] if contexts else 0) * len(requests),
            "output": output,
            **{f"after {k}": round(v) for k, v in sorted(cost.items())},
        },
        "context_shrinks": shrink,
        "calls": dict(sorted(counts.items())),
        "details": dict(sorted(details.items())),
        "checks": checks,
        "foreign_context": bool(meta.get("foreign_context")),
    }


def label_runs(runs: list[dict[str, Any]], result_files: list[Path]) -> list[str]:
    """Give each run the alias and round of its result record; return what could not be matched."""
    records: list[dict[str, Any]] = []
    if len({p.resolve() for p in result_files}) < len(result_files):
        raise AuditError("a result file is given twice")
    if len({p.stem for p in result_files}) < len(result_files):
        raise AuditError("two result files have the same name; the name is the batch label")
    for path in result_files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError as err:
            raise AuditError(f"{path}: {err.strerror or err}") from err
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as err:
                raise AuditError(f"{path}:{number}: not JSON ({err.msg})") from err
            if not isinstance(record, dict):
                raise AuditError(f"{path}:{number}: not a JSON object")
            records.append({**record, "_batch": path.stem, "_id": f"{path}:{number}"})
    problems = []
    used: dict[str, str] = {}
    for run in runs:
        matches = [
            r
            for r in records
            if r.get("condition") == run["condition"]
            and r.get("seconds") == run["seconds"]
            and r.get("tokens") == run["streamed_tokens"]
        ]
        if len(matches) == 1 and matches[0]["_id"] in used:
            problem = f"the result record of {used[matches[0]['_id']]} matches it too"
        elif len(matches) == 1:
            used[matches[0]["_id"]] = run["run"]
            run["alias"], run["round"], run["success"] = (
                matches[0].get("alias"),
                matches[0].get("round"),
                matches[0].get("success"),
            )
            run["batch"] = matches[0]["_batch"]
            continue
        else:
            problem = f"{len(matches)} result records match"
        problems.append(f"{run['run']}: {problem}")
        run["left_out"] = run["left_out"] or problem
    return problems


def _mean(values: list[float]) -> float | None:
    return statistics.mean(values) if values else None


def aggregate(runs: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    groups = sorted({(str(r.get("batch", "all")), str(r["condition"])) for r in runs})
    for batch, condition in groups:
        rows = [
            r
            for r in runs
            if (str(r.get("batch", "all")), str(r["condition"])) == (batch, condition) and not r["left_out"]
        ]
        if not rows:
            continue
        categories = sorted({c for r in rows for c in r["growth"]})
        out[f"{batch} {condition}"] = {
            "runs": len(rows),
            "tokens": _mean([r["tokens"] for r in rows]),
            "requests": _mean([r["requests"] for r in rows]),
            "first_context": _mean([r["first_context"] for r in rows]),
            "growth": {c: _mean([r["growth"].get(c, 0) for r in rows]) for c in categories},
            "cost": {
                c: _mean([r["cost"].get(c, 0) for r in rows]) for c in sorted({c for r in rows for c in r["cost"]})
            },
            "calls": {
                c: _mean([r["calls"].get(c, 0) for r in rows]) for c in sorted({c for r in rows for c in r["calls"]})
            },
            "checks": {
                k: _mean([r["checks"][k] for r in rows]) for k in ("runs", "unchanged_reruns", "recovery_reruns")
            },
        }
    return out


def markdown(summary: dict[str, Any], skipped: list[str]) -> str:
    conditions = list(summary)
    lines = ["| Mean per run | " + " | ".join(conditions) + " |", "|---|" + "---|" * len(conditions)]

    def row(label: str, values: list[float | None], unit: str = "") -> None:
        cells = ["n/a" if v is None else (f"{v / 1000:.0f}k" if unit == "k" else f"{v:.1f}") for v in values]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")

    row("Runs", [summary[c]["runs"] for c in conditions])
    row("Tokens", [summary[c]["tokens"] for c in conditions], "k")
    row("Model requests", [summary[c]["requests"] for c in conditions])
    row("Context of the first request", [summary[c]["first_context"] for c in conditions], "k")
    for category in sorted({k for c in conditions for k in summary[c]["cost"]}):
        row(f"Tokens: {category}", [summary[c]["cost"].get(category) for c in conditions], "k")
    for category in sorted({k for c in conditions for k in summary[c]["growth"]}):
        row(f"Context growth after: {category}", [summary[c]["growth"].get(category) for c in conditions], "k")
    for category in sorted({k for c in conditions for k in summary[c]["calls"]}):
        row(f"Calls: {category}", [summary[c]["calls"].get(category) for c in conditions])
    for key, label in (
        ("runs", "Check commands"),
        ("unchanged_reruns", "Unchanged check reruns"),
        ("recovery_reruns", "Check reruns after a failure or refusal, no edit between"),
    ):
        row(label, [summary[c]["checks"][key] for c in conditions])
    if skipped:
        lines += ["", "Left out: " + "; ".join(skipped)]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit where the tokens of saved evaluation runs go.")
    parser.add_argument("runs", nargs="+", type=Path, help="run folders written by tools/eval_run.py")
    parser.add_argument(
        "--results", nargs="*", type=Path, default=[], help="result files to label runs by task and round"
    )
    parser.add_argument("--runs-out", type=Path, help="write one JSON line per run to this file")
    parser.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    args = parser.parse_args(argv)
    try:
        if len({p.resolve() for p in args.runs}) < len(args.runs):
            raise AuditError("a run folder is given twice")
        runs = [audit_run(path) for path in args.runs]
        skipped = label_runs(runs, args.results) if args.results else []
        skipped += [
            f"{r['run']}: {r['left_out']}"
            for r in runs
            if r["left_out"] and f"{r['run']}: " + r["left_out"] not in skipped
        ]
        if args.runs_out:
            args.runs_out.write_text("".join(json.dumps(r) + "\n" for r in runs), encoding="utf-8")
    except AuditError as err:
        sys.stderr.write(f"eval_audit: {err}\n")
        return 2
    except OSError as err:
        sys.stderr.write(f"eval_audit: cannot write the --runs-out file ({err.strerror})\n")
        return 2
    summary = aggregate(runs)
    sys.stdout.write(
        json.dumps({"conditions": summary, "left_out": skipped}, indent=2) + "\n"
        if args.json
        else markdown(summary, skipped)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
