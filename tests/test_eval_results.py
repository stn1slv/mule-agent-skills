from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import eval_results
import pytest


def run(alias: str, condition: str, success: bool, tokens: int, **extra: object) -> dict[str, object]:
    record: dict[str, object] = {
        "model": "m",
        "alias": alias,
        "round": 1,
        "condition": condition,
        "success": success,
        "valid": True,
        "graded": True,
        "tokens": tokens,
        "seconds": 100.0,
        "num_turns": 10,
        "used_total": 10_000_000,  # a batch's running total, never a run's cost
    }
    record.update(extra)
    return record


def write(tmp_path: Path, records: list[dict[str, object]], name: str = "results.jsonl") -> Path:
    path = tmp_path / name
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def summary(tmp_path: Path, records: list[dict[str, object]]) -> dict[str, Any]:
    counted, others = eval_results.split(eval_results.load([write(tmp_path, records)]))
    return eval_results.summarize(counted, others)


def test_success_pairs_and_token_overhead(tmp_path):
    data = summary(
        tmp_path,
        [
            run("X1", "baseline", True, 100),
            run("X1", "skill", True, 200),
            run("X2", "baseline", False, 300),
            run("X2", "skill", True, 300),
        ],
    )["models"]["m"]
    assert data["conditions"]["baseline"]["success"] == 1
    assert data["conditions"]["skill"]["success"] == 2
    assert data["outcomes"] == {"both": 1, "skill_only": 1, "baseline_only": 0, "neither": 0}
    overhead = data["token_overhead"]
    assert overhead["ratio_of_means"] == pytest.approx(250 / 200 - 1)  # not the paired ratios
    assert overhead["mean_of_paired_ratios"] == pytest.approx((2.0 + 1.0) / 2 - 1)
    assert overhead["pairs_with_more_tokens"] == 1
    assert overhead["pairs_with_tokens"] == 2


def test_records_that_do_not_count_are_listed_with_their_tokens(tmp_path):
    data = summary(
        tmp_path,
        [
            run("X1", "baseline", True, 100),
            run("X1", "skill", True, 200),
            run("X1", "baseline", False, 900, excluded=True, note="extra rerun"),
            run("X2", "skill", False, 50, valid=False),
            {"model": "m", "alias": "X3", "round": 1, "condition": "skill", "error": True, "used_total": 5},
        ],
    )
    assert data["models"]["m"]["conditions"]["baseline"]["runs"] == 1
    others = {(o["task"], o["status"]): o for o in data["others"]}
    assert others[("X1", "excluded")]["tokens"] == 900
    assert others[("X1", "excluded")]["note"] == "extra rerun"
    assert others[("X2", "invalid")]["tokens"] == 50
    assert others[("X3", "not graded")]["tokens"] is None  # used_total is not a run's tokens


def test_only_complete_valid_graded_records_count(tmp_path):
    data = summary(
        tmp_path,
        [
            run("X1", "baseline", True, 100, graded=None),
            run("X2", "baseline", True, 100, valid=None),
            run("X3", "plugin", True, 100),
            run("X4", "baseline", True, 100, round=None),
            {k: v for k, v in run("X5", "baseline", True, 100).items() if k != "graded"},  # an older batch
        ],
    )
    assert data["models"]["m"]["conditions"]["baseline"]["runs"] == 1
    statuses = {o["task"]: o["status"] for o in data["others"]}
    assert statuses == {"X1": "not graded", "X2": "invalid", "X3": "incomplete", "X4": "incomplete"}


def test_equal_tokens_are_ties_in_the_sign_test(tmp_path):
    records = [run(f"X{i}", c, True, 100) for i in range(10) for c in ("baseline", "skill")]
    overhead = summary(tmp_path, records)["models"]["m"]["token_overhead"]
    assert overhead["pairs_with_more_tokens"] == overhead["pairs_with_fewer_tokens"] == 0
    assert overhead["sign_test_p"] == 1.0


def test_two_counted_records_for_one_run_stop_the_tool(tmp_path, capsys):
    path = write(tmp_path, [run("X1", "skill", True, 1), run("X1", "skill", False, 2)])
    assert eval_results.main([str(path)]) == 2
    assert "two counted records" in capsys.readouterr().err


