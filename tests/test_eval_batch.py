from __future__ import annotations

import json
import textwrap
from pathlib import Path
from typing import Any

import eval_batch
import eval_results
import pytest

FAKE_EVAL_RUN = textwrap.dedent(
    '''
    """Stands in for eval_run.py: one run folder, a meta.json and a report; FAKE_* variables pick the outcome."""
    import argparse, json, os, sys
    from pathlib import Path

    parser = argparse.ArgumentParser()
    for name in ("--task", "--condition", "--agent", "--model", "--timeout", "--home", "--reasoning-effort",
                 "--max-tokens"):
        parser.add_argument(name)
    args = parser.parse_args()
    if os.environ.get("FAKE_FAIL"):
        sys.exit("boom")
    alias = Path(args.task).name
    runs = Path(args.home) / "runs"
    run = runs / f"{alias}-{args.condition}-{len(list(runs.glob('*'))) if runs.is_dir() else 0}"
    (run / "workspace" / "target").mkdir(parents=True)
    stop = os.environ.get("FAKE_STOP") or None
    (run / "meta.json").write_text(json.dumps(
            {"plugin_sha256": "abc", "skill_calls": ["s"], "calls": {}, "repo_sha": "f00d", "repo_dirty": True}
        ))
    print("some log line")
    print(json.dumps({
        "run": run.name, "valid": True, "stopped_early": stop,
        "cli_version": os.environ.get("FAKE_VERSION", "1.0"), "cli_tokens": 0 if stop else 100,
        "streamed_tokens": 90, "seconds": 1.5, "success": True, "score": {"passed": 2, "total": 2},
        "graded": True, "meta": str(run / "meta.json"),
    }, indent=2))
    '''
)


@pytest.fixture
def batch(tmp_path):
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    (repo / "tools" / "eval_run.py").write_text(FAKE_EVAL_RUN, encoding="utf-8")
    plan = {
        "agent": "claude",
        "model": "m",
        "max_tokens": 1000,
        "home": str(tmp_path / "home"),
        "tasks": {"T1": str(tmp_path / "tasks" / "T1"), "T2": str(tmp_path / "tasks" / "T2")},
        "arms": {"none": {"condition": "baseline", "repo": str(repo)}, "plug": {"condition": "skill", "repo": "repo"}},
        "runs": [["T1", "plug", 1], ["T1", "none", 1], ["T2", "plug", 1]],
        "budget": {"meter": "cli_tokens", "cap": 1000, "per_run": 100},
        "out": "results.jsonl",
        "drop_build_output": True,
    }
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


def rows(plan_file: Path) -> list[dict[str, Any]]:
    return eval_batch.read_rows(plan_file.parent / "results.jsonl")


def edit(plan_file: Path, **changes: object) -> None:
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    for key, value in changes.items():
        if key == "cap":
            plan["budget"]["cap"] = value
        else:
            plan[key] = value
    plan_file.write_text(json.dumps(plan), encoding="utf-8")


def test_runs_in_the_plan_order_and_writes_result_lines(batch, capsys):
    assert eval_batch.run_batch(batch) == 0
    written = rows(batch)
    assert [(r["alias"], r["arm"], r["round"], r["condition"]) for r in written] == [
        ("T1", "plug", 1, "skill"),
        ("T1", "none", 1, "baseline"),
        ("T2", "plug", 1, "skill"),
    ]
    first = written[0]
    assert (first["tokens"], first["streamed_tokens"], first["plugin_sha256"], first["skill_calls"]) == (
        100,
        90,
        "abc",
        ["s"],
    )
    assert (first["repo_sha"], first["repo_dirty"]) == ("f00d", True)  # from meta.json, not the batch's checkout
    assert "score" not in capsys.readouterr().out  # blind unless --show-scores
    runs = batch.parent / "home" / "runs"
    assert not any((run / "workspace" / "target").exists() for run in runs.iterdir())  # build output dropped


def test_a_second_start_skips_done_runs(batch, capsys):
    edit(batch, runs=[["T1", "plug", 1]])
    assert eval_batch.run_batch(batch) == 0
    edit(batch, runs=[["T1", "plug", 1], ["T1", "none", 1]])
    assert eval_batch.run_batch(batch, dry_run=True) == 0
    assert "gate T1 plug 1" not in capsys.readouterr().out.split("DONE")[-1]
    assert eval_batch.run_batch(batch) == 0
    assert len(rows(batch)) == 2


