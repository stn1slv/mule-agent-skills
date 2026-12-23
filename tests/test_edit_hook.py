"""The input in tests/fixtures/hooks was recorded on 2026-12-23 with Claude Code 2.1.357 and Copilot CLI 1.0.129."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from tests.hook_shells import SHELLS, WINDOWS, add_python, command_line, environment
from tests.test_mule_schema import HEAD, add_plugin, add_schemas, needs_java

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures" / "hooks"
MULE = Path("/work/orders-api/src/main/mule")

_spec = importlib.util.spec_from_file_location("mule_edit_check", ROOT / "hooks" / "mule_edit_check.py")
assert _spec is not None
assert _spec.loader is not None
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def recorded(name: str) -> dict[str, Any]:
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


@pytest.mark.parametrize(
    ("name", "files"),
    [
        ("claude-pre-edit", ["orders.xml"]),
        ("claude-post-write", ["new.xml"]),
        ("copilot-pre-edit", ["orders.xml"]),
        ("copilot-post-create", ["new.xml"]),
        # one patch adds, changes, deletes and renames: both names of the renamed file count
        ("copilot-post-patch", ["new.xml", "orders.xml", "invoices.xml", "returns.xml", "refunds.xml"]),
        ("copilot-pre-patch-rename", ["stock.xml", "store.xml"]),
    ],
)
def test_recorded_input_names_every_file(name, files):
    assert hook.edited_files(recorded(name)) == [MULE / file for file in files]


def test_patch_content_that_looks_like_a_file_line_is_not_a_file():
    patch = "*** Begin Patch\n*** Add File: docs/a b.md\n+*** Add File: other.xml\n+text\n*** End Patch\n"
    assert hook.edited_files({"cwd": "/work", "tool_input": patch}) == [Path("/work/docs/a b.md")]


def test_patch_with_windows_line_ends():
    patch = "*** Begin Patch\r\n*** Update File: src/a.xml\r\n@@\r\n-a\r\n+b\r\n*** End Patch\r\n"
    assert hook.edited_files({"cwd": "/work", "tool_input": patch}) == [Path("/work/src/a.xml")]


@pytest.mark.parametrize(
    "data", [{}, {"tool_input": None}, {"tool_input": []}, {"tool_input": {"path": 7}}, {"tool_input": "no patch"}]
)
def test_input_without_a_file_gives_nothing(data):
    assert hook.edited_files(data) == []


NAMESPACES = (
    'xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:http="http://www.mulesoft.org/schema/mule/http" '
    'xmlns:ee="http://www.mulesoft.org/schema/mule/ee/core"'
)
GET = '<http:request config-ref="{}" path="/" method="GET" responseTimeout="${{t}}"/>'


def write(app: Path, name: str, body: str) -> Path:
    """A configuration file with this body, or another file with this text."""
    path = app / (name if "/" in name or not name.endswith(".xml") else f"src/main/mule/{name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"<mule {NAMESPACES}>\n{body}\n</mule>\n" if path.suffix == ".xml" else body, encoding="utf-8")
    return path


@pytest.fixture
def data_folder(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(folder))
    monkeypatch.delenv(hook.SWITCH, raising=False)
    monkeypatch.setattr(hook, "SCRIPTS", ROOT / "shared" / "scripts")
    return folder


@pytest.fixture
def app(tmp_path, data_folder):
    """An application with one old finding: orders.xml names a configuration that does not exist."""
    folder = tmp_path / "work space" / "orders-api"
    write(folder, "global.xml", '<configuration-properties file="app.yaml"/>\n<http:request-config name="billing"/>')
    write(folder, "orders.xml", f'<flow name="orders">\n{GET.format("billing")}\n{GET.format("old-missing")}\n</flow>')
    write(folder, "src/main/resources/app.yaml", 't: "1000"\n')
    return folder


def event(name: str, *files: Path, session: str = "s1") -> str:
    patch = "".join(f"*** Update File: {file}\n" for file in files)
    cwd = str(files[0].parent if files else "/")
    text = hook.check_edit({"hook_event_name": name, "session_id": session, "cwd": cwd, "tool_input": patch})
    assert isinstance(text, str)
    return text


def before(*files: Path) -> None:
    assert event("PreToolUse", *files) == ""


def after(*files: Path) -> str:
    return event("PostToolUse", *files)


def test_old_findings_are_not_shown_and_a_broken_reference_in_another_file_is(app):
    file = app / "src/main/mule/global.xml"
    before(file)
    write(app, "global.xml", '<configuration-properties file="app.yaml"/>\n<http:request-config name="invoices"/>')
    text = after(file)
    assert text.splitlines()[0] == (
        "mule_lint: 1 new finding since the last check. Fix it, unless your next edit does."
    )
    assert "orders.xml:3 [config-ref] config-ref 'billing' does not name" in text
    assert "warning " in text
    assert "See references/" not in text  # config-ref has no reference
    assert "old-missing" not in text
    assert after(file) == ""  # told once


def test_a_moved_line_or_an_unrelated_configuration_is_not_new(app):
    file = app / "src/main/mule/orders.xml"
    before(file)
    body = f'<http:request-config name="more"/>\n\n\n<flow name="orders">\n{GET.format("old-missing")}\n</flow>'
    write(app, "orders.xml", body)
    assert after(file) == ""


def test_a_second_finding_of_the_same_kind_in_a_file_is_new(app):
    file = app / "src/main/mule/orders.xml"
    before(file)
    write(app, "orders.xml", f'<flow name="orders">\n{GET.format("old-missing")}\n{GET.format("old-missing")}\n</flow>')
    text = after(file)
    assert "orders.xml:3,4 [config-ref] (2 places in this file, 1 before) " in text
    assert text.count("\n") == 1


def test_a_finding_that_comes_back_is_new_again(app):
    file = app / "src/main/mule/orders.xml"
    text = file.read_text(encoding="utf-8")
    before(file)
    write(app, "orders.xml", '<flow name="orders"/>')
    assert after(file) == ""
    file.write_text(text, encoding="utf-8")
    assert "'old-missing'" in after(file)


def test_a_new_a_deleted_and_a_renamed_file(app):
    new, orders = app / "src/main/mule/new.xml", app / "src/main/mule/orders.xml"
    before(new)
    write(app, "new.xml", f'<flow name="new">{GET.format("nowhere")}</flow>')
    assert "new.xml:2 [config-ref]" in after(new)
    new.unlink()
    assert after(new) == ""
    orders.rename(app / "src/main/mule/sales.xml")  # its old finding moves with it
    assert after(orders, app / "src/main/mule/sales.xml") == ""


def test_the_first_file_of_a_new_application_is_checked(tmp_path, data_folder):
    file = tmp_path / "new-api" / "src" / "main" / "mule" / "orders.xml"
    before(file)
    write(tmp_path / "new-api", "orders.xml", f'<flow name="orders">{GET.format("nowhere")}</flow>')
    assert "'nowhere'" in after(file)


def test_one_edit_in_two_applications(app):
    other = app.parent / "stock-api"
    files = [app / "src/main/mule/new.xml", write(other, "stock.xml", '<flow name="stock"/>')]
    before(*files)
    for folder, name in ((app, "new.xml"), (other, "stock.xml")):
        write(folder, name, f'<flow name="f">{GET.format("nowhere")}</flow>')
    text = after(*files)
    assert f"{app.as_posix()}/src/main/mule/new.xml:2 [config-ref]" in text  # the session runs in a folder below
    assert f"{other.as_posix()}/src/main/mule/stock.xml:2 [config-ref]" in text


def test_paths_are_shown_relative_to_the_folder_of_the_session(app):
    file = app / "src/main/mule/orders.xml"
    before(file)
    write(app, "orders.xml", f'<flow name="orders">{GET.format("nowhere")}</flow>')
    data = {"hook_event_name": "PostToolUse", "session_id": "s1", "tool_input": {"file_path": str(file)}}
    assert "warning orders-api/src/main/mule/orders.xml:2 " in hook.check_edit({**data, "cwd": str(app.parent)})


@pytest.mark.parametrize(
    "name",
    [
        "README.md",
        "src/main/java/A.java",
        "target/classes/orders.xml",
        "target/repackaged/src/main/mule/orders.xml",
    ],
)
def test_other_files_of_the_application_are_left_alone(app, data_folder, name):
    (app / "pom.xml").touch()
    file = write(app, name, '<flow name="a">')
    before(file)
    assert after(file) == ""
    assert not data_folder.exists()


def test_a_file_outside_an_application_is_left_alone(tmp_path, data_folder):
    file = write(tmp_path / "docs", "src/main/resources/a.xml", "")
    before(file)
    assert after(file) == ""
    assert not data_folder.exists()


def test_broken_xml_hides_nothing_and_repeats_nothing(app):
    file, orders = app / "src/main/mule/global.xml", app / "src/main/mule/orders.xml"
    good = file.read_text(encoding="utf-8")
    before(file)
    file.write_text(good.replace("</mule>", ""), encoding="utf-8")
    assert "error " in after(file)
    file.write_text(good.replace("</mule>", "</mul>"), encoding="utf-8")
    assert "Not well-formed XML" in after(file)  # still broken: silence would look like repaired
    write(app, "orders.xml", orders.read_text(encoding="utf-8").split("\n", 1)[1].rsplit("</mule>", 1)[0])
    assert after(orders) == ""  # the finding is in another file, and it was told
    file.write_text(good, encoding="utf-8")
    assert after(file) == ""


def test_findings_that_could_not_be_seen_before_the_repair_are_not_new(app):
    file = app / "src/main/mule/global.xml"
    good = file.read_text(encoding="utf-8")
    file.write_text(good.replace("</mule>", ""), encoding="utf-8")
    before(file)
    file.write_text(good.replace("</mule>", '<flow name="g"><logger message="${none}"/></flow></mule>'), "utf-8")
    text = after(file)
    assert "'none'" in text  # in the edited file
    assert "old-missing" not in text  # in another file: older than the session


def test_an_old_finding_that_a_broken_reference_hides_is_not_new_after_the_repair(app):
    write(app, "orders.xml", '<flow name="a"><http:request config-ref="billing" path="/" method="GET"/></flow>')
    file = app / "src/main/mule/global.xml"
    good = file.read_text(encoding="utf-8")
    before(file)
    file.write_text(good.replace('"billing"', '"invoices"'), encoding="utf-8")
    assert "[config-ref]" in after(file)  # http-timeout cannot follow the reference now
    file.write_text(good, encoding="utf-8")
    assert after(file) == ""


def test_a_dangling_reference_keeps_only_the_findings_of_rules_that_follow_it(app):
    bug = '<flow name="b"><choice><when expression="#[attributes.statusCode == &quot;404&quot;]"/></choice></flow>'
    file, other = app / "src/main/mule/orders.xml", write(app, "b.xml", '<flow name="b"/>')
    before(file)
    write(app, "orders.xml", f'<flow name="orders">{GET.format("later")}</flow>')
    write(app, "b.xml", bug)
    assert "[status-code-text]" in after(file)
    write(app, "b.xml", '<flow name="b"/>')
    assert after(other) == ""
    write(app, "b.xml", bug)
    assert "[status-code-text]" in after(other)  # the reference to "later" is still open


def test_a_repair_that_also_breaks_a_reference_keeps_the_hidden_finding(app):
    use = '<flow name="a"><http:request config-ref="{}" path="/" method="GET"/></flow>'
    orders, file = write(app, "orders.xml", use.format("billing")), app / "src/main/mule/global.xml"
    good = file.read_text(encoding="utf-8")
    broken = write(app, "broken.xml", "").with_name("broken.xml")
    broken.write_text("<mule>", encoding="utf-8")
    before(broken)
    write(app, "broken.xml", "")
    file.write_text(good.replace('"billing"', '"invoices"'), encoding="utf-8")
    after(broken, file)
    write(app, "orders.xml", use.format("invoices"))
    assert after(orders) == ""  # its http-timeout is older than the session


def test_a_deleted_file_hides_one_finding_not_one_in_each_file(app):
    bug = '<flow name="{}"><scheduler/></flow>'
    old = write(app, "old.xml", bug.format("old"))
    files = [write(app, name, "") for name in ("x.xml", "y.xml")]
    before(old, *files)
    old.unlink()
    for file in files:
        write(app, file.name, bug.format(file.stem))
    assert after(old, *files).count("[scheduler-overlap]") == 1


def test_old_properties_are_not_new_when_the_name_of_their_file_is_repaired(app):
    write(app, "imports.xml", '<import file="not-here.xml"/>')
    text = '<configuration-properties file="{}"/>\n<http:request-config name="billing"/>\n<flow name="g">{}</flow>'
    names = '<logger message="${a.b}"/><logger message="${c.d}"/>'
    file = write(app, "global.xml", text.format("typo.yaml", names))
    before(file)
    write(app, "global.xml", text.format("app.yaml", names))
    assert "a.b" not in after(file)


def test_a_broken_suite_is_shown_and_does_not_keep_old_findings_in_the_state(app):
    suite = write(app, "src/test/munit/orders-suite.xml", "")
    before(suite)
    suite.write_text(f'<mule {NAMESPACES}><set-payload value="x" mediaType="text/plain"/></mule>', encoding="utf-8")
    text = after(suite)
    assert "orders-suite.xml:1 [schema] set-payload has no attribute mediaType" in text
    suite.write_text("<mule>", encoding="utf-8")
    assert "Not well-formed XML" in after(suite)
    file = app / "src/main/mule/orders.xml"
    text = file.read_text(encoding="utf-8")
    write(app, "orders.xml", '<flow name="orders"/>')
    assert after(file) == ""
    file.write_text(text, encoding="utf-8")
    assert "'old-missing'" in after(file)


def test_a_property_file_that_stays_broken_is_shown_after_each_edit(app):
    file = app / "src/main/resources/app.yaml"
    before(file)
    for text in ('t: "1000\n', 't: ["1000"\n'):
        file.write_text(text, encoding="utf-8")
        assert "could not be read" in after(file)


def test_new_findings_are_shown_while_a_property_file_is_missing_for_good(app):
    write(app, "extra.xml", '<configuration-properties file="${none}/x.yaml"/>')
    file = app / "src/main/mule/orders.xml"
    before(file)
    write(app, "orders.xml", f'<flow name="orders">{GET.format("nowhere")}</flow>')
    assert "'nowhere'" in after(file)
    write(app, "orders.xml", '<flow name="orders"/>')
    assert after(file) == ""
    write(app, "orders.xml", f'<flow name="orders">{GET.format("nowhere")}</flow>')
    assert "'nowhere'" in after(file)  # the check is as complete as at the start, so the state follows it


AUTH = '<http:authentication><http:basic-authentication username="u" password="p"/></http:authentication>'
SHARED = (
    '<http:request-config name="crm"><http:request-connection host="h">'
    f"{AUTH}</http:request-connection></http:request-config>"
)


@pytest.mark.parametrize(
    ("rule", "use"),
    [
        ("property", '<logger message="${none}"/>'),
        ("dw-module", '<set-payload value="#[import * from dw::None --- 1]"/>'),
        ("credentials-redirect", GET.format("crm")),
    ],
)
def test_repairing_the_first_of_two_places_is_not_new(app, rule, use):
    write(app, "shared.xml", SHARED)
    first = write(app, "a.xml", f'<flow name="a">{use}</flow>')
    second = write(app, "b.xml", f'<flow name="b">{use}</flow>')
    before(first)
    write(app, "a.xml", '<flow name="a"/>')
    assert after(first) == ""
    write(app, "b.xml", '<flow name="b"/>')
    assert after(second) == ""
    write(app, "b.xml", f'<flow name="b">\n{use}\n</flow>')
    assert f"b.xml:3 [{rule}]" in after(second)


def test_a_new_request_with_a_shared_configuration_names_its_own_place(app):
    write(app, "shared.xml", SHARED)
    write(app, "a.xml", f'<flow name="a">{GET.format("crm")}</flow>')
    file = app / "src/main/mule/b.xml"
    before(file)
    write(app, "b.xml", f'<flow name="b">\n\n{GET.format("crm")}</flow>')
    assert "b.xml:4 [credentials-redirect]" in after(file)


def test_a_new_name_in_a_finding_with_many_names_is_named(app):
    write(app, "imports.xml", '<import file="not-here.xml"/>')
    names = "".join(f'<logger message="${{k{n:02}}}"/>' for n in range(12))
    file = write(app, "many.xml", f'<flow name="many">{names}</flow>')
    before(file)
    write(app, "many.xml", f'<flow name="many">{names}<logger message="${{zz}}"/></flow>')
    text = after(file)
    assert "[property] New: zz. 13 properties are not defined" in text
    assert text.count("\n") == 1


def test_a_long_list_is_cut_and_errors_come_first(app):
    file = app / "src/main/mule/new.xml"
    before(file)
    flow = "".join(f"{GET.format(f'c{n:02}')}\n" for n in range(30))
    write(app, "new.xml", f'<flow name="new">\n{flow}<raise-error type="APP:lower"/></flow>')
    text = after(file)
    lines = text.splitlines()
    assert lines[0].startswith("mule_lint: 31 new findings since the last check. Fix them")
    assert lines[1].startswith("error ")
    assert lines[-1].startswith("and ")
    assert int(lines[-1].split()[1]) == 31 - (len(lines) - 2)
    assert len(lines) <= 12
    assert len(text) < 4000


def test_without_a_state_only_a_broken_edited_file_is_shown(app, data_folder):
    file = app / "src/main/mule/orders.xml"
    assert after(file) == ""
    assert len(list((data_folder / "edit-check").iterdir())) == 1  # saved for the next edit
    write(app, "orders.xml", f'<flow name="orders">{GET.format("nowhere")}</flow>')
    assert "'nowhere'" in after(file)
    file.write_text("<mule>", encoding="utf-8")
    assert "Not well-formed XML" in event("PostToolUse", file, session="s2")


def test_a_conventions_file_above_the_applications(app):
    file, orders = app.parent / "mule-conventions.yaml", app / "src/main/mule/orders.xml"
    write(app, "orders.xml", '<flow name="a"><http:request config-ref="billing" path="/" method="GET"/></flow>')
    file.write_text("version: 1\nresilience:\n  http-timeout: default\n", encoding="utf-8")
    before(orders)
    file.unlink()
    assert "[http-timeout]" in after(file)
    assert event("PostToolUse", file, session="s2") == ""  # no edit of the application in this session


def test_the_state_holds_no_text_of_the_application_and_old_ones_are_deleted(app, data_folder):
    states = data_folder / "edit-check"
    states.mkdir(parents=True, mode=0o700)
    old, other = states / f"{'a' * 64}.json", states / "notes.json"
    for path in (old, other):
        path.write_text("{}", encoding="utf-8")
        os.utime(path, (0, 0))
    before(app / "src/main/mule/orders.xml")
    [state] = [path for path in states.iterdir() if path != other]
    assert "old-missing" not in state.read_text(encoding="utf-8")
    assert WINDOWS or state.stat().st_mode & 0o777 == 0o600
    assert not old.exists()
    assert other.exists()


@pytest.mark.skipif(WINDOWS, reason="Windows has no such mode; the folder is in the profile of the user")
def test_a_folder_that_others_can_open_is_not_used(app, data_folder):
    (data_folder / "edit-check").mkdir(parents=True, mode=0o755)
    file = app / "src/main/mule/orders.xml"
    before(file)
    assert after(file) == ""
    assert not list((data_folder / "edit-check").iterdir())


@pytest.mark.parametrize("failures", [2, 9])
def test_a_state_file_that_another_hook_has_open(failures, app, data_folder, monkeypatch):
    """Windows refuses to replace an open file. The finding is shown even when it stays open."""
    file = app / "src/main/mule/orders.xml"
    before(file)
    write(app, "orders.xml", f'<flow name="orders">{GET.format("nowhere")}</flow>')
    replace, calls = os.replace, []

    def refuse(source: str, target: Path) -> None:
        calls.append(source)
        if len(calls) <= failures:
            raise PermissionError
        replace(source, target)

    monkeypatch.setattr(hook.os, "replace", refuse)
    assert "'nowhere'" in after(file)
    assert len(list((data_folder / "edit-check").iterdir())) == 1  # no temporary file is left


# The commands of hooks.json, in the layout of the built plugin.
COMMANDS = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
PYTHONS = ("works", "stub", "missing", "broken", "old")


@pytest.fixture
def plugin(tmp_path):
    root = tmp_path / "plug in"
    shutil.copytree(ROOT / "hooks", root / "hooks", ignore=shutil.ignore_patterns("__pycache__"))
    scripts = root / "skills" / "mule-flows" / "scripts"
    shutil.copytree(ROOT / "shared" / "scripts", scripts, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "shared" / "assets", root / "skills" / "mule-flows" / "assets")
    return root


def run_command(
    shell: str, name: str, file: Path, plugin: Path, python: str = "works", **env: str
) -> subprocess.CompletedProcess[str]:
    if not SHELLS[shell][1]:
        pytest.skip(f"the shell for {shell} is not installed")
    folder = plugin.parent / f"bin-{python}"
    if python != "missing" and not folder.exists():
        add_python(folder, "python3", python)
    data = {"hook_event_name": name, "session_id": "s1", "cwd": str(file.parent), "tool_input": {"path": str(file)}}
    [group] = COMMANDS[name]
    assert (group["matcher"], group["hooks"][0]["timeout"]) == ("Edit|Write", 10)
    variables = {"CLAUDE_PLUGIN_ROOT": str(plugin), "CLAUDE_PLUGIN_DATA": str(plugin.parent / "data")}
    return subprocess.run(  # noqa: S603  # the hook command of this repository, in a fixed shell
        command_line(shell, group["hooks"][0], plugin),
        input=env.pop("stdin", json.dumps(data)),
        capture_output=True,
        text=True,
        check=False,
        env=environment(folder, plugin.parent, **{**variables, **env}),
    )


def result(done: subprocess.CompletedProcess[str]) -> tuple[int, str, str]:
    return done.returncode, done.stdout, done.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_the_commands_report_a_new_finding_in_both_forms(shell, app, plugin):
    file = app / "src/main/mule/orders.xml"
    assert result(run_command(shell, "PreToolUse", file, plugin)) == (0, "", "")
    write(app, "orders.xml", f'<flow name="orders">{GET.format("nowhere")}</flow>')
    done = run_command(shell, "PostToolUse", file, plugin)
    assert (done.returncode, done.stderr) == (0, "")
    output = json.loads(done.stdout)
    assert "'nowhere'" in output["additionalContext"]  # read by Copilot CLI
    expected = {"hookEventName": "PostToolUse", "additionalContext": output["additionalContext"]}
    assert output["hookSpecificOutput"] == expected  # read by Claude Code


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize(
    "problem", ["stub", "missing", "broken", "old", "crash", "no state folder", "bad input", "off"]
)
def test_the_commands_never_fail_and_say_nothing_on_a_problem(shell, problem, app, plugin):
    """In Copilot CLI a hook before the edit that ends with another code denies the edit."""
    env = {}
    if problem == "crash":
        (plugin / "skills/mule-flows/scripts/mule_lint.py").write_text("raise RuntimeError", encoding="utf-8")
    elif problem == "no state folder":
        (plugin.parent / "file").touch()
        env = {"CLAUDE_PLUGIN_DATA": str(plugin.parent / "file")}
    elif problem == "bad input":
        env = {"stdin": "not json"}
    elif problem == "off":
        env = {hook.SWITCH: "off"}
    python = problem if problem in PYTHONS else "works"
    file = app / "src/main/mule/orders.xml"
    assert result(run_command(shell, "PreToolUse", file, plugin, python, **env)) == (0, "", "")
    write(app, "orders.xml", f'<flow name="orders">{GET.format("nowhere")}</flow>')
    assert result(run_command(shell, "PostToolUse", file, plugin, python, **env)) == (0, "", "")


def test_parallel_hooks_leave_a_whole_state(app, plugin):
    file = app / "src/main/mule/orders.xml"
    add_python(plugin.parent / "bin-works", "python3", "works")
    for name in ("PreToolUse", "PostToolUse"):
        with ThreadPoolExecutor(6) as pool:
            runs = list(pool.map(lambda _, event_name=name: run_command("command", event_name, file, plugin), range(6)))
        assert [result(done) for done in runs] == [(0, "", "")] * 6
    [state] = (plugin.parent / "data" / "edit-check").iterdir()  # no temporary file is left
    assert json.loads(state.read_text(encoding="utf-8"))["complete"] is True


@needs_java
def test_an_error_against_the_schemas_is_told_once_and_later_when_they_were_not_there(
    app, data_folder, monkeypatch, tmp_path
):
    started: list[Path] = []
    monkeypatch.setattr(hook, "prepare_schemas", started.append)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    connector = ("com.example", "mail-connector", "1.0.0")
    monkeypatch.setattr("mule_lint._local_repository", lambda: tmp_path / "repository")
    add_plugin(app, tmp_path / "repository", connector)
    first, second = (app / "src/main/mule" / name for name in ("first.xml", "second.xml"))
    before(first)
    first.write_text(f'{HEAD}\n<flow name="a"><loger/></flow>\n</mule>', encoding="utf-8")
    assert after(first) == ""
    assert started == [app]  # the schemas are generated in the background
    add_schemas(app)
    before(second)
    second.write_text(f'{HEAD}\n<flow><mail:send to="a" x="1"><note/></mail:send></flow>\n</mule>', encoding="utf-8")
    lines = after(second).splitlines()
    assert lines[0].startswith("mule_lint: 3 new findings")
    assert [re.findall(r"(\w+\.xml:\d+) \[schema\]", line) for line in lines[1:]] == [
        ["first.xml:2"],
        ["second.xml:2"],
        ["second.xml:2"],
    ]
    assert "[schema] <flow> needs the attribute name." in "\n".join(lines)
    assert started == [app]
    assert after(second) == ""
    add_plugin(app, tmp_path / "repository", connector, ("com.example", "gone-connector", "1.0.0"))
    second.write_text(f'{HEAD}\n<flow name="b"><gone:x/></flow>\n</mule>', encoding="utf-8")
    assert after(second) == ""
    assert started == [app, app]
    [state] = (path for path in data_folder.rglob("*.json"))
    assert json.loads(state.read_text(encoding="utf-8"))["schema"]["waiting"] == ["src/main/mule/second.xml"]


@needs_java
def test_the_advice_of_the_lint_replaces_the_error_of_the_schemas(app, monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    add_schemas(app)
    file = app / "src/main/mule/a.xml"
    before(file)
    file.write_text(f'{HEAD}\n<flow name="a"><set-payload mediaType="a"/></flow>\n</mule>', encoding="utf-8")
    text = after(file)
    assert text.count("[schema]") == 1
    assert "Write mimeType" in text
