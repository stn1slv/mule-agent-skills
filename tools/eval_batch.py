"""Run a batch of evaluation runs from a plan file, one eval_run.py call per run, and write one result line each.

Usage:
    python3 tools/eval_batch.py PLAN.json [--dry-run] [--show-scores]

The plan is a JSON object:

    {
      "agent": "claude",                  # or "copilot"
      "model": "claude-haiku-5-5",
      "reasoning_effort": "medium",       # Copilot only, optional
      "timeout": 2400,                    # seconds per run
      "max_tokens": 30000000,             # Claude Code: required
      "home": "~/.cache/mulesoft-skills-eval",
      "tasks": {"D3": "/path/to/tasks/D3"},
      "arms": {
        "none": {"condition": "baseline"},
        "plugin": {"condition": "skill", "repo": "/path/to/a/checkout"}
      },
      "runs": [["D3", "plugin", 1], ["D3", "none", 1]],
      "budget": {"meter": "cli_tokens", "cap": 200000000, "per_run": 30000000},
      "out": "results.jsonl",
      "env": {"JAVA_HOME": "/path/to/jdk"},
      "drop_build_output": true,
      "paused": false
    }

An arm runs eval_run.py of its "repo" (a checkout or worktree, so the arm's plugin is built from it); without
"repo" it runs this checkout. "runs" is the frozen order: task alias, arm and repetition. "out" and relative
paths are read from the plan's folder. "budget.meter" is a field of the result lines: "cli_tokens",
"streamed_tokens" or "ai_credits".

The runner reads the plan again before each run, so the cap can be raised, or "paused" set, while a batch runs.
A run starts only when the meter's total over all lines of "out" plus "per_run" stays within the cap. A run that
already has a line without "stopped_early" is skipped, so a stopped batch continues where it stopped. With
"drop_build_output", the run's workspace/target is deleted after its line is written (Copilot runs can leave
several GB there; workspace.json keeps the build output counts).

Each result line has the fields eval_results.py reads (alias, round, condition, model, valid, graded, success,
score, tokens as the CLI total, seconds, cli_version, stopped_early) and arm, agent, run, repo_sha, repo_dirty,
plugin_sha256, ai_credits, streamed_tokens, skill_calls, calls, outside_paths and temp_written.
eval_results.py pairs one baseline arm with one skill arm and stops on two skill arms in one file (ambiguous
records), so split the file by arm first.

The output shows the task, arm, repetition, validity, stop cause and meter of each run, and the score only with
--show-scores, so the batch can run blind.

Exit codes: 0 all runs done, 2 plan error, 3 paused, 4 eval_run.py failed, 6 budget reached, 7 the run stopped
at a usage limit or on an API error, 8 the run made no model request (often the network), 9 the CLI version
changed within the batch. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
METERS = ("cli_tokens", "streamed_tokens", "ai_credits")
FROM_META = (
    "plugin_sha256",
    "repo_dirty",
    "num_turns",
    "timed_out",
    "skill_calls",
    "calls",
    "other_python",
    "outside_paths",
    "temp_written",
)


class PlanError(Exception):
    """The plan file cannot be read or is incomplete."""


def load_plan(path: Path) -> dict[str, Any]:
    try:
        plan: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise PlanError(f"cannot read the plan {path}: {err}") from err
    if not isinstance(plan, dict):
        raise PlanError(f"the plan {path} is not a JSON object")
    missing = [key for key in ("agent", "model", "tasks", "arms", "runs", "budget", "out") if key not in plan]
    if missing:
        raise PlanError(f"the plan has no {', '.join(missing)}")
    if plan["budget"].get("meter") not in METERS:
        raise PlanError(f"budget.meter must be one of {', '.join(METERS)}")
    for alias, arm, rep in plan["runs"]:
        if alias not in plan["tasks"] or arm not in plan["arms"] or not isinstance(rep, int):
            raise PlanError(f"unknown task or arm, or a repetition that is not a number: {[alias, arm, rep]}")
    for name, arm in plan["arms"].items():
        if arm.get("condition") not in ("baseline", "skill"):
            raise PlanError(f"arm {name}: condition must be baseline or skill")
    if plan["agent"] == "claude" and not plan.get("max_tokens"):
        raise PlanError("a Claude Code plan needs max_tokens (eval_run.py would use its default of 1M)")
    return plan


def _path(plan_file: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else plan_file.parent / path


def read_rows(out: Path) -> list[dict[str, Any]]:
    if not out.is_file():
        return []
    return [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]


def is_done(rows: list[dict[str, Any]], alias: str, arm: str, rep: int) -> bool:
    return any(
        r.get("alias") == alias and r.get("arm") == arm and r.get("round") == rep and not r.get("stopped_early")
        for r in rows
    )


def used(rows: list[dict[str, Any]], meter: str, per_run: float) -> float:
    """The meter's total over the lines; a run without the value (no result event: a token limit or the timeout,
    often the most expensive runs) counts as per_run, a run that stopped early without it as 0."""
    total = 0.0
    for r in rows:
        value = r.get(meter)
        if isinstance(value, (int, float)):
            total += value
        elif not r.get("stopped_early"):
            total += per_run
    return total


def last_report(stdout: str) -> dict[str, Any]:
    """The JSON report that eval_run.py prints last."""
    start = stdout.rfind("\n{")
    text = stdout[start + 1 :] if start >= 0 else stdout
    report: dict[str, Any] = json.loads(text)
    if not isinstance(report, dict):
        raise TypeError("the last output of eval_run.py is not a JSON object")
    return report


def command(plan: dict[str, Any], plan_file: Path, alias: str, repo: Path, condition: str) -> list[str]:
    cmd = [
        sys.executable,
        str(repo / "tools" / "eval_run.py"),
        "--task",
        str(_path(plan_file, plan["tasks"][alias])),
        "--condition",
        condition,
        "--agent",
        plan["agent"],
        "--model",
        plan["model"],
        "--timeout",
        str(plan.get("timeout", 600)),
    ]
    if plan.get("home"):
        cmd += ["--home", str(_path(plan_file, plan["home"]))]
    if plan.get("reasoning_effort"):
        cmd += ["--reasoning-effort", plan["reasoning_effort"]]
    if plan.get("max_tokens"):
        cmd += ["--max-tokens", str(plan["max_tokens"])]
    return cmd


def row_for(report: dict[str, Any], plan: dict[str, Any], alias: str, arm: str, rep: int, repo: Path) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if report.get("meta") and Path(report["meta"]).is_file():
        meta = json.loads(Path(report["meta"]).read_text(encoding="utf-8"))
    sha = subprocess.run(  # noqa: S603  # read-only git call on the arm's checkout
        ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],  # noqa: S607  # git from PATH
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    return {
        "alias": alias,
        "round": rep,
        "arm": arm,
        "condition": plan["arms"][arm]["condition"],
        "model": plan["model"],
        "agent": plan["agent"],
        "run": report.get("run"),
        "repo_sha": meta.get("repo_sha") or sha or None,
        "valid": report.get("valid"),
        "stopped_early": report.get("stopped_early"),
        "cli_version": report.get("cli_version"),
        "graded": report.get("graded"),
        "success": report.get("success"),
        "score": report.get("score"),
        "tokens": report.get("cli_tokens"),
        "cli_tokens": report.get("cli_tokens"),
        "streamed_tokens": report.get("streamed_tokens"),
        "ai_credits": report.get("ai_credits"),
        "seconds": report.get("seconds"),
        **{key: meta.get(key) for key in FROM_META},
    }


def stop_code(row: dict[str, Any], rows: list[dict[str, Any]]) -> int:
    """The exit code a written row asks for: 0 to go on."""
    cause = row.get("stopped_early")
    if cause == "no model request":
        return 8
    if cause:
        return 7
    versions = {r.get("cli_version") for r in rows if r.get("cli_version") and not r.get("stopped_early")}
    return 9 if len(versions) > 1 else 0


def _say(text: str) -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def run_batch(plan_file: Path, *, dry_run: bool = False, show_scores: bool = False) -> int:
    plan = load_plan(plan_file)
    out = _path(plan_file, plan["out"])
    for alias, arm, rep in plan["runs"]:
        plan = load_plan(plan_file)  # the cap and the pause may change while the batch runs
        if alias not in plan["tasks"] or arm not in plan["arms"]:
            raise PlanError(f"the plan no longer has task {alias} or arm {arm}")
        rows = read_rows(out)
        if is_done(rows, alias, arm, rep):
            continue
        meter, cap, per_run = plan["budget"]["meter"], plan["budget"]["cap"], plan["budget"].get("per_run", 0)
        spent = used(rows, meter, per_run)
        _say(f"gate {alias} {arm} {rep}: {meter} used {spent:.1f} of {cap}")
        if dry_run:
            continue
        if plan.get("paused"):
            _say("STOP paused")
            return 3
        if spent + per_run > cap:
            _say("STOP budget")
            return 6
        arm_plan = plan["arms"][arm]
        repo = _path(plan_file, arm_plan["repo"]) if arm_plan.get("repo") else ROOT
        env = {
            **os.environ,
            **{key: str(value) for key, value in plan.get("env", {}).items()},
            "PYTHONPATH": f"{repo / 'shared' / 'scripts'}{os.pathsep}{repo / 'tools'}",
        }
        done = subprocess.run(  # noqa: S603  # eval_run.py of the arm's checkout
            command(plan, plan_file, alias, repo, arm_plan["condition"]),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            report = last_report(done.stdout)
        except (TypeError, ValueError):
            _say(f"STOP eval_run.py failed for {alias} {arm} {rep} (exit {done.returncode})")
            sys.stderr.write(done.stderr[-2000:])
            return 4
        row = row_for(report, plan, alias, arm, rep, repo)
        with out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
        if plan.get("drop_build_output") and report.get("meta"):
            shutil.rmtree(Path(report["meta"]).parent / "workspace" / "target", ignore_errors=True)
        shown = {key: row[key] for key in ("alias", "arm", "round", "valid", "stopped_early", meter, "seconds")}
        if show_scores:
            shown["score"] = row["score"]
        _say(json.dumps(shown))
        code = stop_code(row, [*rows, row])
        if code:
            _say(f"STOP {row.get('stopped_early') or 'cli_version changed'}")
            return code
    _say("DONE" if not dry_run else "DRY RUN")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run evaluation runs from a plan file.")
    parser.add_argument("plan", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="list the runs still to do and stop")
    parser.add_argument("--show-scores", action="store_true", help="print each run's score")
    args = parser.parse_args(argv)
    try:
        return run_batch(args.plan.resolve(), dry_run=args.dry_run, show_scores=args.show_scores)
    except PlanError as err:
        sys.stderr.write(f"{err}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