def test_budget_stops_before_a_run_and_a_raised_cap_continues(batch):
    edit(batch, cap=250)
    assert eval_batch.run_batch(batch) == 6
    assert len(rows(batch)) == 2  # 0 + 100 and 100 + 100 fit, 200 + 100 does not
    edit(batch, cap=1000)
    assert eval_batch.run_batch(batch) == 0
    assert len(rows(batch)) == 3


def test_paused_plan_stops_before_the_next_run(batch):
    edit(batch, paused=True)
    assert eval_batch.run_batch(batch) == 3
    assert rows(batch) == []


def test_a_run_without_a_model_request_stops_and_runs_again_later(batch, monkeypatch):
    monkeypatch.setenv("FAKE_STOP", "no model request")
    assert eval_batch.run_batch(batch) == 8
    assert rows(batch)[0]["stopped_early"] == "no model request"
    monkeypatch.delenv("FAKE_STOP")
    assert eval_batch.run_batch(batch) == 0
    assert [r["stopped_early"] for r in rows(batch)] == ["no model request", None, None, None]


def test_usage_limit_stops_the_batch(batch, monkeypatch):
    monkeypatch.setenv("FAKE_STOP", "usage limit")
    assert eval_batch.run_batch(batch) == 7


def test_a_new_cli_version_stops_the_batch(batch, monkeypatch):
    edit(batch, runs=[["T1", "plug", 1]])
    assert eval_batch.run_batch(batch) == 0
    edit(batch, runs=[["T1", "plug", 1], ["T1", "none", 1]])
    monkeypatch.setenv("FAKE_VERSION", "2.0")
    assert eval_batch.run_batch(batch) == 9
    assert len(rows(batch)) == 2


def test_a_failed_eval_run_stops_without_a_line(batch, monkeypatch):
    monkeypatch.setenv("FAKE_FAIL", "1")
    assert eval_batch.run_batch(batch) == 4
    assert rows(batch) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"runs": [["T9", "plug", 1]]}, "unknown task"),
        ({"budget": {"meter": "dollars", "cap": 1}}, "budget.meter"),
        ({"arms": {"plug": {"condition": "other"}, "none": {"condition": "baseline"}}}, "condition"),
    ],
)
def test_plan_errors_exit_2(batch, change, message, capsys):
    plan = json.loads(batch.read_text(encoding="utf-8"))
    plan.update(change)
    batch.write_text(json.dumps(plan), encoding="utf-8")
    assert eval_batch.main([str(batch)]) == 2
    assert message in capsys.readouterr().err


def test_a_run_without_its_meter_counts_as_a_full_run():
    early = {"cli_tokens": None, "stopped_early": "no model request"}
    lines: list[dict[str, Any]] = [{"cli_tokens": 100}, {"cli_tokens": None}, early]
    assert eval_batch.used(lines, "cli_tokens", 300) == 400


def test_a_claude_plan_needs_max_tokens(batch, capsys):
    plan = json.loads(batch.read_text(encoding="utf-8"))
    del plan["max_tokens"]
    batch.write_text(json.dumps(plan), encoding="utf-8")
    assert eval_batch.main([str(batch)]) == 2
    assert "max_tokens" in capsys.readouterr().err


def test_eval_results_reads_the_result_file(batch, capsys):
    edit(batch, runs=[["T1", "plug", 1], ["T1", "none", 1]])
    assert eval_batch.run_batch(batch) == 0
    capsys.readouterr()
    assert eval_results.main([str(batch.parent / "results.jsonl"), "--json"]) == 0
    assert '"pairs": 1' in capsys.readouterr().out


def test_two_skill_arms_in_one_file_are_ambiguous_for_eval_results(batch, capsys):
    plan = json.loads(batch.read_text(encoding="utf-8"))
    plan["arms"]["other"] = {"condition": "skill", "repo": "repo"}
    plan["runs"] = [["T1", "plug", 1], ["T1", "other", 1]]
    batch.write_text(json.dumps(plan), encoding="utf-8")
    assert eval_batch.run_batch(batch) == 0
    assert eval_results.main([str(batch.parent / "results.jsonl")]) == 2  # split the file by arm first
