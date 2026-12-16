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
record), runs with a `stopped_early` cause (set by eval_run.py: a usage
limit, an API error or no model request; such a run is run again, not
counted), and incomplete records. When the counted runs of one file name more
than one `cli_version`, the summary warns: a round should run on one Claude
Code version. A record may carry `score` (`passed` and `total`, the count metric
of eval_grade.py: hidden tests passed, or mutants killed); the summary then
also gives the mean share per condition and the paired differences. A second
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
    if record.get("stopped_early"):
        return "stopped early"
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


def _fraction(record: dict[str, Any]) -> float | None:
    """The count metric of a run as a fraction: score.passed of score.total, or None without a score."""
    score = record.get("score")
    if not isinstance(score, dict):
        return None
    passed, total = score.get("passed"), score.get("total")
    if not isinstance(passed, int) or not isinstance(total, int) or total <= 0:
        return None
    return passed / total


def score_summary(pairs: list[tuple[dict[str, Any], dict[str, Any]]], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The count metric per condition and per pair, for runs whose records carry a score."""
    per_condition = {}
    for condition in CONDITIONS:
        values = [f for r in rows if r.get("condition") == condition and (f := _fraction(r)) is not None]
        per_condition[condition] = {"runs": len(values), "mean": statistics.mean(values) if values else None}
    differences = [
        fs - fb for base, skill in pairs if (fb := _fraction(base)) is not None and (fs := _fraction(skill)) is not None
    ]
    higher = sum(1 for d in differences if d > 0)
    lower = sum(1 for d in differences if d < 0)
    return {
        "conditions": per_condition,
        "pairs": len(differences),
        "skill_higher": higher,
        "skill_lower": lower,
        "equal": len(differences) - higher - lower,
        "mean_difference": statistics.mean(differences) if differences else None,
        "sign_test_p": sign_test(higher, lower),
    }


def summarize(counted: list[dict[str, Any]], others: list[dict[str, Any]]) -> dict[str, Any]:
    models = sorted({str(r.get("model")) for r in counted})
    result: dict[str, Any] = {"models": {}, "others": [], "mixed_cli_versions": {}}
    for batch in sorted({str(r.get("_batch")) for r in counted}):
        versions = sorted({str(r["cli_version"]) for r in counted if r.get("_batch") == batch and r.get("cli_version")})
        if len(versions) > 1:
            result["mixed_cli_versions"][Path(batch).name] = versions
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
            "score": score_summary(pairs, rows) if any(_fraction(r) is not None for r in rows) else None,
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
                "note": record.get("note")
                or ("an error record without a result" if "error" in record else None)
                or (str(record["stopped_early"]) if record.get("stopped_early") else None),
            }
        )
    return result


def _k(value: float | None) -> str:
    return "n/a" if value is None else f"{value / 1000:.0f}k"


def _share(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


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
        sc = data["score"]
        if sc:
            means = {c: sc["conditions"][c]["mean"] for c in CONDITIONS}
            lines += [
                f"- Count metric (score passed of total), mean: baseline {_share(means['baseline'])}, "
                f"skill {_share(means['skill'])}. Pairs: {sc['pairs']}; the skill higher in {sc['skill_higher']}, "
                f"lower in {sc['skill_lower']}, equal in {sc['equal']}; mean difference "
                f"{_share(sc['mean_difference'])}; sign test p = {sc['sign_test_p']:.3g}.",
                "",
            ]
    for name, versions in summary["mixed_cli_versions"].items():
        lines += [f"Warning: {name} mixes Claude Code versions in its counted runs: {', '.join(versions)}.", ""]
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
