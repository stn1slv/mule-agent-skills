"""Summarize evaluation result files: success, paired outcomes, tokens and time per condition.

Usage:
    python3 tools/eval_results.py RESULTS.jsonl [RESULTS.jsonl ...] [--json]

Each line of a result file is one run, as the batch scripts write it: `model`, `alias`
(the task), `round`, `condition` (`baseline` or `skill`), `success`, `valid`, `graded`,
`tokens` (this run's input, cache and output tokens) and `seconds`. `used_total` is the
running total of a batch, not the cost of one run, so it is never used.

A run counts when `valid` is true, `graded` is true (older batches without the field
count too), `success` is true or false, `alias` and `round` are set and `condition` is
`baseline` or `skill`. `model` may be missing in older batches of one model. Every other
record is listed separately with its tokens: `excluded` records (with their `note`),
invalid runs, runs that were not graded or have no result (for example an `error`
record), and incomplete records. A second
counted record in one file for the same model, task, round and condition is ambiguous:
the tool stops with exit code 2 and names it, instead of choosing one.

Runs are paired by model, task and round within one file. Each file is one batch, and
its round numbers say nothing about the rounds in another file. Token overhead is printed
three ways, because they differ: the ratio of the mean tokens, the mean of the paired
ratios and the median of the paired ratios. The sign test is two-sided and exact, on the
pairs that differ.

Output: a Markdown summary, or with --json the same numbers as JSON. Exit codes: 0 done,
2 usage error, unreadable file or ambiguous records. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from math import comb
from pathlib import Path
from typing import Any

CONDITIONS = ("baseline", "skill")


class ResultsError(Exception):
    """A result file cannot be read or holds ambiguous records."""


def load(paths: list[Path]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if len({p.resolve() for p in paths}) < len(paths):
        raise ResultsError("a result file is given twice")
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError as err:
            raise ResultsError(f"{path}: {err.strerror or err}") from err
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as err:
                raise ResultsError(f"{path}:{number}: not JSON ({err.msg})") from err
            if not isinstance(record, dict):
                raise ResultsError(f"{path}:{number}: not a JSON object")
            record["_source"] = f"{path.name}:{number}"
            record["_batch"] = str(path.resolve())
            records.append(record)
    return records


def _status(record: dict[str, Any]) -> str:
    if record.get("excluded"):
        return "excluded"
    if "error" in record:
        return "not graded"
    if record.get("valid") is not True:
        return "invalid"
    if record.get("graded", True) is not True or not isinstance(record.get("success"), bool):
        return "not graded"
    if record.get("alias") is None or record.get("round") is None or record.get("condition") not in CONDITIONS:
        return "incomplete"
    return "counted"


def _key(record: dict[str, Any]) -> tuple[str, str, str, str]:
    return (str(record.get("_batch")), str(record.get("model")), str(record.get("alias")), str(record.get("round")))


def split(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return the counted records and the others; stop on two counted records for one run."""
    counted: list[dict[str, Any]] = []
    others: list[dict[str, Any]] = []
    seen: dict[tuple[str, str, str, str, str], str] = {}
    for record in records:
        if _status(record) != "counted":
            others.append(record)
            continue
        key = (*_key(record), str(record.get("condition")))
        if key in seen:
            raise ResultsError(
                f"two counted records for model {key[1]}, task {key[2]}, round {key[3]}, condition {key[4]}: "
                f"{seen[key]} and {record['_source']}; mark one as excluded"
            )
        seen[key] = record["_source"]
        counted.append(record)
    return counted, others


