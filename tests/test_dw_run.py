from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import dw_run
import mule_validate
import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "dw"
SCRIPT = "%dw 2.0\noutput application/json\n---\n{total: 1}\n"


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.log").read_text(encoding="utf-8")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    for name, text in {
        "pom.xml": "<project/>",
        "mule-artifact.json": json.dumps(
            {"minMuleVersion": "4.9.0", "configs": ["app.xml"], "secureProperties": ["a"]}
        ),
        ".mvn/maven.config": "-B",
        "src/main/mule/app.xml": "<mule/>",
        "src/main/resources/dw/Formats.dwl": "%dw 2.0\nfun f() = 1\n",
        "src/test/munit/app-suite.xml": "<mule/>",
        "in/order.json": '{"lines": []}',
        "in/channel.json": '"web"',
        "in/attributes.json": '{"requestPath": "/api"}',
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def test_outputs_keep_the_writer_text_and_unreadable_input_is_named(project):
    cases, error = dw_run.parse_output(fixture("outputs-and-errors"), "TOKEN", 2)
    assert error is None
    assert cases[0] == {
        "status": "ok",
        "media_type": "application/json",
        "output": '{"total": 6,"skus": "A,B"}',
    }
    assert cases[1]["status"] == "error"
    assert cases[1]["error"]["kind"] == "input"
    assert "while reading `payload` as Json" in cases[1]["error"]["message"]


def test_a_compile_error_gives_its_line_when_dataweave_names_one():
    cases, error = dw_run.parse_output(fixture("compile-located"), "TOKEN", 1)
    assert cases == [{"status": "not run"}]
    assert error == {
        "kind": "compile",
        "message": "Invalid input '\\n', expected ')' for the function call.",
        "line": 4,
        "column": 48,
    }
    _, error = dw_run.parse_output(fixture("compile-unlocated"), "TOKEN", 1)
    assert error == {"kind": "compile", "message": "Missing Division Expression.", "line": None, "column": None}


def test_a_media_type_that_cannot_be_parsed_says_how_to_quote_it():
    [case], _ = dw_run.parse_output(fixture("bad-media-type"), "TOKEN", 1)
    assert case["error"]["kind"] == "input"
    assert 'separator=";"' in case["error"]["message"]


def test_java_output_is_shown_as_dataweave_without_class_names():
    [case], _ = dw_run.parse_output(fixture("java-output"), "TOKEN", 1)
    assert case["media_type"] == "application/dw"
    assert "total: 1" in case["output"]
    assert "class" not in case["output"]


LONG = "x" * (dw_run.MAX_OUTPUT + 5)
LONG_RUN = f"DWRUN-TOKEN-1-BEGINtext/plain|{LONG}DWRUN-TOKEN-1-END\nTests run: 1, Failures: 0, Errors: 0, Skipped: 0\n"


def test_long_output_is_cut(project, monkeypatch):
    fake_maven(monkeypatch, LONG_RUN, 0)
    result = dw_run.run(project, ["mvn"], SCRIPT, [(project / "in/order.json", "application/json")])
    [case] = result["cases"]
    assert len(case["output"]) == dw_run.MAX_OUTPUT
    assert case["truncated"] is True
    assert "output_file" not in case


def test_the_output_folder_holds_the_full_masked_output(project, monkeypatch, tmp_path):
    fake_maven(monkeypatch, LONG_RUN.replace("xxxx", "s3cr", 1), 0)
    folder = tmp_path / "out"
    result = dw_run.run(
        project,
        ["mvn"],
        SCRIPT,
        [(project / "in/order.json", "application/json")],
        properties={"secure::key": "s3cr"},
        output_dir=folder,
    )
    [case] = result["cases"]
    written = (folder / "case-1.txt").read_text(encoding="utf-8")
    assert case["output_file"] == str(folder / "case-1.txt")
    assert len(written) > dw_run.MAX_OUTPUT
    assert "s3cr" not in written
    assert "s3cr" not in case["output"]
    assert case["truncated"] is True


