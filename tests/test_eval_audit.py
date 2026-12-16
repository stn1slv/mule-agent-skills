from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import eval_audit

SECRET = "MARKER-7f3a"  # stands for a reserved prompt, a command line or a file content


def usage(context: int, output: int = 1) -> dict[str, int]:
    return {
        "input_tokens": 1,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": context - 1,
        "output_tokens": output,
    }


def request(msg_id: str, context: int, calls: list[tuple[str, str, dict[str, Any]]]) -> dict[str, Any]:
    content = [{"type": "tool_use", "id": cid, "name": name, "input": args} for cid, name, args in calls]
    return {"type": "assistant", "message": {"id": msg_id, "usage": usage(context), "content": content}}


def result(cid: str, text: str, error: bool = False) -> dict[str, Any]:
    return {
        "type": "user",
        "message": {"content": [{"type": "tool_result", "tool_use_id": cid, "content": text, "is_error": error}]},
    }


def make_run(
    tmp_path: Path,
    events: list[dict[str, Any]],
    name: str = "run-skill",
    condition: str = "skill",
    meta: dict[str, Any] | None = None,
) -> Path:
    run = tmp_path / name
    skill = run / "build" / "claude-plugin" / "skills" / "mule-flows"
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text("skill", encoding="utf-8")
    (skill / "references" / "http-and-apikit.md").write_text("reference", encoding="utf-8")
    tokens = 0
    seen: dict[str, int] = {}
    for event in events:
        if event["type"] == "assistant":
            seen[event["message"]["id"]] = sum(event["message"]["usage"].values())
    tokens = sum(seen.values())
    (run / "meta.json").write_text(
        json.dumps({"condition": condition, "seconds": 10.0, "streamed_tokens": tokens, **(meta or {})}),
        encoding="utf-8",
    )
    (run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return run


def scripted_events(run_dir: Path) -> list[dict[str, Any]]:
    ref = str(run_dir / "build" / "claude-plugin" / "skills" / "mule-flows" / "references" / "http-and-apikit.md")
    lint = f"python3 {run_dir}/build/claude-plugin/skills/mule-flows/scripts/mule_lint.py --project {SECRET}"
    return [
        {"type": "user", "message": {"content": f"Implement {SECRET}"}},
        request("m1", 1000, [("t1", "Skill", {"skill": "mule-agent-skills:mule-flows"})]),
        result("t1", "Launching skill"),
        request("m2", 1500, [("t2", "Read", {"file_path": ref}), ("t3", "Read", {"file_path": f"/ws/{SECRET}.xml"})]),
        result("t2", "x" * 300),
        result("t3", "y" * 100),
        request("m3", 2100, [("t4", "Bash", {"command": lint})]),
        result("t4", '{"status": "clean"}'),
        request("m4", 2200, [("t5", "Bash", {"command": lint})]),
        result("t5", '{"status": "clean"}'),
        request("m5", 2300, [("t6", "Edit", {"file_path": f"/ws/{SECRET}.xml"})]),
        result("t6", "ok"),
        request("m6", 2400, [("t7", "Bash", {"command": f"{SECRET}-tool --flag {SECRET}"})]),
        result("t7", "done"),
        request("m7", 2500, []),
    ]


def test_usage_is_counted_once_per_message_and_reconciled(tmp_path):
    run = tmp_path / "run-skill"
    events = scripted_events(run)
    events.insert(2, request("m1", 1000, []))  # a second event of the same message
    audited = eval_audit.audit_run(make_run(tmp_path, events))
    assert audited["reconciled"]
    assert audited["requests"] == 7
    assert audited["first_context"] == 1000


def test_growth_is_split_by_result_size_and_costed_by_later_requests(tmp_path):
    run = tmp_path / "run-skill"
    audited = eval_audit.audit_run(make_run(tmp_path, scripted_events(run)))
    # m2 -> m3 grew by 600: the reference read had 300 characters, the workspace read 100
    assert audited["growth"]["skill file read"] == round(600 * 301 / 402)
    assert audited["growth"]["workspace read"] == round(600 * 101 / 402)
    # that growth is sent again by m3 to m7: five later requests
    assert audited["cost"]["after skill file read"] == round(600 * 301 / 402 * 5)
    assert audited["cost"]["first context, every request"] == 1000 * 7


def test_an_unchanged_rerun_is_counted_and_an_edit_resets_it(tmp_path):
    run = tmp_path / "run-skill"
    audited = eval_audit.audit_run(make_run(tmp_path, scripted_events(run)))
    assert audited["checks"] == {"runs": 2, "unchanged_reruns": 1, "recovery_reruns": 0}
    assert audited["details"]["check: mule_lint"] == 2
    assert audited["details"]["skill file read: mule-flows/references/http-and-apikit.md"] == 1


def test_a_rerun_after_a_failure_is_recovery(tmp_path):
    lint = "python3 x/mule_lint.py --project ."
    events = [
        request("m1", 100, [("t1", "Bash", {"command": lint})]),
        result("t1", "errors", error=True),
        request("m2", 200, [("t2", "Bash", {"command": lint})]),
        result("t2", "errors", error=True),
        request("m3", 300, []),
    ]
    assert eval_audit.audit_run(make_run(tmp_path, events))["checks"]["recovery_reruns"] == 1


def test_no_prompt_command_path_or_task_id_reaches_the_output(tmp_path, capsys):
    run = tmp_path / f"{SECRET}-skill-20261204"  # the runner puts the task id into the folder name
    plugin = run / "build" / "claude-plugin" / "skills"
    events = [
        *scripted_events(run),
        request("m8", 2600, [("t8", "Skill", {"skill": f"mule-agent-skills:{SECRET}"})]),
        request("m9", 2700, [("t9", "Read", {"file_path": f"{plugin}/mule-flows/references/{SECRET}.md"})]),
        request("m10", 2800, [("t10", "Read", {"file_path": f"{plugin}/../../../{SECRET}/skills/a.md"})]),
        request("m11", 2900, [("t11", SECRET, {})]),
    ]
    path = make_run(tmp_path, events, name=run.name, meta={"foreign_context": [SECRET]})
    out = tmp_path / "runs.jsonl"
    assert eval_audit.main([str(path), "--runs-out", str(out), "--json"]) == 0
    assert eval_audit.main([str(path)]) == 0
    (path / "meta.json").write_text("{", encoding="utf-8")
    assert eval_audit.main([str(path)]) == 2
    captured = capsys.readouterr()
    exported = out.read_text(encoding="utf-8")
    assert SECRET not in captured.out + captured.err + exported
    for safe in ("other command: other", "skill load: other", "other tool: other", "skill file read: plugin"):
        assert f'"{safe}"' in exported


def test_runs_are_labelled_from_the_result_record_one_to_one(tmp_path):
    run = tmp_path / "run-skill"
    audited = eval_audit.audit_run(make_run(tmp_path, scripted_events(run)))
    record = {
        "condition": "skill",
        "seconds": 10.0,
        "tokens": audited["streamed_tokens"],
        "alias": "X1",
        "round": 1,
        "success": True,
    }
    results = tmp_path / "batch.jsonl"
    results.write_text(json.dumps(record) + "\n" + json.dumps({**record, "alias": "X2"}) + "\n", encoding="utf-8")
    assert eval_audit.label_runs([audited], [results]) == [f"{audited['run']}: 2 result records match"]
    results.write_text(json.dumps(record) + "\n", encoding="utf-8")
    assert eval_audit.label_runs([audited], [results]) == []
    assert audited["alias"] == "X1"
    assert audited["batch"] == "batch"


def check_events(*steps: tuple[str, str, bool | None]) -> list[dict[str, Any]]:
    """Requests that each make one Bash call; a result of None means the call has no result."""
    events: list[dict[str, Any]] = []
    for number, (command, text, error) in enumerate(steps, 1):
        events.append(request(f"m{number}", 100 * number, [(f"t{number}", "Bash", {"command": command})]))
        if error is not None:
            events.append(result(f"t{number}", text, error))
    events.append(request("end", 100 * (len(steps) + 1), []))
    return events


LINT = "python3 x/mule_lint.py --project ."
REFUSED = "Permission to use Bash has been denied."


def test_a_refused_check_makes_its_retry_a_recovery(tmp_path):
    events = check_events((LINT, "ok", False), (LINT, REFUSED, True), (LINT, "ok", False))
    audited = eval_audit.audit_run(make_run(tmp_path, events))
    assert audited["checks"] == {"runs": 2, "unchanged_reruns": 0, "recovery_reruns": 1}
    assert audited["calls"]["refused"] == 1
    assert "refused" in audited["growth"]


def test_a_check_without_a_result_is_not_a_pass(tmp_path):
    events = check_events((LINT, "", None), (LINT, "ok", False))
    assert eval_audit.audit_run(make_run(tmp_path, events))["checks"]["unchanged_reruns"] == 0


def test_a_chained_check_and_a_read_script_are_not_unchanged_reruns(tmp_path):
    chained = LINT + "; touch changed.xml"
    events = check_events((chained, "ok", False), (chained, "ok", False), ("cat x/mule_lint.py", "code", False))
    audited = eval_audit.audit_run(make_run(tmp_path, events))
    assert audited["checks"] == {"runs": 2, "unchanged_reruns": 0, "recovery_reruns": 0}
    assert audited["calls"]["other command"] == 1


def test_a_repeated_tool_block_is_counted_once(tmp_path):
    events = check_events((LINT, "ok", False), (LINT, "errors", True))
    events.insert(1, events[0])  # the same message and call again
    audited = eval_audit.audit_run(make_run(tmp_path, events))
    assert audited["reconciled"]
    assert audited["checks"] == {"runs": 2, "unchanged_reruns": 1, "recovery_reruns": 0}


def test_a_run_whose_context_shrinks_is_left_out_of_the_breakdown(tmp_path):
    events = [request("m1", 1000, []), request("m2", 2000, []), request("m3", 500, [])]
    audited = eval_audit.audit_run(make_run(tmp_path, events))
    assert audited["reconciled"]
    assert audited["left_out"]
    assert eval_audit.aggregate([audited]) == {}


def test_one_result_record_labels_only_one_run_and_unmatched_runs_are_left_out(tmp_path):
    events = check_events((LINT, "ok", False))
    first = eval_audit.audit_run(make_run(tmp_path, events, name="a"))
    second = eval_audit.audit_run(make_run(tmp_path, events, name="b"))
    record = {"condition": "skill", "seconds": 10.0, "tokens": first["streamed_tokens"], "alias": "X1", "round": 1}
    results = tmp_path / "batch.jsonl"
    results.write_text(json.dumps(record) + "\n", encoding="utf-8")
    problems = eval_audit.label_runs([first, second], [results])
    assert problems == [f"{second['run']}: the result record of {first['run']} matches it too"]
    assert list(eval_audit.aggregate([first, second])) == ["batch skill"]
    assert eval_audit.aggregate([first, second])["batch skill"]["runs"] == 1


def test_a_run_folder_given_twice_stops_the_tool(tmp_path, capsys):
    path = make_run(tmp_path, check_events((LINT, "ok", False)))
    assert eval_audit.main([str(path), str(path)]) == 2
    assert "given twice" in capsys.readouterr().err


def test_only_python_running_a_check_script_is_a_check(tmp_path):
    texts = [
        "echo python3 x/mule_lint.py",
        'grep "python3 x/mule_lint.py" a.txt',
        "python3 -c 'print(\"mule_lint.py\")'",
        "echo ';' python3 x/mule_lint.py",
        "echo > python3 x/mule_lint.py",
        "python3 -c'print(1)' x/mule_lint.py",
        "echo mvn test",
        "echo \\; python3 x/mule_lint.py",
        "echo \\; mvn test",
        "cat <<'EOF'\npython3 x/mule_lint.py\nEOF",
    ]
    events = check_events(*[(t, "ok", False) for t in texts + texts])
    audited = eval_audit.audit_run(make_run(tmp_path, events))
    assert audited["checks"]["runs"] == 0
    assert audited["calls"] == {"other command": 20}
    ran = check_events(
        ("cd x && PYTHONPATH=a python3 -B x/mule_lint.py --project .", "ok", False),
        ("python3 x/dw_run.py --script 'a; b | c' | head", "ok", False),  # separators inside quotes
        ("python3 x/mule_lint.py \\\n  --project .", "ok", False),  # any backslash: unknown
        ("python3 x/munit_run.py --test my\\ test.xml", "ok", False),  # but an escaped space is read
        ("echo a#b; python3 x/mule_lint.py .", "ok", False),  # "#" inside a word is no comment
        ("echo a # python3 x/mule_lint.py .", "ok", False),  # but at the start of a word it is
    )
    assert eval_audit.audit_run(make_run(tmp_path, ran, name="b"))["checks"]["runs"] == 4


def test_a_chained_command_of_any_kind_clears_the_state(tmp_path):
    conventions = "python3 x/conventions.py --project .; touch changed.xml"
    events = check_events((LINT, "ok", False), (conventions, "ok", False), (LINT, "ok", False))
    audited = eval_audit.audit_run(make_run(tmp_path, events))
    assert audited["calls"]["conventions"] == 1
    assert audited["checks"] == {"runs": 2, "unchanged_reruns": 0, "recovery_reruns": 0}


def test_two_checks_of_one_request_are_not_a_rerun(tmp_path):
    events = [
        request("m1", 100, [("t1", "Bash", {"command": LINT}), ("t2", "Bash", {"command": LINT})]),
        result("t1", "ok"),
        result("t2", "ok"),
        request("m2", 200, []),
    ]
    audited = eval_audit.audit_run(make_run(tmp_path, events))
    assert audited["checks"] == {"runs": 2, "unchanged_reruns": 0, "recovery_reruns": 0}


def test_a_relative_run_path_and_a_link_out_of_the_plugin(tmp_path, monkeypatch):
    run = tmp_path / "run-skill"
    references = run / "build" / "claude-plugin" / "skills" / "mule-flows" / "references"
    link = references / f"{SECRET}.md"
    events = [
        request("m1", 100, [("t1", "Read", {"file_path": str(references / "http-and-apikit.md")})]),
        request("m2", 200, [("t2", "Read", {"file_path": str(link)})]),
        request("m3", 300, []),
    ]
    path = make_run(tmp_path, events)
    (run / "workspace").mkdir()
    (run / "workspace" / "a.xml").write_text("x", encoding="utf-8")
    link.symlink_to(run / "workspace" / "a.xml")
    monkeypatch.chdir(tmp_path)
    relative = eval_audit.audit_run(Path(path.name))
    assert relative["details"] == {"skill file read: mule-flows/references/http-and-apikit.md": 1}
    assert relative["calls"] == {"skill file read": 1, "workspace read": 1}
    assert relative["details"] == eval_audit.audit_run(path)["details"]


def test_a_failed_write_does_not_show_the_output_path(tmp_path, capsys):
    path = make_run(tmp_path, check_events((LINT, "ok", False)), name=f"{SECRET}-skill-20261204")
    assert eval_audit.main([str(path), "--runs-out", str(path / "missing" / "audit.jsonl")]) == 2
    err = capsys.readouterr().err
    assert "cannot write" in err
    assert SECRET not in err


def test_the_skill_text_the_cli_injects_counts_for_the_skill_call(tmp_path):
    workspace_read = "/ws/a.xml"
    events = [
        request(
            "m1",
            1000,
            [("t1", "Skill", {"skill": "mule-agent-skills:mule-flows"}), ("t2", "Read", {"file_path": workspace_read})],
        ),
        result("t1", "Launching skill"),
        result("t2", "y" * 99),
        {"type": "user", "isMeta": True, "message": {"content": [{"type": "text", "text": "s" * 900}]}},
        request("m2", 2000, []),
    ]
    audited = eval_audit.audit_run(make_run(tmp_path, events))
    # 1000 of growth split 915 (15 + 900 + 1) against 100 (99 + 1), not by the 15-character tool result alone
    assert audited["growth"]["skill load"] == round(1000 * 916 / 1016)
    assert audited["growth"]["workspace read"] == round(1000 * 100 / 1016)


def test_injected_texts_go_to_parallel_skill_calls_in_order(tmp_path):
    meta = {"type": "user", "isMeta": True}
    events = [
        request(
            "m1",
            1000,
            [
                ("t1", "Skill", {"skill": "mule-agent-skills:mule-flows"}),
                ("t2", "Skill", {"skill": "mule-agent-skills:mule-flows"}),
            ],
        ),
        result("t1", "a"),
        {**meta, "message": {"content": [{"type": "text", "text": "s" * 98}]}},
        result("t2", "b"),
        {**meta, "message": {"content": "s" * 198}},
        request("m2", 1300, []),
    ]
    audited = eval_audit.audit_run(make_run(tmp_path, events))
    # 1 + 98 + 1 and 1 + 198 + 1: both are skill loads, so the whole growth goes there
    assert audited["growth"]["skill load"] == 300