def sign_test(wins: int, losses: int) -> float:
    """Two-sided exact sign test p-value for wins against losses (ties left out)."""
    n = wins + losses
    if n == 0:
        return 1.0
    tail = sum(comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n
    return float(min(1.0, 2 * tail))


def _stats(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    return {"mean": statistics.mean(values), "median": statistics.median(values)}


def summarize(counted: list[dict[str, Any]], others: list[dict[str, Any]]) -> dict[str, Any]:
    models = sorted({str(r.get("model")) for r in counted})
    result: dict[str, Any] = {"models": {}, "others": []}
    for model in models:
        rows = [r for r in counted if str(r.get("model")) == model]
        conditions: dict[str, Any] = {}
        for condition in CONDITIONS:
            runs = [r for r in rows if r.get("condition") == condition]
            conditions[condition] = {
                "runs": len(runs),
                "success": sum(1 for r in runs if r["success"]),
                "tokens": _stats([r["tokens"] for r in runs if isinstance(r.get("tokens"), (int, float))]),
                "seconds": _stats([r["seconds"] for r in runs if isinstance(r.get("seconds"), (int, float))]),
                "turns": _stats([r["num_turns"] for r in runs if isinstance(r.get("num_turns"), (int, float))]),
            }
        by_run: dict[tuple[str, str, str, str], dict[str, dict[str, Any]]] = {}
        for r in rows:
            by_run.setdefault(_key(r), {})[str(r.get("condition"))] = r
        pairs = [(v["baseline"], v["skill"]) for v in by_run.values() if "baseline" in v and "skill" in v]
        outcome = {"both": 0, "skill_only": 0, "baseline_only": 0, "neither": 0}
        ratios: list[float] = []
        more_tokens = 0
        fewer_tokens = 0
        token_pairs = 0
        for base, skill in pairs:
            name = {(True, True): "both", (False, True): "skill_only", (True, False): "baseline_only"}.get(
                (base["success"], skill["success"]), "neither"
            )
            outcome[name] += 1
            if isinstance(base.get("tokens"), (int, float)) and isinstance(skill.get("tokens"), (int, float)):
                token_pairs += 1
                more_tokens += skill["tokens"] > base["tokens"]
                fewer_tokens += skill["tokens"] < base["tokens"]
                if base["tokens"] > 0:
                    ratios.append(skill["tokens"] / base["tokens"])
        base_tokens = conditions["baseline"]["tokens"]
        skill_tokens = conditions["skill"]["tokens"]
        result["models"][model] = {
            "conditions": conditions,
            "pairs": len(pairs),
            "outcomes": outcome,
            "success_sign_test_p": sign_test(outcome["skill_only"], outcome["baseline_only"]),
            "token_overhead": {
                "ratio_of_means": skill_tokens["mean"] / base_tokens["mean"] - 1
                if base_tokens and skill_tokens and base_tokens["mean"]
                else None,
                "mean_of_paired_ratios": statistics.mean(ratios) - 1 if ratios else None,
                "median_of_paired_ratios": statistics.median(ratios) - 1 if ratios else None,
                "pairs_with_more_tokens": more_tokens,
                "pairs_with_tokens": token_pairs,
                "pairs_with_fewer_tokens": fewer_tokens,
                "sign_test_p": sign_test(more_tokens, fewer_tokens),
            },
        }
    for record in others:
        result["others"].append(
            {
                "source": record["_source"],
                "status": _status(record),
                "model": record.get("model"),
                "task": record.get("alias"),
                "round": record.get("round"),
                "condition": record.get("condition"),
                "tokens": record.get("tokens"),
                "note": record.get("note") or ("an error record without a result" if "error" in record else None),
            }
        )
    return result


def _k(value: float | None) -> str:
    return "n/a" if value is None else f"{value / 1000:.0f}k"


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:+.0f}%"


def _pair(stats: dict[str, float] | None, unit: str) -> str:
    if not stats:
        return "n/a"
    if unit == "k":
        return f"{_k(stats['mean'])} ({_k(stats['median'])})"
    return f"{stats['mean']:.0f}{unit} ({stats['median']:.1f}{unit})"


def markdown(summary: dict[str, Any]) -> str:
    lines: list[str] = []
    for model, data in summary["models"].items():
        base, skill = data["conditions"]["baseline"], data["conditions"]["skill"]
        lines += [
            f"## {model}",
            "",
            "| | Baseline | Skill |",
            "|---|---|---|",
            f"| Task success | {base['success']} of {base['runs']} | {skill['success']} of {skill['runs']} |",
            f"| Tokens per run, mean (median) | {_pair(base['tokens'], 'k')} | {_pair(skill['tokens'], 'k')} |",
            f"| Time per run, mean (median) | {_pair(base['seconds'], ' s')} | {_pair(skill['seconds'], ' s')} |",
            f"| Turns per run, mean (median) | {_pair(base['turns'], '')} | {_pair(skill['turns'], '')} |",
            "",
        ]
        o, t = data["outcomes"], data["token_overhead"]
        lines += [
            f"- Pairs: {data['pairs']}. Both passed {o['both']}, only the skill {o['skill_only']}, "
            f"only the baseline {o['baseline_only']}, neither {o['neither']}; "
            f"sign test p = {data['success_sign_test_p']:.3g}.",
            f"- Token overhead of the skill: {_pct(t['ratio_of_means'])} (ratio of means), "
            f"{_pct(t['mean_of_paired_ratios'])} (mean of paired ratios), "
            f"{_pct(t['median_of_paired_ratios'])} (median of paired ratios). "
            f"More tokens in {t['pairs_with_more_tokens']} of {t['pairs_with_tokens']} pairs, "
            f"fewer in {t['pairs_with_fewer_tokens']}; "
            f"sign test p = {t['sign_test_p']:.3g}.",
            "",
        ]
    if summary["others"]:
        lines += ["## Not counted", ""]
        for o in summary["others"]:
            note = f": {o['note']}" if o["note"] else ""
            lines.append(
                f"- {o['source']}, {o['status']}: model {o['model']}, task {o['task']}, round {o['round']}, "
                f"{o['condition']}, tokens {o['tokens'] if o['tokens'] is not None else 'unknown'}{note}"
            )
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize evaluation result files (JSONL).")
    parser.add_argument("files", nargs="+", type=Path, help="result files, one JSON object per line")
    parser.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    args = parser.parse_args(argv)
    try:
        counted, others = split(load(args.files))
    except ResultsError as err:
        sys.stderr.write(f"eval_results: {err}\n")
        return 2
    summary = summarize(counted, others)
    sys.stdout.write(json.dumps(summary, indent=2) + "\n" if args.json else markdown(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