def test_each_file_has_its_own_rounds(tmp_path):
    first = write(tmp_path, [run("X1", "baseline", True, 100), run("X1", "skill", True, 200)], "a.jsonl")
    second = write(tmp_path, [run("X1", "baseline", False, 100), run("X1", "skill", True, 400)], "b.jsonl")
    counted, others = eval_results.split(eval_results.load([first, second]))
    data = eval_results.summarize(counted, others)["models"]["m"]
    assert data["pairs"] == 2
    assert data["outcomes"] == {"both": 1, "skill_only": 1, "baseline_only": 0, "neither": 0}
    assert data["token_overhead"]["mean_of_paired_ratios"] == pytest.approx(2.0)


def test_a_line_that_is_not_json_is_named(tmp_path, capsys):
    path = tmp_path / "bad.jsonl"
    path.write_text('{"model": "m"}\nnot json\n', encoding="utf-8")
    assert eval_results.main([str(path)]) == 2
    assert "bad.jsonl:2" in capsys.readouterr().err


def test_sign_test_is_two_sided_and_exact():
    assert eval_results.sign_test(0, 0) == 1.0
    assert eval_results.sign_test(5, 4) == 1.0
    assert eval_results.sign_test(19, 8) == pytest.approx(0.0522, abs=1e-4)
    assert eval_results.sign_test(9, 0) == pytest.approx(2 / 512)


def test_markdown_and_json_output(tmp_path, capsys):
    path = write(tmp_path, [run("X1", "baseline", True, 100_000), run("X1", "skill", True, 150_000)])
    assert eval_results.main([str(path)]) == 0
    text = capsys.readouterr().out
    assert "| Task success | 1 of 1 | 1 of 1 |" in text
    assert "+50% (ratio of means)" in text
    assert eval_results.main([str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["models"]["m"]["pairs"] == 1


def test_one_file_given_twice_stops_the_tool(tmp_path, capsys):
    path = write(tmp_path, [run("X1", "baseline", True, 100), run("X1", "skill", True, 200)])
    (tmp_path / "link.jsonl").symlink_to(path)
    assert eval_results.main([str(path), str(tmp_path / "link.jsonl")]) == 2
    assert "given twice" in capsys.readouterr().err


def test_a_run_that_stopped_early_is_listed_apart(tmp_path):
    result = summary(
        tmp_path,
        [run("a", "baseline", True, 100), run("a", "skill", False, 0, stopped_early="usage limit")],
    )
    assert result["models"]["m"]["conditions"]["skill"]["runs"] == 0
    assert [(o["status"], o["note"]) for o in result["others"]] == [("stopped early", "usage limit")]


def test_mixed_claude_code_versions_in_one_file_are_reported(tmp_path):
    records = [
        run("a", "baseline", True, 100, cli_version="2.1.337"),
        run("a", "skill", True, 120, cli_version="2.1.340"),
    ]
    result = summary(tmp_path, records)
    assert result["mixed_cli_versions"] == {"results.jsonl": ["2.1.337", "2.1.340"]}
    assert "mixes Claude Code versions" in eval_results.markdown(result)
    same = summary(
        tmp_path, [run("a", "baseline", True, 100, cli_version="v"), run("a", "skill", True, 1, cli_version="v")]
    )
    assert same["mixed_cli_versions"] == {}


def test_the_count_metric_is_summarized_per_condition_and_pair(tmp_path):
    records = [
        run("a", "baseline", True, 100, score={"passed": 5, "total": 10}),
        run("a", "skill", True, 100, score={"passed": 8, "total": 10}),
        run("b", "baseline", True, 100, score={"passed": 4, "total": 4}),
        run("b", "skill", False, 100, score={"passed": 4, "total": 4}),
    ]
    score = summary(tmp_path, records)["models"]["m"]["score"]
    assert score["conditions"]["baseline"]["mean"] == pytest.approx(0.75)
    assert score["conditions"]["skill"]["mean"] == pytest.approx(0.9)
    assert (score["pairs"], score["skill_higher"], score["skill_lower"], score["equal"]) == (2, 1, 0, 1)
    assert score["mean_difference"] == pytest.approx(0.15)
    plain = summary(tmp_path, [run("a", "baseline", True, 100), run("a", "skill", True, 100)])
    assert plain["models"]["m"]["score"] is None