def test_the_copy_holds_only_what_the_script_needs(project, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    dw_run.build_copy(
        project,
        work,
        SCRIPT,
        [
            (project / "in/order.json", "application/json"),
            (project / "in/order.json", 'application/csv; separator=";"'),
        ],
        [("channel", project / "in/channel.json")],
        project / "in/attributes.json",
        "abc",
    )
    artifact = json.loads((work / "mule-artifact.json").read_text(encoding="utf-8"))
    assert "configs" not in artifact
    assert artifact["secureProperties"] == ["a"]
    assert (work / ".mvn/maven.config").is_file()
    assert (work / "src/main/resources/dw/Formats.dwl").is_file()
    assert not (work / "src/main/mule/app.xml").exists()
    assert not (work / "src/test/munit/app-suite.xml").exists()
    assert (work / "src/main/resources/dw-run-abc/script.dwl").read_text(encoding="utf-8") == SCRIPT
    assert (work / "src/test/resources/log4j2-test.xml").is_file()
    suite = (work / "src/test/munit/dw-run-suite.xml").read_text(encoding="utf-8")
    assert suite.count("<munit:test ") == 2
    assert "mediaType='application/csv; separator=\";\"'" in suite
    assert "dw-run-abc/attributes.json" in suite
    assert 'key="channel"' in suite
    assert "DWRUN-abc" in (work / "src/main/mule/dw-run.xml").read_text(encoding="utf-8")


def fake_maven(monkeypatch, output: str, exit_code: int) -> list[Path]:
    """Replace Maven; record the folder each run used."""
    folders: list[Path] = []

    def run(command, project, timeout):
        folders.append(project)
        assert (project / "src/test/munit/dw-run-suite.xml").is_file()
        return subprocess.CompletedProcess(command, exit_code, output, "")

    monkeypatch.setattr(dw_run, "_run", run)
    monkeypatch.setattr(dw_run, "maven_version", lambda *_, **__: "3.9.16")
    monkeypatch.setattr("dw_run.secrets.token_hex", lambda n: "TOKEN")
    return folders


def test_a_run_leaves_no_copy_behind(project, monkeypatch):
    folders = fake_maven(monkeypatch, fixture("java-output"), 0)
    result = dw_run.run(project, ["mvn"], SCRIPT, [(project / "in/order.json", "application/json")])
    assert result["status"] == "ok"
    assert result["cases"][0]["input"] == "order.json"
    assert folders == [project / "target" / "dw-run-TOKEN"]
    assert not folders[0].exists()


def test_a_script_error_on_one_input_is_an_error(project, monkeypatch):
    fake_maven(monkeypatch, fixture("outputs-and-errors"), 1)
    inputs = [(project / "in/order.json", "application/json")] * 2
    result = dw_run.run(project, ["mvn"], SCRIPT, inputs)
    assert result["status"] == "error"
    assert [case["status"] for case in result["cases"]] == ["ok", "error"]


def test_a_run_without_the_output_markers_is_never_ok(project, monkeypatch):
    fake_maven(monkeypatch, "[INFO] BUILD SUCCESS\n", 0)
    result = dw_run.run(project, ["mvn"], SCRIPT, [(project / "in/order.json", "application/json")])
    assert result["status"] != "ok"
    assert result["findings"]


def test_property_values_never_reach_the_output(project, monkeypatch):
    fake_maven(monkeypatch, "[ERROR] the value s3cret-value was refused\n", 1)
    result = dw_run.run(
        project,
        ["mvn"],
        SCRIPT,
        [(project / "in/order.json", "application/json")],
        properties={"api.key": "s3cret-value"},
    )
    assert "s3cret-value" not in json.dumps(result)


def test_the_payload_script_of_a_transform_is_found(project):
    config = project / "src/main/mule/flows.xml"
    config.write_text(
        '<mule xmlns:ee="http://www.mulesoft.org/schema/mule/ee/core"'
        ' xmlns:doc="http://www.mulesoft.org/schema/mule/documentation">'
        '<flow name="f"><ee:transform doc:name="Inline"><ee:message><ee:set-payload><![CDATA[\n%dw 2.0\n---\n1\n'
        "]]></ee:set-payload></ee:message></ee:transform>"
        '<ee:transform doc:name="From file"><ee:message><ee:set-payload resource="dw/Formats.dwl"/>'
        "</ee:message></ee:transform></flow></mule>",
        encoding="utf-8",
    )
    assert dw_run.transform_script(config, "Inline", project) == "%dw 2.0\n---\n1"
    assert dw_run.transform_script(config, "From file", project).startswith("%dw 2.0\nfun f()")
    with pytest.raises(dw_run.UsageError, match="0 ee:transform elements"):
        dw_run.transform_script(config, "Missing", project)


def test_the_cli_refuses_two_script_sources(project, capsys):
    script = project / "in/s.dwl"
    script.write_text(SCRIPT, encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        dw_run.main(
            [
                "--project",
                str(project),
                "--script",
                str(script),
                "--config",
                str(project / "src/main/mule/app.xml"),
                "--doc-name",
                "x",
                "--input",
                str(project / "in/order.json"),
            ]
        )
    assert stopped.value.code == 2


def test_the_log_stays_after_the_copy_is_deleted(project, monkeypatch):
    fake_maven(monkeypatch, "[ERROR] near s3cr3t-value\n", 1)
    inputs = [(project / "in/order.json", "application/json")]
    result = dw_run.run(project, ["mvn"], SCRIPT, inputs, properties={"a.token": "s3cr3t-value"})
    assert result["log"] == "target/dw-run.log"
    assert (project / result["log"]).read_text(encoding="utf-8") == "[ERROR] near ****\n"


@pytest.mark.parametrize(
    ("log", "status", "start"),
    [
        ("startup-property.log", "error", "The application did not start: "),
        ("container-create.log", "error", "MUnit could not create"),
        ("container-create-offline.log", "environment", "MUnit could not create the runtime that runs the tests: "),
    ],
)
def test_a_failed_start_names_its_cause(project, monkeypatch, log, status, start):
    fake_maven(monkeypatch, (FIXTURES.parent / "munit" / log).read_text(encoding="utf-8"), 1)
    inputs = [(project / "in/order.json", "application/json")]
    result = dw_run.run(project, ["mvn"], SCRIPT, inputs, offline=True)
    assert result["status"] == status
    assert result["findings"][0].startswith(start)


def test_the_cli_exit_code_follows_the_status(project, monkeypatch, capsys):
    fake_maven(monkeypatch, fixture("compile-located"), 1)
    script = project / "in/s.dwl"
    script.write_text(SCRIPT, encoding="utf-8")
    code = dw_run.main(
        [
            "--project",
            str(project),
            "--maven",
            "mvn",
            "--script",
            str(script),
            "--input",
            str(project / "in/order.json"),
        ]
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["error"]["line"] == 4


def test_the_cli_refuses_an_output_folder_that_is_a_file(project, capsys):
    script = project / "in/s.dwl"
    script.write_text(SCRIPT, encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        dw_run.main(
            [
                "--project",
                str(project),
                "--script",
                str(script),
                "--input",
                str(project / "in/order.json"),
                "--output-dir",
                str(project / "in/order.json"),
            ]
        )
    assert stopped.value.code == 2
    assert "not a folder" in capsys.readouterr().err


def test_an_unresolved_function_is_a_compile_error_with_its_line():
    [case], error = dw_run.parse_output(fixture("unresolved-function"), "TOKEN", 1)
    assert error is None
    assert case["error"]["kind"] == "compile"
    assert case["error"]["message"].startswith("Unable to resolve reference of: `countBy`. at 4 : 17;")
    assert (case["error"]["line"], case["error"]["column"]) == (4, 17)
    assert "%dw 2.0" not in case["error"]["message"]  # the script itself is not repeated


def test_a_variable_file_that_cannot_be_read_is_an_input_error_without_a_script_line():
    output = (
        "TestExecutionException: Error [MULE:EXPRESSION] while running test 'case-1':\"Unexpected end-of-input"
        ' while reading `root` as Json.\nTrace:\n  at readUrl (line: 1, column: 9)" evaluating expression:'
        " \"#[readUrl('classpath://dw-run-TOKEN/var-0', 'application/json')]\"."
    )
    [case], _ = dw_run.parse_output(output, "TOKEN", 1)
    assert case["error"]["kind"] == "input"
    assert (case["error"]["line"], case["error"]["column"]) == (None, None)


def test_a_script_that_contains_the_words_has_errors_is_not_a_compile_error():
    output = (
        "TestExecutionException: Error [MULE:EXPRESSION] while running test 'case-1':\"The order has errors: none"
        ' at 4 : 17\nTrace:\n  at anonymous::main (line: 4, column: 3)" evaluating expression: "x".'
    )
    [case], _ = dw_run.parse_output(output, "TOKEN", 1)
    assert case["error"]["kind"] == "run"
    assert (case["error"]["line"], case["error"]["column"]) == (4, 3)


def test_property_values_are_masked_in_script_errors(project, monkeypatch):
    output = (
        "TestExecutionException: Error [MULE:EXPRESSION] while running test 'case-1':\"Bad key s3cret-value"
        '\nTrace:\n  at anonymous::main (line: 4, column: 3)" evaluating expression: "x".'
    )
    commands = []
    fake_maven(monkeypatch, output, 1)
    real = mule_validate._run  # what dw_run imports as _run

    def record(command, project, timeout):
        commands.append(command)
        return real(command, project, timeout)

    monkeypatch.setattr("dw_run._run", record)
    result = dw_run.run(
        project, ["mvn"], SCRIPT, [(project / "in/order.json", "application/json")], properties={"key": "s3cret-value"}
    )
    assert "s3cret-value" not in json.dumps(result)
    assert "-Dmunit.test=dw-run-suite.xml" in commands[0]


def test_relative_paths_are_also_found_from_the_project_root(project, monkeypatch, capsys):
    (project / "in/s.dwl").write_text(SCRIPT, encoding="utf-8")
    monkeypatch.chdir(project.parent)
    seen: dict[str, Any] = {}

    def fake_run(_project, _maven, script, inputs, **kwargs: object) -> dict[str, object]:
        seen.update(script=script, inputs=inputs, **kwargs)
        return {"check": "dw-run", "status": "ok", "cases": [], "error": None, "maven": None, "findings": []}

    monkeypatch.setattr(dw_run, "run", fake_run)
    code = dw_run.main(
        [
            "--project",
            "project",
            "--maven",
            "mvn",
            "--script",
            "in/s.dwl",
            "--input",
            "in/order.json",
            "--var",
            "channel=in/channel.json",
            "--attributes",
            "in/attributes.json",
        ]
    )
    assert code == 0
    assert seen["script"] == SCRIPT
    assert seen["inputs"][0][0] == project / "in/order.json"
    assert seen["variables"] == [("channel", project / "in/channel.json")]
    assert seen["attributes"] == project / "in/attributes.json"


def test_a_relative_config_is_also_found_from_the_project_root(project, monkeypatch, capsys):
    (project / "src/main/mule/flows.xml").write_text(
        '<mule xmlns:ee="http://www.mulesoft.org/schema/mule/ee/core"'
        ' xmlns:doc="http://www.mulesoft.org/schema/mule/documentation">'
        '<flow name="f"><ee:transform doc:name="Inline"><ee:message><ee:set-payload><![CDATA[\n%dw 2.0\n---\n1\n'
        "]]></ee:set-payload></ee:message></ee:transform></flow></mule>",
        encoding="utf-8",
    )
    monkeypatch.chdir(project.parent)
    seen: dict[str, Any] = {}

    def fake_run(_project, _maven, script, inputs, **kwargs: object) -> dict[str, object]:
        seen.update(script=script)
        return {"check": "dw-run", "status": "ok", "cases": [], "error": None, "maven": None, "findings": []}

    monkeypatch.setattr(dw_run, "run", fake_run)
    code = dw_run.main(
        [
            "--project",
            "project",
            "--maven",
            "mvn",
            "--config",
            "src/main/mule/flows.xml",
            "--doc-name",
            "Inline",
            "--input",
            "in/order.json",
        ]
    )
    assert code == 0
    assert seen["script"] == "%dw 2.0\n---\n1"


def test_the_script_of_a_variable_is_found_and_a_payloadless_transform_names_its_variables(project):
    config = project / "src/main/mule/flows.xml"
    config.write_text(
        '<mule xmlns:ee="http://www.mulesoft.org/schema/mule/ee/core"'
        ' xmlns:doc="http://www.mulesoft.org/schema/mule/documentation">'
        '<flow name="f"><ee:transform doc:name="Read response"><ee:message/><ee:variables>'
        '<ee:set-variable variableName="status"><![CDATA[\n%dw 2.0\n---\n2\n]]></ee:set-variable>'
        '<ee:set-variable variableName="items" resource="dw/Formats.dwl"/>'
        "</ee:variables></ee:transform></flow></mule>",
        encoding="utf-8",
    )
    assert dw_run.transform_script(config, "Read response", project, "status") == "%dw 2.0\n---\n2"
    assert dw_run.transform_script(config, "Read response", project, "items").startswith("%dw 2.0\nfun f()")
    with pytest.raises(dw_run.UsageError, match=r"--variable NAME"):
        dw_run.transform_script(config, "Read response", project)
    with pytest.raises(dw_run.UsageError, match="no variable 'other'"):
        dw_run.transform_script(config, "Read response", project, "other")


@pytest.mark.parametrize(
    ("name", "kind", "warned"),
    [
        pytest.param("orders.csv", "text/plain", True, id="csv as text"),
        pytest.param("order.xml", "text/plain; charset=UTF-8", True, id="xml as text with a parameter"),
        pytest.param("order.json", "application/json", False, id="json as json"),
        pytest.param("orders.csv", "text/csv", False, id="csv as text/csv"),
        pytest.param("notes.txt", "text/plain", False, id="a text file"),
    ],
)
def test_a_structured_file_read_as_text_gets_a_warning(project, monkeypatch, name, kind, warned):
    (project / "in" / name).write_text("x", encoding="utf-8")
    fake_maven(monkeypatch, fixture("outputs-and-errors"), 1)
    result = dw_run.run(project, ["mvn"], SCRIPT, [(project / "in" / name, kind)])
    case = result["cases"][0]
    assert ("warning" in case) is warned
    if warned:
        assert "arrives parsed" in case["warning"]
        assert "write(payload, " in case["warning"]


def test_the_copy_finds_a_parent_next_to_the_project(project, tmp_path):
    parent = tmp_path / "parent" / "pom.xml"
    parent.parent.mkdir()
    parent.write_text("<project/>", encoding="utf-8")
    (project / "pom.xml").write_text(
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><artifactId>p</artifactId>'
        "<relativePath>../parent</relativePath></parent></project>",
        encoding="utf-8",
    )
    work = project / "target" / "dw-run-x"
    work.mkdir(parents=True)
    dw_run.build_copy(project, work, SCRIPT, [(project / "in/order.json", "application/json")], [], None, "x")
    text = (work / "pom.xml").read_text(encoding="utf-8")
    relative = text.partition("<relativePath>")[2].partition("<")[0]
    assert (work / relative).resolve() == parent.resolve()
    assert '<project xmlns="http://maven.apache.org/POM/4.0.0">' in text


def test_a_script_in_another_encoding_is_a_usage_error(project, capsys):
    (project / "s.dwl").write_bytes('%dw 2.0\n---\n"caf\u00e9"\n'.encode("latin-1"))
    with pytest.raises(SystemExit) as stopped:
        dw_run.main(["--project", str(project), "--script", "s.dwl", "--input", "in/order.json"])
    assert stopped.value.code == 2
    assert "--script: s.dwl is not valid UTF-8 (byte 16): save it as UTF-8" in capsys.readouterr().err


def test_every_output_can_be_printed_on_a_console_with_another_encoding(project, monkeypatch):
    result = {"check": "dw-run", "status": "ok", "cases": [{"output": "\u4e2d \u20ac"}]}
    monkeypatch.setattr(dw_run, "run", lambda *_, **__: result)
    monkeypatch.setattr(dw_run, "select_maven", lambda *_: ["mvn"])
    for encoding in ("cp1252", "ascii", "utf-8"):
        printed = io.BytesIO()
        monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(printed, encoding=encoding))
        assert (
            dw_run.main(
                ["--project", str(project), "--script", "src/main/resources/dw/Formats.dwl", "--input", "in/order.json"]
            )
            == 0
        )
        sys.stdout.flush()
        assert json.loads(printed.getvalue().decode("utf-8")) == result
