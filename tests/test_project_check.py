from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import mule_validate
import project_check
import pytest

NS = (
    'xmlns="http://www.mulesoft.org/schema/mule/core" '
    'xmlns:secure-properties="http://www.mulesoft.org/schema/mule/secure-properties"'
)
POM = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <build><plugins><plugin>
    <groupId>com.mulesoft.munit.tools</groupId><artifactId>munit-maven-plugin</artifactId>
    <configuration>
      <dynamicPorts><dynamicPort>http.port</dynamicPort></dynamicPorts>
      <systemPropertyVariables><mule.env>test</mule.env></systemPropertyVariables>
    </configuration>
  </plugin></plugins></build>
</project>
"""
GLOBAL = f"""<mule {NS}>
  <global-property name="mule.env" value="dev"/>
  <configuration-properties file="${{mule.env}}.yaml"/>
  {{secure}}
  <flow name="f"><set-payload value="${{carrier.host}}"/>{{extra}}</flow>
</mule>
"""
SECURE = '<secure-properties:config name="s" file="secure-${mule.env}.yaml" key="KEY"/>'


def project(tmp_path: Path, files: dict[str, str], *, secure: str = "", extra: str = "") -> Path:
    root = tmp_path / "app"
    defaults = {
        "pom.xml": POM,
        "mule-artifact.json": '{"minMuleVersion": "4.9.0", "javaSpecificationVersions": ["17"]}',
        "src/main/mule/global.xml": GLOBAL.replace("{secure}", secure).replace("{extra}", extra),
    }
    for name, text in {**defaults, **files}.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def rules(result: dict[str, Any], severity: str | None = None) -> list[str]:
    return [f["rule"] for f in result["findings"] if severity is None or f["severity"] == severity]


ENVS = {
    "src/main/resources/dev.yaml": 'carrier:\n  host: "dev.example.com"\n',
    "src/main/resources/test.yaml": 'carrier:\n  host: "localhost"\n',
    "src/main/resources/prod.yaml": 'carrier:\n  host: "example.com"\n',
}


def test_a_clean_project_has_no_findings(tmp_path):
    result = project_check.check(project(tmp_path, ENVS))
    assert result["status"] == "clean"
    assert result["environments"] == ["dev", "prod", "test"]
    assert result["findings"] == []


@pytest.mark.parametrize(
    ("value", "error"),
    [
        ("443", True),
        ("-5", True),
        ("0x1F", True),
        ("0123", True),
        ("1.5", True),
        ("true", True),
        ("yes", True),
        ("no", True),
        ("on", True),
        ("null", True),
        ("~", True),
        ("2024-01-31", True),
        ("1e5", True),
        ("12:30", True),
        ("08", False),
        ("09", False),
        ("08:30", False),
        ("y", False),
        ("", True),
        ('"443"', False),
        ('""', False),
        ("dev", False),
        ("4.9.0", False),
        ("https://example.com/a", False),
        ("'8081'", False),
    ],
)
def test_values_that_yaml_does_not_read_as_text_stop_the_start(tmp_path, value, error):
    files = {**ENVS, "src/main/resources/prod.yaml": f'carrier:\n  host: "example.com"\n  port: {value}\n'}
    result = project_check.check(project(tmp_path, files))
    found = [f for f in result["findings"] if f["rule"] == "yaml-type"]
    assert bool(found) is error
    if error:
        assert found[0]["file"] == "src/main/resources/prod.yaml"
        assert found[0]["line"] == 3
        assert result["status"] == "errors"


@pytest.mark.parametrize(
    ("yaml", "line"),
    [
        pytest.param('carrier:\n  host: "a"\n  codes: [400, 404]\n', 3, id="inline numbers"),
        pytest.param('carrier:\n  host: "a"\n  codes:\n    - "400"\n    - true\n', 5, id="block boolean"),
        pytest.param('carrier:\n  host: "a"\n  codes: ["400", \'404\', "a,b"]\n', None, id="quoted"),
        pytest.param('carrier:\n  host: "a"\n  codes:\n    - alpha\n    - beta\n', None, id="text items"),
        pytest.param('carrier:\n  host: "a"\n  items:\n    - name: x\n', None, id="a map item"),
        pytest.param('carrier:\n  host: "a"\n  at:\n    - 2026-01-01T12:00:00Z\n', 4, id="a timestamp"),
        pytest.param('carrier:\n  host: "a"\n  codes: ["400", "404",]\n', None, id="a trailing comma"),
    ],
)
def test_a_list_item_that_is_not_text_is_an_error(tmp_path, yaml, line):
    result = project_check.check(project(tmp_path, {**ENVS, "src/main/resources/prod.yaml": yaml}))
    found = [f for f in result["findings"] if f["rule"] == "yaml-type"]
    assert [f["line"] for f in found] == ([line] if line else [])
    if line:
        assert "List of complex objects are not supported" in found[0]["message"]
        assert "400" not in found[0]["message"]
        assert "true" not in found[0]["message"]


def test_a_comment_after_a_quoted_value_is_not_part_of_it(tmp_path):
    files = {**ENVS, "src/main/resources/prod.yaml": 'carrier:\n  host: "example.com" # the prod host\n'}
    assert project_check.check(project(tmp_path, files))["findings"] == []


def test_a_block_written_twice_replaces_the_first_one(tmp_path):
    prod = 'carrier:\n  host: "example.com"\n  path: "/v1"\n# later\ncarrier:\n  path: "/v2"\n'
    result = project_check.check(project(tmp_path, {**ENVS, "src/main/resources/prod.yaml": prod}))
    duplicate = next(f for f in result["findings"] if f["rule"] == "yaml-duplicate")
    assert duplicate["severity"] == "error"
    assert duplicate["line"] == 5
    assert "replaces the whole earlier block" in duplicate["message"]
    parity = next(f for f in result["findings"] if f["rule"] == "env-parity")
    assert "'carrier.host'" in parity["message"]
    assert "prod" in parity["message"]


def test_a_nested_and_a_dotted_key_with_the_same_name_only_warn(tmp_path):
    dev = 'carrier:\n  host: "a"\ncarrier.host: "b"\n'
    result = project_check.check(project(tmp_path, {**ENVS, "src/main/resources/dev.yaml": dev}))
    assert rules(result) == ["yaml-duplicate"]
    assert rules(result, "warning") == ["yaml-duplicate"]


def test_a_tab_in_the_indentation_is_an_error(tmp_path):
    result = project_check.check(project(tmp_path, {**ENVS, "src/main/resources/dev.yaml": 'carrier:\n\thost: "a"\n'}))
    assert "yaml-tab" in rules(result, "error")


def test_a_key_missing_in_one_environment_warns_but_dynamic_ports_and_unused_keys_do_not(tmp_path):
    files = {
        "src/main/resources/dev.yaml": 'http:\n  port: "8081"\ncarrier:\n  host: "a"\n  unused: "x"\n',
        "src/main/resources/test.yaml": 'carrier:\n  host: "b"\n',
        "src/main/resources/prod.yaml": 'other: "c"\n',
    }
    result = project_check.check(project(tmp_path, files, extra='<set-payload value="${http.port}"/>'))
    messages = [f["message"] for f in result["findings"] if f["rule"] == "env-parity"]
    assert len(messages) == 1
    assert messages[0].startswith("'carrier.host' is read by the configuration but missing for prod.")
    assert result["status"] == "clean"  # a warning: the platform may set the value


SECURE_FILES = {
    "src/main/resources/secure-dev.yaml": 'carrier:\n  key: "![abc=]"\n',
    "src/main/resources/secure-test.yaml": 'carrier:\n  key: "![abc=]"\n',
    "src/main/resources/secure-prod.yaml": 'carrier:\n  key: "![def=]"\n',
}
SECURE_REF = SECURE.replace('key="KEY"', 'key="${mule.key}"')


def test_secure_files_are_not_environments_of_the_plain_files(tmp_path):
    result = project_check.check(
        project(
            tmp_path, {**ENVS, **SECURE_FILES}, secure=SECURE_REF, extra='<set-payload value="${secure::carrier.key}"/>'
        )
    )
    assert result["environments"] == ["dev", "prod", "test"]
    assert result["files"]["secure-${mule.env}.yaml"]["prod"] == "src/main/resources/secure-prod.yaml"
    assert result["findings"] == []


@pytest.mark.parametrize(
    ("extra", "detail"),
    [
        ('<set-payload value="${carrier.key}"/>', "does not start"),
        ("<set-payload value=\"#[p('carrier.key')]\"/>", "returns null"),
    ],
)
def test_a_secure_key_read_without_the_prefix_is_an_error(tmp_path, extra, detail):
    result = project_check.check(project(tmp_path, {**ENVS, **SECURE_FILES}, secure=SECURE_REF, extra=extra))
    finding = next(f for f in result["findings"] if f["rule"] == "secure-prefix")
    assert finding["file"] == "src/main/mule/global.xml"
    assert detail in finding["message"]
    assert result["status"] == "errors"


def test_secure_key_problems(tmp_path):
    files = {**ENVS, **SECURE_FILES, "src/main/resources/secure-prod.yaml": 'carrier:\n  key: "plain"\n'}
    result = project_check.check(
        project(tmp_path, files, secure=SECURE, extra='<set-payload value="${secure::carrier.other}"/>')
    )
    assert "secure-key" in rules(result, "error")  # key="KEY" is written in the configuration
    assert "secure-missing" in rules(result, "error")
    assert "secure-plain" in rules(result, "warning")


@pytest.mark.parametrize(
    ("artifact", "expected"),
    [
        ('{"minMuleVersion": "4.9.0", "javaSpecificationVersions": ["1.8"]}', [("warning", "artifact")]),
        ('{"minMuleVersion": "4.9.0", "javaSpecificationVersions": ["1.8", "17"]}', [("warning", "artifact")]),
        ('{"minMuleVersion": "4.9.0"}', [("warning", "artifact")]),
        ('{"minMuleVersion": "4.9.0", "javaSpecificationVersions": ["17", "21"]}', [("warning", "artifact")]),
        ('{"minMuleVersion": "4.13.0", "javaSpecificationVersions": ["17", "21", "25"]}', []),
        ('{"minMuleVersion": "4.13.0", "javaSpecificationVersions": ["11", "17"]}', [("warning", "artifact")]),
        ('{"minMuleVersion": "4.13.0"}', [("warning", "artifact")]),
        ('{"minMuleVersion": "4.4.0"}', []),
        ('{"minMuleVersion": "4.9.0", "javaSpecificationVersions": ["17"], "configs": ["global.xml"]}', []),
        ('{"minMuleVersion": "4.9.0", "javaSpecificationVersions": ["17"], "configs": []}', [("error", "artifact")]),
        (
            '{"minMuleVersion": "4.9.0", "javaSpecificationVersions": ["17"], "configs": ["global.xml", "gone.xml"]}',
            [("error", "artifact")],
        ),
        ("{not json", [("error", "artifact")]),
    ],
)
def test_mule_artifact_json(tmp_path, artifact, expected):
    result = project_check.check(project(tmp_path, {**ENVS, "mule-artifact.json": artifact}))
    assert [(f["severity"], f["rule"]) for f in result["findings"]] == expected


RUNTIME_POM = POM.replace("<build>", "<properties><app.runtime>4.9.9</app.runtime></properties><build>").replace(
    "<configuration>", "<configuration><runtimeVersion>${app.runtime}</runtimeVersion>", 1
)


@pytest.mark.parametrize(
    ("minimum", "expected"),
    [("4.10.0", [("error", "artifact")]), ("4.9.10", [("error", "artifact")]), ("4.9.9", []), ("4.9.0", [])],
)
def test_min_mule_version_above_the_munit_runtime(tmp_path, minimum, expected):
    artifact = f'{{"minMuleVersion": "{minimum}", "javaSpecificationVersions": ["17"]}}'
    result = project_check.check(project(tmp_path, {**ENVS, "pom.xml": RUNTIME_POM, "mule-artifact.json": artifact}))
    assert [(f["severity"], f["rule"]) for f in result["findings"]] == expected
    if expected:
        assert "runtime 4.9.9" in result["findings"][0]["message"]


def test_min_mule_version_is_not_compared_without_a_runtime(tmp_path):
    artifact = '{"minMuleVersion": "4.10.0", "javaSpecificationVersions": ["17"]}'
    result = project_check.check(project(tmp_path, {**ENVS, "mule-artifact.json": artifact}))
    assert result["findings"] == []


def test_start_runs_an_empty_suite_in_a_copy_with_the_environment_in_the_pom(tmp_path, monkeypatch):
    root = project(tmp_path, {**ENVS, "src/test/munit/own-suite.xml": "<mule/>"})
    seen: dict[str, Any] = {}

    def fake_run(work: Path, maven: list[str], **options: Any) -> dict[str, Any]:  # noqa: ANN401
        seen["options"] = options
        seen["suites"] = sorted(p.name for p in (work / "src/test/munit").iterdir())
        seen["pom"] = (work / "pom.xml").read_text(encoding="utf-8")
        seen["work"] = work
        return {"status": "failed", "findings": [{"message": "did not start: wrong key s3cret-key"}]}

    monkeypatch.setattr(project_check, "run_tests", fake_run)
    result = project_check.check(root, starts=["prod"], properties={"mule.key": "s3cret-key"}, maven=["mvn"])
    assert seen["suites"] == ["project-check-start.xml"]  # the project's own tests are not in the copy
    assert "<mule.env>prod</mule.env>" in seen["pom"]
    assert "<mule.key>s3cret-key</mule.key>" in seen["pom"]
    assert seen["options"] == {
        "offline": False,
        "check_all_flows": True,
        "test": None,
        "properties": {"mule.key": "s3cret-key"},  # masked by the runner too, before it shortens a message
    }
    assert not seen["work"].exists()
    assert result["starts"] == [{"environment": "prod", "status": "failed", "message": "did not start: wrong key ****"}]
    assert result["status"] == "errors"


def test_start_without_the_munit_plugin_is_a_usage_error(tmp_path):
    root = project(tmp_path, {**ENVS, "pom.xml": '<project xmlns="http://maven.apache.org/POM/4.0.0"/>'})
    with pytest.raises(project_check.UsageError, match="munit-maven-plugin"):
        project_check.check(root, starts=["prod"], maven=["mvn"])


def test_cli(tmp_path, capsys):
    root = project(tmp_path, {**ENVS, "src/main/resources/prod.yaml": "carrier:\n  host: example.com\n  port: 443\n"})
    assert project_check.main(["--project", str(root)]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "errors"
    with pytest.raises(SystemExit):
        project_check.main(["--project", str(root), "--property", "mule.key=x"])
    with pytest.raises(SystemExit):
        project_check.main(["--project", str(root), "--start", "prod", "--property", "mule.env=prod"])


@pytest.mark.parametrize(
    "prod",
    [
        'carrier:\n  host: "example.com"\n  pem: |\n    -----BEGIN-----\n    abc: def\n  sql: >-\n    select 1\n',
        'carrier:\n  host: "example.com"\n  items:\n  - "a"\n  - "b"\n',
        'carrier:\n  host: "say \\"hi # keep"\n',
        'carrier:\n  host: "first part\n    second part"\n  path: "/v1"\n',
    ],
    ids=["block scalars", "list at the same indent", "escaped quote before a hash", "quoted value on two lines"],
)
def test_valid_yaml_forms_are_not_errors(tmp_path, prod):
    result = project_check.check(project(tmp_path, {**ENVS, "src/main/resources/prod.yaml": prod}))
    assert result["findings"] == []


def test_an_unclosed_quote_is_an_error(tmp_path):
    prod = 'carrier:\n  host: "example.com\n'
    result = project_check.check(project(tmp_path, {**ENVS, "src/main/resources/prod.yaml": prod}))
    assert "yaml-syntax" in rules(result, "error")


def test_anchors_and_aliases_skip_the_parity_check(tmp_path):
    prod = 'defaults: &defaults\n  host: "example.com"\ncarrier:\n  <<: *defaults\n'
    result = project_check.check(project(tmp_path, {**ENVS, "src/main/resources/prod.yaml": prod}))
    assert "env-parity" not in rules(result)


def test_a_file_for_every_environment_is_not_an_environment(tmp_path):
    files = {
        "src/main/resources/dev.yaml": 'carrier:\n  host: "a"\n',
        "src/main/resources/prod.yaml": 'carrier:\n  host: "b"\n',
        "src/main/resources/common.yaml": 'carrier:\n  path: "/v1"\n  port: 443\n',
        "src/main/mule/common.xml": f'<mule {NS}><configuration-properties file="common.yaml"/>'
        '<flow name="g"><set-payload value="${carrier.path}"/></flow></mule>',
    }
    result = project_check.check(project(tmp_path, files))
    assert result["environments"] == ["dev", "prod"]
    assert result["files"]["common.yaml"] == {"*": "src/main/resources/common.yaml"}
    assert "env-parity" not in rules(result)
    assert rules(result, "error") == ["yaml-type"]  # the file is still checked


def test_a_repeated_environment_placeholder_is_one_environment(tmp_path):
    files = {
        "src/main/resources/config/dev/dev.yaml": 'carrier:\n  host: "a"\n',
        "src/main/resources/config/prod/prod.yaml": 'carrier:\n  host: "b"\n',
        "src/main/resources/config/prod/dev.yaml": 'carrier:\n  host: "c"\n',
        "src/main/mule/global.xml": f"<mule {NS}>"
        '<configuration-properties file="config/${mule.env}/${mule.env}.yaml"/>'
        '<flow name="f"><set-payload value="${carrier.host}"/></flow></mule>',
    }
    result = project_check.check(project(tmp_path, files))
    assert result["environments"] == ["dev", "prod"]


def test_studio_entities_in_p_calls_are_read(tmp_path):
    extra = '<set-payload value="#[p(&apos;carrier.key&apos;)]"/>'
    result = project_check.check(project(tmp_path, {**ENVS, **SECURE_FILES}, secure=SECURE_REF, extra=extra))
    assert "secure-prefix" in rules(result, "error")


@pytest.mark.parametrize(
    ("files", "extra_xml"),
    [
        ({}, '<global-property name="mule.key" value="shipments-dev-16"/>'),
        ({"src/main/resources/dev.yaml": 'carrier:\n  host: "dev.example.com"\nmule:\n  key: "k"\n'}, ""),
    ],
    ids=["global-property", "property file"],
)
def test_an_encryption_key_set_in_the_project_is_an_error(tmp_path, files, extra_xml):
    root = project(tmp_path, {**ENVS, **SECURE_FILES, **files}, secure=SECURE_REF + extra_xml)
    result = project_check.check(root)
    assert "secure-key" in rules(result, "error")


def test_the_start_copy_drops_coverage_limits_and_pinned_suites(tmp_path, monkeypatch):
    pom = POM.replace(
        "<dynamicPorts>",
        "<coverage><runCoverage>true</runCoverage><requiredApplicationCoverage>80</requiredApplicationCoverage>"
        "</coverage><munitTest>own-suite.xml</munitTest><dynamicPorts>",
    )
    seen: dict[str, str] = {}

    def fake_run(work: Path, maven: list[str], **options: Any) -> dict[str, Any]:  # noqa: ANN401
        seen["pom"] = (work / "pom.xml").read_text(encoding="utf-8")
        return {"status": "passed", "findings": []}

    monkeypatch.setattr(project_check, "run_tests", fake_run)
    result = project_check.check(project(tmp_path, {**ENVS, "pom.xml": pom}), starts=["dev"], maven=["mvn"])
    assert result["starts"] == [{"environment": "dev", "status": "started"}]
    assert "requiredApplicationCoverage" not in seen["pom"]
    # Switched off, so a coverage limit that a parent POM sets cannot fail the empty test either.
    assert "<coverage><runCoverage>false</runCoverage><failBuild>false</failBuild></coverage>" in seen["pom"]
    assert "munitTest" not in seen["pom"]
    assert "dynamicPort" in seen["pom"]


def test_reads_in_comments_do_not_count(tmp_path):
    extra = "<!-- old: ${carrier.key} -->"
    dwl = "%dw 2.0\n// p('carrier.key') was the old way\n/* ${carrier.key} */\n---\np('secure::carrier.key')\n"
    files = {**ENVS, **SECURE_FILES, "src/main/resources/dw/key.dwl": dwl}
    result = project_check.check(project(tmp_path, files, secure=SECURE_REF, extra=extra))
    assert "secure-prefix" not in rules(result)


def test_a_global_property_counts_as_a_plain_definition(tmp_path):
    extra = '<global-property name="carrier.key" value="public"/><set-payload value="${carrier.key}"/>'
    result = project_check.check(project(tmp_path, {**ENVS, **SECURE_FILES}, secure=SECURE_REF, extra=extra))
    assert "secure-prefix" not in rules(result)


def test_secure_missing_is_reported_when_the_secure_files_are_empty(tmp_path):
    empty = dict.fromkeys(SECURE_FILES, "# nothing yet\n")
    extra = '<set-payload value="${secure::carrier.key}"/>'
    result = project_check.check(project(tmp_path, {**ENVS, **empty}, secure=SECURE_REF, extra=extra))
    assert "secure-missing" in rules(result, "error")


def test_text_after_a_closing_quote_is_an_error(tmp_path):
    prod = 'carrier:\n  host: "example.com" extra\n'
    result = project_check.check(project(tmp_path, {**ENVS, "src/main/resources/prod.yaml": prod}))
    assert "yaml-syntax" in rules(result, "error")


def test_the_start_uses_the_active_munit_plugin(tmp_path, monkeypatch):
    managed = (
        "<pluginManagement><plugins><plugin><groupId>com.mulesoft.munit.tools</groupId>"
        "<artifactId>munit-maven-plugin</artifactId><configuration><systemPropertyVariables>"
        "<mule.env>managed</mule.env></systemPropertyVariables></configuration></plugin></plugins></pluginManagement>"
    )
    pom = POM.replace("<build>", "<build>" + managed)
    seen: dict[str, str] = {}

    def fake_run(work: Path, maven: list[str], **options: Any) -> dict[str, Any]:  # noqa: ANN401
        seen["pom"] = (work / "pom.xml").read_text(encoding="utf-8")
        return {"status": "passed", "findings": []}

    monkeypatch.setattr(project_check, "run_tests", fake_run)
    project_check.check(project(tmp_path, {**ENVS, "pom.xml": pom}), starts=["prod"], maven=["mvn"])
    assert "<mule.env>managed</mule.env>" in seen["pom"]  # left as it was
    assert "<mule.env>prod</mule.env>" in seen["pom"]
    assert "<mule.env>test</mule.env>" not in seen["pom"]


def test_no_maven_gives_json_with_the_static_findings(tmp_path, monkeypatch, capsys):
    def missing(project: Path, explicit: str | None) -> list[str]:
        raise mule_validate.MavenEnvironmentError("Maven was not found")

    monkeypatch.setattr(project_check, "select_maven", missing)
    root = project(tmp_path, {**ENVS, "src/main/resources/prod.yaml": 'carrier:\n  host: "b"\n  port: 443\n'})
    assert project_check.main(["--project", str(root), "--start", "prod"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["starts"] == [{"environment": "prod", "status": "environment", "message": "Maven was not found"}]
    assert "yaml-type" in rules(result, "error")


def test_imported_configuration_files_are_followed(tmp_path):
    files = {
        **ENVS,
        "src/main/resources/prod.yaml": 'carrier:\n  host: "b"\n  port: 443\n',
        "src/main/mule/global.xml": f'<mule {NS}><import file="shared/props.xml"/>'
        '<flow name="f"><set-payload value="${carrier.host}"/></flow></mule>',
        "src/main/resources/shared/props.xml": f"<mule {NS}>"
        '<configuration-properties file="${mule.env}.yaml"/></mule>',
    }
    result = project_check.check(project(tmp_path, files))
    assert result["environments"] == ["dev", "prod", "test"]
    assert "yaml-type" in rules(result, "error")


def test_an_escaped_quote_inside_a_value_on_several_lines(tmp_path):
    prod = 'carrier:\n  host: "first\n    say \\"hi\\" here\n    last"\n  path: "/v1"\n'
    result = project_check.check(project(tmp_path, {**ENVS, "src/main/resources/prod.yaml": prod}))
    assert result["findings"] == []


def test_properties_keys_follow_java_escapes(tmp_path):
    files = {
        **ENVS,
        "src/main/resources/secure-dev.properties": "carrier\\u002ekey=![abc=]\n",
        "src/main/resources/secure-test.properties": "carrier.key=![abc=]\n",
        "src/main/resources/secure-prod.properties": "carrier.key=![def=]\n",
    }
    secure = SECURE_REF.replace("secure-${mule.env}.yaml", "secure-${mule.env}.properties")
    result = project_check.check(
        project(tmp_path, files, secure=secure, extra='<set-payload value="${secure::carrier.key}"/>')
    )
    assert result["findings"] == []


def test_a_finding_never_shows_the_value_of_a_property(tmp_path):
    secret = "8675309421"  # a number without quotes, so a yaml-type error
    files = {**ENVS, **SECURE_FILES, "src/main/resources/secure-prod.yaml": f"carrier:\n  key: {secret}\n"}
    result = project_check.check(
        project(tmp_path, files, secure=SECURE_REF, extra='<set-payload value="${secure::carrier.key}"/>')
    )
    assert "yaml-type" in rules(result, "error")
    assert secret not in json.dumps(result)


PLACEHOLDER_FILES = {
    "src/main/resources/secure-dev.properties": "carrier.key=![abc=]\n",
    "src/main/resources/secure-test.properties": "carrier.key=![abc=]\n",
    "src/main/resources/secure-prod.properties": "carrier.key=![REPLACE_WITH_ENCRYPTED_PROD_KEY]\n",
}


@pytest.mark.parametrize(
    ("files", "secure", "where"),
    [
        (
            {
                **SECURE_FILES,
                "src/main/resources/secure-prod.yaml": 'carrier:\n  key: "![REPLACE_WITH_ENCRYPTED_PROD_KEY]"\n',
            },
            SECURE_REF,
            ("src/main/resources/secure-prod.yaml", 2),
        ),
        (
            {**SECURE_FILES, "src/main/resources/secure-prod.yaml": 'carrier:\n  key: "![<your key>]"\n'},
            SECURE_REF,
            ("src/main/resources/secure-prod.yaml", 2),
        ),
        (
            PLACEHOLDER_FILES,
            SECURE_REF.replace(".yaml", ".properties"),
            ("src/main/resources/secure-prod.properties", 1),
        ),
    ],
)
def test_a_placeholder_in_a_secure_file_is_a_value_to_supply(tmp_path, files, secure, where):
    result = project_check.check(
        project(tmp_path, {**ENVS, **files}, secure=secure, extra='<set-payload value="${secure::carrier.key}"/>')
    )
    found = [f for f in result["findings"] if f["rule"] == "secure-placeholder"]
    assert [(f["severity"], f["file"], f["line"]) for f in found] == [("warning", *where)]
    assert "the prod key" in found[0]["message"]
    assert result["status"] == "clean"  # a warning: the real value is an input of the environment, not a code defect
    dumped = json.dumps(result)
    assert "REPLACE_WITH" not in dumped
    assert "your key" not in dumped


@pytest.mark.parametrize(
    ("files", "secure"),
    [
        ({"src/main/resources/secure-prod.yaml": 'carrier:\n  key: "![PL7dMM5Hk45T24PKaY8R9A==]"\n'}, SECURE_REF),
        # Mule reads these as the same ciphertext: the file format decodes the escape first.
        ({"src/main/resources/secure-prod.yaml": 'carrier:\n  key: "![\\x50L7dMM5Hk45T24PKaY8R9A==]"\n'}, SECURE_REF),
        # The decoder masks each byte with 0x7f, so this non-ASCII letter reads as the original R.
        ({"src/main/resources/secure-prod.yaml": 'carrier:\n  key: "![PL7dMM5Hk45T24PKaY8\u04b9A==]"\n'}, SECURE_REF),
        # The decoder stops at the padding, so it never reads the text after it.
        ({"src/main/resources/secure-prod.yaml": 'carrier:\n  key: "![PL7dMM5Hk45T24PKaY8R9A==_X]"\n'}, SECURE_REF),
        (
            {
                **PLACEHOLDER_FILES,
                "src/main/resources/secure-prod.properties": "carrier.key=![PL7dMM5Hk45T24PKaY8R9A\\=\\=]\n",
            },
            SECURE_REF.replace(".yaml", ".properties"),
        ),
    ],
)
def test_encrypted_values_are_not_placeholders(tmp_path, files, secure):
    files = {**ENVS, **({} if ".properties" in secure else SECURE_FILES), **files}
    result = project_check.check(
        project(tmp_path, files, secure=secure, extra='<set-payload value="${secure::carrier.key}"/>')
    )
    assert result["findings"] == []


def test_a_block_of_text_in_a_secure_file_is_plain(tmp_path):
    files = {**ENVS, **SECURE_FILES, "src/main/resources/secure-prod.yaml": "carrier:\n  key: |-\n    plain text\n"}
    result = project_check.check(
        project(tmp_path, files, secure=SECURE_REF, extra='<set-payload value="${secure::carrier.key}"/>')
    )
    assert rules(result) == ["secure-plain"]


def test_aliases_never_cause_missing_or_prefix_errors(tmp_path):
    secure = {
        **SECURE_FILES,
        "src/main/resources/secure-prod.yaml": 'base: &base\n  key: "![def=]"\ncarrier:\n  <<: *base\n',
    }
    plain = {**ENVS, "src/main/resources/prod.yaml": 'base: &base\n  host: "x"\ncarrier:\n  <<: *base\n'}
    extra = '<set-payload value="${secure::carrier.other}"/><set-payload value="${carrier.key}"/>'
    result = project_check.check(project(tmp_path, {**plain, **secure}, secure=SECURE_REF, extra=extra))
    assert "secure-missing" not in rules(result)
    assert "secure-prefix" not in rules(result)


def test_a_global_property_default_is_not_a_missing_key(tmp_path):
    files = {
        "src/main/resources/dev.yaml": 'carrier:\n  host: "a"\n  timeout: "100"\n',
        "src/main/resources/prod.yaml": 'carrier:\n  host: "b"\n',
    }
    extra = '<global-property name="carrier.timeout" value="30000"/><set-payload value="${carrier.timeout}"/>'
    result = project_check.check(project(tmp_path, files, extra=extra))
    assert "env-parity" not in rules(result)


def test_the_start_also_changes_an_execution_configuration(tmp_path, monkeypatch):
    execution = (
        "<executions><execution><id>test</id><goals><goal>test</goal></goals><configuration>"
        "<munitTest>own-suite.xml</munitTest><systemPropertyVariables><mule.env>test</mule.env>"
        "</systemPropertyVariables></configuration></execution></executions>"
    )
    pom = POM.replace("<configuration>", execution + "<configuration>", 1)
    seen: dict[str, str] = {}

    def fake_run(work: Path, maven: list[str], **options: Any) -> dict[str, Any]:  # noqa: ANN401
        seen["pom"] = (work / "pom.xml").read_text(encoding="utf-8")
        return {"status": "passed", "findings": []}

    monkeypatch.setattr(project_check, "run_tests", fake_run)
    project_check.check(project(tmp_path, {**ENVS, "pom.xml": pom}), starts=["prod"], maven=["mvn"])
    assert "<mule.env>test</mule.env>" not in seen["pom"]
    assert seen["pom"].count("<mule.env>prod</mule.env>") == 2
    assert "munitTest" not in seen["pom"]


def test_another_environment_property_is_followed(tmp_path, monkeypatch):
    files = {
        "src/main/resources/config/dev-app.yaml": 'carrier:\n  host: "a"\n',
        "src/main/resources/config/prod-app.yaml": 'carrier:\n  host: "b"\n  port: 443\n',
        "src/main/mule/global.xml": f'<mule {NS}><configuration-properties file="config/${{env}}-app.yaml"/>'
        '<configuration-properties file="config/${other}.yaml"/>'
        '<flow name="f"><set-payload value="${carrier.host}"/></flow></mule>',
    }
    seen: dict[str, str] = {}

    def fake_run(work: Path, maven: list[str], **options: Any) -> dict[str, Any]:  # noqa: ANN401
        seen["pom"] = (work / "pom.xml").read_text(encoding="utf-8")
        return {"status": "passed", "findings": []}

    monkeypatch.setattr(project_check, "run_tests", fake_run)
    result = project_check.check(project(tmp_path, files), starts=["prod"], maven=["mvn"])
    assert result["environment_property"] == "env"
    assert result["environments"] == ["dev", "prod"]
    assert "yaml-type" in rules(result, "error")
    assert "env-unknown" in rules(result, "warning")
    assert "<env>prod</env>" in seen["pom"]


def test_a_second_placeholder_in_a_file_name_is_reported(tmp_path):
    files = {
        **ENVS,
        "src/main/mule/region.xml": f"<mule {NS}>"
        '<configuration-properties file="${region}/${mule.env}.yaml"/></mule>',
    }
    result = project_check.check(project(tmp_path, files))
    assert "env-unknown" in rules(result, "warning")
    assert result["environments"] == ["dev", "prod", "test"]


def test_property_cannot_set_the_environment_property(tmp_path):
    files = {
        "src/main/resources/dev.yaml": 'carrier:\n  host: "a"\n',
        "src/main/mule/global.xml": f'<mule {NS}><configuration-properties file="${{env}}.yaml"/></mule>',
    }
    with pytest.raises(project_check.UsageError, match="cannot set env"):
        project_check.check(project(tmp_path, files), starts=["prod"], properties={"env": "dev"}, maven=["mvn"])


@pytest.mark.parametrize(
    ("read", "expected"),
    [
        pytest.param("#[p('carrier.timeout') default 30]", [], id="p with a default"),
        pytest.param(
            "#[p('carrier.timeout')]",
            [
                "'carrier.timeout' is read by the configuration but missing for prod. Unless the platform sets it "
                "there (for example as a Runtime Manager property), p('carrier.timeout') returns null there without "
                "an error."
            ],
            id="p without a default",
        ),
        pytest.param(
            "#[p('carrier.timeout') default 30] ${carrier.timeout}",
            [
                "'carrier.timeout' is read by the configuration but missing for prod. Unless the platform sets it "
                "there (for example as a Runtime Manager property), the application does not start in that "
                "environment."
            ],
            id="also a placeholder",
        ),
    ],
)
def test_a_key_read_with_p_and_a_default_is_not_missing(tmp_path, read, expected):
    files = {
        "src/main/resources/dev.yaml": 'carrier:\n  host: "a"\n  timeout: "10"\n',
        "src/main/resources/test.yaml": 'carrier:\n  host: "b"\n  timeout: "10"\n',
        "src/main/resources/prod.yaml": 'carrier:\n  host: "c"\n',
    }
    result = project_check.check(project(tmp_path, files, extra=f'<set-payload value="{read}"/>'))
    found = [f["message"] for f in result["findings"] if f["rule"] == "env-parity"]
    assert [m.split(" See references/")[0] for m in found] == expected


def test_a_backslash_in_the_file_pattern_is_a_folder_separator(tmp_path):
    files = {
        "src/main/resources/config/dev.yaml": 'carrier:\n  host: "a"\n',
        "src/main/resources/config/prod.yaml": 'other: "b"\n',
    }
    root = project(tmp_path, files, extra='<configuration-properties file="config\\${mule.env}.yaml"/>')
    result = project_check.check(root)
    assert {"dev", "prod"} <= set(result["environments"])
    messages = [f["message"] for f in result["findings"] if f["rule"] == "env-parity"]
    assert any(m.startswith("'carrier.host' is read by the configuration but missing for prod") for m in messages)


def test_a_test_file_in_test_resources_is_an_environment_and_is_copied_for_the_start(tmp_path, monkeypatch):
    files = {
        "src/main/resources/dev.yaml": 'carrier:\n  host: "dev.example.com"\n',
        "src/main/resources/prod.yaml": 'carrier:\n  host: "example.com"\n',
        "src/test/resources/test.yaml": 'other: "x"\n',
    }
    root = project(tmp_path, files)
    result = project_check.check(root)
    assert "test" in result["environments"]
    [parity] = [f for f in result["findings"] if f["rule"] == "env-parity"]
    assert parity["message"].startswith("'carrier.host' is read by the configuration but missing for test.")
    seen: dict[str, Any] = {}

    def fake_run(work: Path, maven: list[str], **options: Any) -> dict[str, Any]:  # noqa: ANN401
        seen["test_file"] = (work / "src/test/resources/test.yaml").is_file()
        return {"status": "passed", "findings": []}

    monkeypatch.setattr(project_check, "run_tests", fake_run)
    started = project_check.check(root, starts=["test"], maven=["mvn"])
    assert seen["test_file"] is True
    assert started["starts"] == [{"environment": "test", "status": "started"}]


def test_a_file_in_main_resources_wins_over_test_resources(tmp_path):
    files = {**ENVS, "src/test/resources/test.yaml": 'other: "x"\n'}
    result = project_check.check(project(tmp_path, files))
    assert [f for f in result["findings"] if f["rule"] == "env-parity"] == []


# ---------------------------------------------------------------- Azure Key Vault properties provider

AKV_NS = 'xmlns:azure-key-vault-properties-provider="http://www.mulesoft.org/schema/mule/azure-key-vault-properties-provider"'
AKV_READ = "${azure-key-vault-properties-provider::secret::carrier-api-key}"


def akv_project(tmp_path: Path, providers: str, *, files: dict[str, str] | None = None, extra: str = "") -> Path:
    envs = {
        "src/main/resources/dev.yaml": f'carrier:\n  host: "dev.example.com"\n  apiKey: "{AKV_READ}"\n',
        "src/main/resources/prod.yaml": f'carrier:\n  host: "example.com"\n  apiKey: "{AKV_READ}"\n',
        "src/main/resources/test.yaml": 'carrier:\n  host: "localhost"\n  apiKey: "test-only-value"\n',
    }
    root = project(tmp_path, {**envs, **(files or {})}, secure=providers, extra=extra)
    path = root / "src/main/mule/global.xml"
    path.write_text(path.read_text(encoding="utf-8").replace("<mule ", f"<mule {AKV_NS} ", 1), encoding="utf-8")
    return root


ONE = '<azure-key-vault-properties-provider:config name="Orders_Vault"/>'
TWO = ONE + '<azure-key-vault-properties-provider:config name="Billing_Vault" keyVaultName="billing-vault"/>'


def test_the_recommended_key_vault_layout_is_clean(tmp_path):
    result = project_check.check(
        akv_project(tmp_path, ONE, extra='<set-variable variableName="k" value="${carrier.apiKey}"/>')
    )
    assert result["status"] == "clean"
    assert result["findings"] == []


@pytest.mark.parametrize("name", ["secret", "Certificate", "Orders::Vault"])
def test_a_reserved_provider_name_is_an_error(tmp_path, name):
    result = project_check.check(akv_project(tmp_path, ONE.replace("Orders_Vault", name)))
    assert rules(result, "error") == ["akv-config-name"]


def test_a_legacy_read_with_two_configurations_is_an_error(tmp_path):
    result = project_check.check(akv_project(tmp_path, TWO))
    findings = [f for f in result["findings"] if f["rule"] == "akv-legacy"]
    assert len(findings) == 1  # one finding per read, at its first place
    assert findings[0]["severity"] == "error"
    assert "Orders_Vault" not in findings[0]["message"]  # the message names the form, not a guess


@pytest.mark.parametrize(
    "read",
    [
        "${azure-key-vault-properties-provider::Orders_Vault::secret::carrier-api-key}",
        "${azure-key-vault-properties-provider::Billing_Vault::secret::carrier-cert}",
        "${azure-key-vault-properties-provider::Orders_Vault::secret::carrier-api-key::0123abcd}",
    ],
)
def test_named_reads_with_two_configurations_are_clean(tmp_path, read):
    files = {
        f"src/main/resources/{env}.yaml": f'carrier:\n  host: "h"\n  apiKey: "{read}"\n' for env in ("dev", "prod")
    }
    result = project_check.check(akv_project(tmp_path, TWO, files=files))
    assert [r for r in rules(result) if r.startswith("akv")] == []


def test_a_read_that_names_an_unknown_configuration_is_an_error(tmp_path):
    read = "${azure-key-vault-properties-provider::Payments_Vault::secret::carrier-api-key}"
    files = {"src/main/resources/dev.yaml": f'carrier:\n  host: "h"\n  apiKey: "{read}"\n'}
    result = project_check.check(akv_project(tmp_path, ONE, files=files))
    assert rules(result, "error") == ["akv-config-unknown"]


def test_an_unknown_configuration_is_not_reported_with_an_import_from_a_library(tmp_path):
    read = "${azure-key-vault-properties-provider::Payments_Vault::secret::carrier-api-key}"
    files = {"src/main/resources/dev.yaml": f'carrier:\n  host: "h"\n  apiKey: "{read}"\n'}
    result = project_check.check(akv_project(tmp_path, ONE + '<import file="shared-vaults.xml"/>', files=files))
    assert "akv-config-unknown" not in rules(result)


def test_reads_in_flows_count_and_a_missing_configuration_warns(tmp_path):
    result = project_check.check(
        akv_project(tmp_path, "", extra=f'<set-variable variableName="k" value="{AKV_READ}"/>')
    )
    assert rules(result, "warning").count("akv-config-missing") == 1
    assert result["status"] == "clean"


@pytest.mark.parametrize(
    ("attributes", "files", "expected"),
    [
        ('clientSecret="not-a-real-secret"', {}, ["akv-credentials"]),
        (
            'clientSecret="${vault.secret}"',
            {"src/main/resources/common.yaml": 'vault:\n  secret: "x"\n'},
            ["akv-credentials"],
        ),
        ('clientSecret="${vault.secret}"', {}, []),
        ('clientSecret=""', {}, []),
        (
            'clientSecret="${vault.secret}"',
            {"src/main/resources/common.yaml": 'vault:\n  secret: "${env.SECRET}"\n'},
            [],
        ),
    ],
)
def test_a_client_secret_stored_in_the_project_is_an_error(tmp_path, attributes, files, expected):
    providers = ONE.replace("/>", f" {attributes}/>")
    if files:
        providers += '<configuration-properties file="common.yaml"/>'
    result = project_check.check(akv_project(tmp_path, providers, files=files))
    assert [r for r in rules(result, "error") if r.startswith("akv")] == expected
    assert all("not-a-real-secret" not in f["message"] for f in result["findings"])


def test_a_client_secret_from_a_global_property_is_an_error(tmp_path):
    providers = (
        ONE.replace("/>", ' clientSecret="${vault.secret}"/>') + '<global-property name="vault.secret" value="x"/>'
    )
    result = project_check.check(akv_project(tmp_path, providers))
    assert rules(result, "error") == ["akv-credentials"]


@pytest.mark.parametrize(
    ("read", "expected"),
    [
        ("certificate::orders-tls", ["akv-certificate"]),
        ("Orders_Vault::certificate::orders-tls", ["akv-certificate"]),
        ("secret::certificate", []),
        ("secret::certificate::v1", []),
        ("Orders_Vault::secret::certificate", []),
    ],
)
def test_a_certificate_read_gives_an_empty_text(tmp_path: Path, read: str, expected: list[str]) -> None:
    value = "${azure-key-vault-properties-provider::" + read + "}"
    result = project_check.check(akv_project(tmp_path, ONE, extra=f'<set-variable variableName="k" value="{value}"/>'))
    assert [r for r in rules(result, "error") if r.startswith("akv")] == expected


@pytest.mark.parametrize(("version", "severity"), [("2.2.4", "error"), ("2.1.3", "error"), ("2.3.0", "warning")])
def test_a_certificate_read_is_a_warning_with_a_newer_provider(tmp_path: Path, version: str, severity: str) -> None:
    read = '<set-variable variableName="k" value="${azure-key-vault-properties-provider::certificate::orders-tls}"/>'
    root = akv_project(tmp_path, ONE, extra=read)
    pom = root / "pom.xml"
    dependency = (
        "<dependencies><dependency><groupId>com.mulesoft.module</groupId>"
        "<artifactId>mule4-azure-key-vault-properties-provider</artifactId><version>${akv.version}</version>"
        f"</dependency></dependencies><properties><akv.version>{version}</akv.version></properties></project>"
    )
    pom.write_text(pom.read_text(encoding="utf-8").replace("</project>", dependency), encoding="utf-8")
    assert rules(project_check.check(root), severity).count("akv-certificate") == 1


@pytest.mark.parametrize(("where", "expected"), [("file", ["akv-attribute-property"]), ("global", []), ("none", [])])
def test_a_provider_attribute_from_a_property_file_warns(tmp_path, where, expected):
    providers = ONE.replace("/>", ' keyVaultName="${vault.name}"/>')
    files = {}
    if where == "file":
        files = {
            f"src/main/resources/{env}.yaml": f'carrier:\n  host: "h"\n  apiKey: "{AKV_READ}"\nvault:\n  name: "v"\n'
            for env in ("dev", "prod")
        }
    if where == "global":
        providers += '<global-property name="vault.name" value="orders-vault"/>'
    result = project_check.check(akv_project(tmp_path, providers, files=files))
    assert [r for r in rules(result, "warning") if r.startswith("akv")] == expected


@pytest.mark.parametrize(
    ("dev", "prod", "global_value"),
    [
        ('"leaked"', '"${env.SECRET}"', None),
        ('"${env.SECRET}"', '"leaked"', None),
        ('"${env.SECRET}"', '"${env.SECRET}"', "leaked"),
        ('"leaked"', '"${env.SECRET}"', ""),
    ],
)
def test_a_client_secret_set_in_any_one_place_is_an_error(tmp_path, dev, prod, global_value):
    providers = ONE.replace("/>", ' clientSecret="${vault.secret}"/>')
    if global_value is not None:
        providers += f'<global-property name="vault.secret" value="{global_value}"/>'
    files = {
        "src/main/resources/dev.yaml": f'carrier:\n  host: "h"\nvault:\n  secret: {dev}\n',
        "src/main/resources/prod.yaml": f'carrier:\n  host: "h"\nvault:\n  secret: {prod}\n',
    }
    result = project_check.check(akv_project(tmp_path, providers, files=files))
    assert "akv-credentials" in rules(result, "error")
    assert all("leaked" not in f["message"] for f in result["findings"])


def test_the_legacy_suggestion_keeps_the_version(tmp_path):
    read = "${azure-key-vault-properties-provider::secret::carrier-api-key::0123abcd}"
    files = {
        f"src/main/resources/{env}.yaml": f'carrier:\n  host: "h"\n  apiKey: "{read}"\n' for env in ("dev", "prod")
    }
    result = project_check.check(akv_project(tmp_path, TWO, files=files))
    message = next(f["message"] for f in result["findings"] if f["rule"] == "akv-legacy")
    assert "<config-name>::secret::carrier-api-key::0123abcd" in message


# ---------------------------------------------------------------- HashiCorp Vault properties provider

HCV_NS = 'xmlns:hashicorp-vault-properties="http://www.mulesoft.org/schema/mule/hashicorp-vault-properties"'
HCV_READ = "${hashicorp::applications/orders#apiKey}"
TOKEN_AUTH = '<hashicorp-vault-properties:token-authentication token="${vault.token}"/>'


def hcv_config(name: str = "Orders_Vault", auth: str = TOKEN_AUTH, address: str = "${vault.address}") -> str:
    return (
        f'<hashicorp-vault-properties:config name="{name}" address="{address}">'
        f"<hashicorp-vault-properties:authentication>{auth}</hashicorp-vault-properties:authentication>"
        "</hashicorp-vault-properties:config>"
    )


def hcv_project(tmp_path: Path, providers: str, *, files: dict[str, str] | None = None, extra: str = "") -> Path:
    envs = {
        "src/main/resources/dev.yaml": f'carrier:\n  host: "dev.example.com"\n  apiKey: "{HCV_READ}"\n',
        "src/main/resources/prod.yaml": f'carrier:\n  host: "example.com"\n  apiKey: "{HCV_READ}"\n',
        "src/main/resources/test.yaml": 'carrier:\n  host: "localhost"\n  apiKey: "test-only-value"\n',
    }
    root = project(tmp_path, {**envs, **(files or {})}, secure=providers, extra=extra)
    path = root / "src/main/mule/global.xml"
    path.write_text(path.read_text(encoding="utf-8").replace("<mule ", f"<mule {HCV_NS} ", 1), encoding="utf-8")
    return root


def hcv_rules(result: dict[str, Any], severity: str | None = None) -> list[str]:
    return [r for r in rules(result, severity) if r.startswith("hcv")]


def test_the_recommended_hashicorp_layout_is_clean(tmp_path):
    result = project_check.check(hcv_project(tmp_path, hcv_config()))
    assert result["status"] == "clean"
    assert result["findings"] == []


def test_two_hashicorp_configurations_are_an_error(tmp_path):
    result = project_check.check(hcv_project(tmp_path, hcv_config() + hcv_config("Billing_Vault")))
    assert hcv_rules(result, "error") == ["hcv-config-count"]


@pytest.mark.parametrize(
    ("read", "valid"),
    [
        ("applications/orders#apiKey", True),
        ("applications/nested#/credentials/0/key", True),
        ("v1.0/app.key#field", True),
        ("applications/nested#/a~1b/c~0d", True),
        ("applications/orders#odd~name", True),
        ("applications/orders", False),
        ("applications/orders#a#b", False),
        ("#apiKey", False),
        ("applications/orders#", False),
        ("/applications/orders#apiKey", False),
        ("applications/orders/#apiKey", False),
        ("applications//orders#apiKey", False),
        ("applications/./orders#apiKey", False),
        ("applications/../orders#apiKey", False),
        ("applications/nested#/a~2b", False),
    ],
)
def test_a_malformed_hashicorp_read_is_an_error(tmp_path, read, valid):
    files = {
        f"src/main/resources/{env}.yaml": f'carrier:\n  host: "h"\n  apiKey: "${{hashicorp::{read}}}"\n'
        for env in ("dev", "prod")
    }
    result = project_check.check(hcv_project(tmp_path, hcv_config(), files=files))
    assert hcv_rules(result, "error") == ([] if valid else ["hcv-key"])


def test_hashicorp_reads_without_a_configuration_warn(tmp_path):
    result = project_check.check(
        hcv_project(tmp_path, "", extra=f'<set-variable variableName="k" value="{HCV_READ}"/>')
    )
    assert hcv_rules(result, "warning") == ["hcv-config-missing"]


@pytest.mark.parametrize(
    ("auth", "extra_xml", "files", "expected"),
    [
        ('<hashicorp-vault-properties:token-authentication token="s.not-a-real-token"/>', "", {}, ["hcv-credentials"]),
        (TOKEN_AUTH, '<global-property name="vault.token" value="s.not-a-real-token"/>', {}, ["hcv-credentials"]),
        (
            '<hashicorp-vault-properties:approle-authentication roleId="${vault.roleId}" secretId="not-a-real-id"/>',
            "",
            {},
            ["hcv-credentials"],
        ),
        (
            '<hashicorp-vault-properties:ldap-authentication ldapUsername="svc-orders" ldapPassword="${vault.ldap}"/>',
            "",
            {"src/main/resources/common.yaml": 'vault:\n  ldap: "not-a-real-password"\n'},
            ["hcv-credentials"],
        ),
        (
            '<hashicorp-vault-properties:approle-authentication roleId="role-1234" secretId="${vault.secretId}"/>',
            "",
            {},
            [],
        ),
        (TOKEN_AUTH, "", {"src/main/resources/common.yaml": 'vault:\n  token: "${env.VAULT_TOKEN}"\n'}, []),
    ],
)
def test_a_vault_credential_stored_in_the_project_is_an_error(tmp_path, auth, extra_xml, files, expected):
    providers = hcv_config(auth=auth) + extra_xml
    if files:
        providers += '<configuration-properties file="common.yaml"/>'
    result = project_check.check(hcv_project(tmp_path, providers, files=files))
    assert hcv_rules(result, "error") == expected
    assert all("not-a-real" not in f["message"] for f in result["findings"])


def test_a_vault_setting_from_a_property_file_warns(tmp_path):
    files = {
        f"src/main/resources/{env}.yaml": f'carrier:\n  host: "h"\n  apiKey: "{HCV_READ}"\nvault:\n  address: "https://vault.example.com"\n'
        for env in ("dev", "prod")
    }
    result = project_check.check(hcv_project(tmp_path, hcv_config(), files=files))
    assert hcv_rules(result, "warning") == ["hcv-attribute-property"]


def test_the_provider_cannot_read_its_own_settings_from_vault(tmp_path):
    result = project_check.check(hcv_project(tmp_path, hcv_config(address="${hashicorp::infra/vault#address}")))
    assert "hcv-self-read" in hcv_rules(result, "error")


def test_tls_settings_are_not_checked(tmp_path):
    tls = (
        '<tls:context xmlns:tls="http://www.mulesoft.org/schema/mule/tls">'
        '<tls:trust-store path="${vault.truststore}" password="changeit"/></tls:context>'
    )
    providers = hcv_config().replace('address="${vault.address}">', f'address="${{vault.address}}">{tls}')
    files = {"src/main/resources/common.yaml": 'vault:\n  truststore: "truststore.jks"\n'}
    result = project_check.check(
        hcv_project(tmp_path, providers + '<configuration-properties file="common.yaml"/>', files=files)
    )
    assert hcv_rules(result) == []


# ---------------------------------------------------------------- AWS Secrets Manager properties provider

ASM_NS = 'xmlns:aws-sm="http://www.mulesoft.org/schema/mule/aws-secrets-manager-properties-override"'
ASM_READ = "${aws-secrets::orders-api-key}"


def asm_config(name: str = "Orders_Secrets", basic: str = 'region="${aws.region}"', role: str = "") -> str:
    role_xml = f"<aws-sm:role-connection {role}/>" if role else ""
    return f'<aws-sm:config name="{name}"><aws-sm:basic-connection {basic}/>{role_xml}</aws-sm:config>'


def asm_project(tmp_path: Path, providers: str, *, files: dict[str, str] | None = None, extra: str = "") -> Path:
    envs = {
        "src/main/resources/dev.yaml": f'carrier:\n  host: "dev.example.com"\n  apiKey: "{ASM_READ}"\n',
        "src/main/resources/prod.yaml": f'carrier:\n  host: "example.com"\n  apiKey: "{ASM_READ}"\n',
        "src/main/resources/test.yaml": 'carrier:\n  host: "localhost"\n  apiKey: "test-only-value"\n',
    }
    root = project(tmp_path, {**envs, **(files or {})}, secure=providers, extra=extra)
    path = root / "src/main/mule/global.xml"
    path.write_text(path.read_text(encoding="utf-8").replace("<mule ", f"<mule {ASM_NS} ", 1), encoding="utf-8")
    return root


def asm_rules(result: dict[str, Any], severity: str | None = None) -> list[str]:
    return [r for r in rules(result, severity) if r.startswith("asm")]


def test_the_recommended_aws_layout_is_clean(tmp_path):
    json_read = "<set-payload value=\"#[${aws-secrets::orders-json}.'myProject.demo.user']\"/>"
    result = project_check.check(asm_project(tmp_path, asm_config(), extra=json_read))
    assert result["status"] == "clean"
    assert result["findings"] == []


def test_two_aws_configurations_are_an_error(tmp_path):
    result = project_check.check(asm_project(tmp_path, asm_config() + asm_config("Billing_Secrets")))
    assert asm_rules(result, "error") == ["asm-config-count"]


@pytest.mark.parametrize(
    ("read", "expected"),
    [
        ("orders-api-key", []),
        ("prod/orders/api-key", []),
        ("arn:aws:secretsmanager:us-east-1:123456789012:secret:orders-AbCdEf", []),
        ("", ["asm-key"]),
        ("::orders-api-key", ["asm-key"]),
        ("secret::orders-api-key", ["asm-key-extra"]),
        ("orders-api-key::extra", ["asm-key-extra"]),
    ],
)
def test_the_aws_read_form(tmp_path, read, expected):
    files = {
        f"src/main/resources/{env}.yaml": f'carrier:\n  host: "h"\n  apiKey: "${{aws-secrets::{read}}}"\n'
        for env in ("dev", "prod")
    }
    result = project_check.check(asm_project(tmp_path, asm_config(), files=files))
    assert asm_rules(result) == expected


def test_aws_reads_without_a_configuration_warn(tmp_path):
    result = project_check.check(
        asm_project(tmp_path, "", extra=f'<set-variable variableName="k" value="{ASM_READ}"/>')
    )
    assert asm_rules(result, "warning") == ["asm-config-missing"]


@pytest.mark.parametrize(
    ("basic", "extra_xml", "files", "expected"),
    [
        (
            'region="us-east-1" accessKey="AKIANOTAREALKEY" secretKey="not-a-real-secret"',
            "",
            {},
            ["asm-credentials"] * 2,
        ),
        (
            'region="us-east-1" secretKey="${aws.secret}"',
            '<global-property name="aws.secret" value="not-a-real-secret"/>',
            {},
            ["asm-credentials"],
        ),
        (
            'region="us-east-1" secretKey="${aws.secret}"',
            "",
            {"src/main/resources/common.yaml": 'aws:\n  secret: "not-a-real-secret"\n'},
            ["asm-credentials"],
        ),
        ('region="us-east-1" accessKey="" secretKey=""', "", {}, []),
        ('region="us-east-1" accessKey="${aws.key}" secretKey="${aws.secret}"', "", {}, []),
    ],
)
def test_aws_access_keys_stored_in_the_project_are_an_error(tmp_path, basic, extra_xml, files, expected):
    providers = asm_config(basic=basic) + extra_xml
    if files:
        providers += '<configuration-properties file="common.yaml"/>'
    result = project_check.check(asm_project(tmp_path, providers, files=files))
    assert asm_rules(result, "error") == expected
    assert all("not-a-real" not in f["message"] and "AKIANOTAREALKEY" not in f["message"] for f in result["findings"])


def test_an_external_id_written_in_the_configuration_is_not_a_secret(tmp_path):
    role = 'roleARN="arn:aws:iam::123456789012:role/orders-reader" externalId="orders-external-id"'
    result = project_check.check(asm_project(tmp_path, asm_config(role=role)))
    assert asm_rules(result) == []


def test_aws_settings_from_a_property_file_warn(tmp_path):
    files = {
        f"src/main/resources/{env}.yaml": f'carrier:\n  host: "h"\n  apiKey: "{ASM_READ}"\naws:\n  endpoint: "https://vpce.example.com"\n'
        for env in ("dev", "prod")
    }
    basic = 'region="us-east-1" endpoint="${aws.endpoint}"'
    result = project_check.check(asm_project(tmp_path, asm_config(basic=basic), files=files))
    assert asm_rules(result, "warning") == ["asm-attribute-property"]


def test_the_aws_provider_cannot_read_its_own_settings(tmp_path):
    role = 'roleARN="${aws-secrets::infra-role}"'
    result = project_check.check(asm_project(tmp_path, asm_config(role=role)))
    assert "asm-self-read" in asm_rules(result, "error")


def team_file(root: Path, provider: str) -> Path:
    (root / "mule-conventions.yaml").write_text(f"version: 1\nconfiguration:\n  secrets-provider: {provider}\n")
    return root


@pytest.mark.parametrize("provider", ["hashicorp-vault", "secure-configuration-properties"])
def test_a_team_provider_that_the_project_does_not_configure_is_reported(tmp_path, provider):
    result = project_check.check(team_file(akv_project(tmp_path, ONE), provider))
    finding = next(f for f in result["findings"] if f["rule"] == "secrets-provider")
    assert finding["severity"] == "warning"
    assert f"names {provider}" in finding["message"]
    assert "configures azure-key-vault and not" in finding["message"]
    assert finding["file"] == "src/main/mule/global.xml"
    assert result["status"] == "clean"


def test_a_team_file_in_the_parent_folder_is_read_too(tmp_path):
    root = akv_project(tmp_path, ONE)
    team_file(root.parent, "hashicorp-vault")
    finding = next(f for f in project_check.check(root)["findings"] if f["rule"] == "secrets-provider")
    assert "names hashicorp-vault" in finding["message"]
    assert "../mule-conventions.yaml (in the parent folder)" in finding["message"]


def test_the_team_provider_next_to_another_source_is_not_reported(tmp_path):
    root = team_file(akv_project(tmp_path, ONE + SECURE), "azure-key-vault")
    assert "secrets-provider" not in rules(project_check.check(root))


@pytest.mark.parametrize("team", ["", "other", "azure-key-vault"])
def test_no_secrets_provider_finding_without_a_mismatch_set_by_the_team(tmp_path, team):
    root = akv_project(tmp_path, ONE)
    if team:
        team_file(root, team)
    assert "secrets-provider" not in rules(project_check.check(root))


def test_a_project_without_any_secret_source_is_not_reported(tmp_path):
    root = team_file(project(tmp_path, ENVS), "hashicorp-vault")
    assert "secrets-provider" not in rules(project_check.check(root))


def test_an_import_from_outside_the_project_hides_the_secrets_provider_finding(tmp_path):
    root = team_file(akv_project(tmp_path, ONE, extra='<import file="library-config.xml"/>'), "hashicorp-vault")
    assert "secrets-provider" not in rules(project_check.check(root))


def test_an_invalid_team_file_does_not_stop_project_check(tmp_path):
    root = team_file(akv_project(tmp_path, ONE), "azure-keyvault")
    assert "secrets-provider" not in rules(project_check.check(root))


def test_the_first_finding_of_a_rule_names_its_reference():
    findings = [
        project_check.Finding("error", "akv-config-missing", "First."),
        project_check.Finding("error", "akv-config-missing", "Second."),
        project_check.Finding("warning", "secrets-provider", "Other."),
    ]
    project_check._point_to_references(findings)
    assert findings[0].message == "First. See references/azure-key-vault.md."
    assert findings[1].message == "Second."
    assert findings[2].message == "Other."


def _reads(keys: list[str]) -> str:
    return "".join(f'<set-payload value="${{{key}}}"/>' for key in keys)


@pytest.mark.parametrize(("count", "summarized"), [(6, True), (4, False)])
def test_an_environment_file_that_lacks_most_keys_gets_one_finding(tmp_path, count, summarized):
    keys = [f"k{i}" for i in range(count)]
    full = "".join(f'k{i}: "v"\n' for i in range(count)) + 'carrier:\n  host: "a"\n'
    files = {
        "src/main/resources/dev.yaml": full,
        "src/main/resources/test.yaml": full.replace('k0: "v"\n', ""),
        "src/main/resources/prod.yaml": 'carrier:\n  host: "b"\n',
    }
    result = project_check.check(project(tmp_path, files, extra=_reads(keys)))
    parity = [f for f in result["findings"] if f["rule"] == "env-parity"]
    if summarized:
        [single, summary] = sorted(parity, key=lambda f: f["message"])
        assert summary["message"].startswith(f"The prod file lacks {count} of the {count + 1} keys")
        assert summary["file"] == "src/main/resources/prod.yaml"
        assert "'k5'" in summary["message"]
        assert "does not start" in summary["message"]
        assert single["message"].startswith("'k0' is read by the configuration but missing for test.")
    else:
        assert len(parity) == count  # one per key, prod listed in each
        assert all("prod" in f["message"] for f in parity)


def test_a_shared_file_that_the_environment_pattern_matches_is_not_an_environment(tmp_path):
    files = {**ENVS, "src/main/resources/common.yaml": 'other: "x"\n'}
    result = project_check.check(project(tmp_path, files))
    assert result["environments"] == ["dev", "prod", "test"]
    assert "env-parity" not in rules(result)


@pytest.mark.parametrize(("lacking", "checked", "summarized"), [(5, 10, True), (5, 11, False)])
def test_the_summary_needs_half_of_the_keys(tmp_path, lacking, checked, summarized):
    keys = [f"k{i}" for i in range(checked)]
    full = "".join(f'{key}: "v"\n' for key in keys)
    files = {
        "src/main/resources/dev.yaml": full,
        "src/main/resources/prod.yaml": "".join(f'{key}: "v"\n' for key in keys[lacking:]),
    }
    result = project_check.check(project(tmp_path, files, extra=_reads([*keys, "k0"])))
    parity = [f for f in result["findings"] if f["rule"] == "env-parity"]
    assert len(parity) == (1 if summarized else lacking)


def test_a_shared_name_set_as_the_environment_is_an_environment(tmp_path):
    files = {**ENVS, "src/main/resources/default.yaml": 'carrier:\n  host: "x"\n'}
    root = project(tmp_path, files)
    xml = root / "src/main/mule/global.xml"
    xml.write_text(xml.read_text().replace('value="dev"', 'value="default"'))
    assert "default" in project_check.check(root)["environments"]


def test_a_generated_looking_secret_in_a_plain_file_is_a_warning(tmp_path):
    secret = "Xk9fP2mQ7rT4vW8z"
    dev = f'carrier:\n  host: "a"\n  password: "{secret}"\n  token: "${{t}}"\n  apiKey: "changeme"\n'
    files = {
        **ENVS,
        "src/main/resources/dev.yaml": dev,
        "src/main/resources/api.properties": f"client.secret = {secret}\n",
        "src/test/resources/test.yaml": f'carrier:\n  host: "b"\n  password: "{secret}"\n',
        "src/main/mule/api.xml": f'<mule {NS}><configuration-properties file="api.properties"/></mule>',
    }
    result = project_check.check(project(tmp_path, files))
    found = [f for f in result["findings"] if f["rule"] == "plain-secret"]
    assert sorted((f["file"], f["line"]) for f in found) == [
        ("src/main/resources/api.properties", 1),
        ("src/main/resources/dev.yaml", 3),
    ]
    assert all(secret not in json.dumps(f) for f in result["findings"])
    assert all(f["severity"] == "warning" for f in found)


@pytest.mark.parametrize(
    ("line", "reported"),
    [
        pytest.param('oauth.token: "https://login.example.com/AbCd1234efGh/oauth2/token"', False, id="url"),
        pytest.param('sftp.privateKey: "certs/MyApp-Prod-Key2.pem"', False, id="key file"),
        pytest.param('db.password: "Set in Runtime Manager 1 Please"', False, id="sentence"),
        pytest.param(
            'sap.endpoints.get-x-csrf-token: "sap/opu/odata/SAP/API_V2_SRV/?sap-client=100"',
            False,
            id="path with query",
        ),
        pytest.param('auth.token: "/sap/bc/Rest/Get_Token1/?client=100"', False, id="absolute path with query"),
        pytest.param('aws.secretKey: "wJalr/XUtnFEMI/2K7MDENG/bPxRfiCY"', True, id="secret with slashes"),
        pytest.param('auth.token: "Bearer eyJhbGciOiJIUzI1NiJ9abc"', True, id="bearer value"),
        pytest.param('aws.secretKey: "wJalrXUtnFEMI2K7MDENGbPxRfiCY"', True, id="secret key"),
    ],
)
def test_values_that_are_not_secrets_are_not_reported(tmp_path, line, reported):
    files = {**ENVS, "src/main/resources/dev.yaml": f'carrier:\n  host: "a"\n{line}\n'}
    result = project_check.check(project(tmp_path, files))
    assert ("plain-secret" in rules(result)) is reported


def test_a_generated_looking_secret_in_a_global_property_is_a_warning(tmp_path):
    secret = "Xk9fP2mQ7rT4vW8z"
    extra = (
        "</flow>\n"
        f'  <global-property name="vault.client.secret" value="{secret}"/>\n'
        f'  <global-property name="vault.encrypt.key" value="{secret}Ab1"/>\n'
        '  <global-property name="vault.client.id" value="Abcdef0123456789Xyz"/>\n'
        '  <global-property name="routing.key" value="Abcdef0123456789Xyz"/>\n'
        '  <global-property name="db.password" value="${db.password}"/>\n'
        '  <flow name="g"><logger/>'
    )
    result = project_check.check(project(tmp_path, ENVS, extra=extra))
    found = [f for f in result["findings"] if f["rule"] == "plain-secret"]
    assert sorted((f["file"], f["line"], f["message"].split("'")[1]) for f in found) == [
        ("src/main/mule/global.xml", 6, "vault.client.secret"),
        ("src/main/mule/global.xml", 7, "vault.encrypt.key"),
    ]
    assert all(secret not in json.dumps(f) for f in result["findings"])


DEPLOY_POM = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <build><plugins><plugin>
    <groupId>org.mule.tools.maven</groupId><artifactId>mule-maven-plugin</artifactId>
    <configuration>
      <{section}>
        <properties>
          <anypoint.platform.client_id>${{ID}}</anypoint.platform.client_id>
          <anypoint.platform.client_secret>${{SECRET}}</anypoint.platform.client_secret>
        </properties>
        <secureProperties>
          <secure.key>${{KEY}}</secure.key>
        </secureProperties>
      </{section}>
    </configuration>
  </plugin></plugins></build>
</project>
"""


@pytest.mark.parametrize(
    ("section", "where", "reported"),
    [
        pytest.param("runtimeFabricDeployment", "pom.xml", True, id="runtime fabric"),
        pytest.param("cloudhub2Deployment", ".github/config/deployment-pom.xml", True, id="ch2 in a ci pom"),
        pytest.param("cloudHubDeployment", "pom.xml", False, id="cloudhub 1 has no secureProperties"),
    ],
)
def test_a_secret_in_plain_deployment_properties_is_a_warning(tmp_path, section, where, reported):
    files = {**ENVS, where: DEPLOY_POM.format(section=section)}
    result = project_check.check(project(tmp_path, files))
    found = [f for f in result["findings"] if f["rule"] == "deploy-plain-secret"]
    if not reported:
        assert found == []
        return
    [finding] = found
    assert (finding["file"], finding["line"], finding["severity"]) == (where, 9, "warning")
    assert "'anypoint.platform.client_secret'" in finding["message"]
    assert "pom-and-artifact.md" in finding["message"]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param('<import file="from-a-library.xml"/>', "an imported file", id="imported"),
        pytest.param("", "the deployment.", id="deployment only"),
        pytest.param('<global-property name="carrier.host" value="x"/>', None, id="global property"),
    ],
)
def test_properties_without_any_property_file_say_nothing_was_checked(tmp_path, body, expected):
    flow = f'<mule {NS}>\n  {body}\n  <flow name="f"><set-payload value="${{carrier.host}}"/></flow>\n</mule>\n'
    result = project_check.check(project(tmp_path, {"src/main/mule/global.xml": flow}))
    found = [f for f in result["findings"] if f["rule"] == "property-files"]
    if expected is None:
        assert found == []
        return
    [finding] = found
    assert finding["severity"] == "warning"
    assert "no property file was checked" in finding["message"]
    assert expected in finding["message"]


PARENT_POM = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <groupId>com.example</groupId><artifactId>parent</artifactId><version>1.0.0</version><packaging>pom</packaging>
  <build><pluginManagement><plugins><plugin>
    <groupId>com.mulesoft.munit.tools</groupId><artifactId>munit-maven-plugin</artifactId><version>3.7.5</version>
  </plugin></plugins></pluginManagement></build>
</project>
"""
CHILD_POM = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <parent><groupId>com.example</groupId><artifactId>parent</artifactId><version>1.0.0</version></parent>
  <artifactId>app</artifactId>
</project>
"""


MULE_PLUGIN = """<plugin><groupId>org.mule.tools.maven</groupId><artifactId>mule-maven-plugin</artifactId>
    <configuration><cloudhub2Deployment><muleVersion>${deploy.version}</muleVersion></cloudhub2Deployment>
    </configuration></plugin>"""


def runtime_poms(parent: dict[str, str], child: dict[str, str]) -> tuple[str, str]:
    """A parent POM with both plugins, whose versions are properties, and a child; each sets some properties."""

    def properties(values: dict[str, str]) -> str:
        return "<properties>" + "".join(f"<{k}>{v}</{k}>" for k, v in values.items()) + "</properties>"

    managed = PARENT_POM.replace(
        "<version>3.7.5</version>",
        "<version>3.7.5</version><configuration><runtimeVersion>${app.runtime}</runtimeVersion></configuration>",
    ).replace("</plugins></pluginManagement>", f"{MULE_PLUGIN}</plugins></pluginManagement>")
    return (
        managed.replace("<build>", properties(parent) + "<build>"),
        CHILD_POM.replace("</project>", properties(child) + "</project>"),
    )


@pytest.mark.parametrize(
    ("parent", "child", "named"),
    [
        ({"app.runtime": "4.4.0", "deploy.version": "4.4.0"}, {}, ["4.4.0 (muleVersion", "4.4.0 (runtimeVersion"]),
        ({"app.runtime": "4.4.0", "deploy.version": "4.5.0:1e"}, {"app.runtime": "4.9.9"}, ["4.5.0:1e (muleVersion"]),
        ({"app.runtime": "4.4.0"}, {"app.runtime": "4.9.9"}, []),  # the child has moved to 4.9; the other is unknown
        ({"app.runtime": "4.9.22", "deploy.version": "4.9.0:1e-java17"}, {}, []),
        ({"app.runtime": "${mule}", "mule": "4.6.25"}, {}, ["4.6.25 (runtimeVersion"]),
    ],
)
def test_a_mule_version_before_4_9_is_named_with_its_place(tmp_path, parent, child, named):
    pom, own = runtime_poms(parent, child)
    (tmp_path / "pom.xml").write_text(pom, encoding="utf-8")
    files = {**ENVS, "pom.xml": own, "mule-artifact.json": '{"minMuleVersion": "4.4.0"}'}
    result = project_check.check(project(tmp_path, files))
    found = [f for f in result["findings"] if f["rule"] == "old-runtime"]
    assert [f["severity"] for f in found] == ["warning"] * bool(named)
    assert all(f"Mule {name}" in found[0]["message"] for name in named)
    assert result["status"] == "clean"


def test_the_munit_runtime_of_a_parent_is_compared_with_min_mule_version(tmp_path):
    pom, own = runtime_poms({"app.runtime": "4.9.9"}, {})
    (tmp_path / "pom.xml").write_text(pom, encoding="utf-8")
    artifact = '{"minMuleVersion": "4.10.0", "javaSpecificationVersions": ["17"]}'
    result = project_check.check(project(tmp_path, {**ENVS, "pom.xml": own, "mule-artifact.json": artifact}))
    assert [(f["severity"], f["rule"]) for f in result["findings"]] == [("error", "artifact")]


def test_a_low_min_mule_version_on_mule_4_9_is_not_an_old_runtime(tmp_path):
    files = {**ENVS, "pom.xml": RUNTIME_POM, "mule-artifact.json": '{"minMuleVersion": "4.4.0"}'}
    assert project_check.check(project(tmp_path, files))["findings"] == []


def test_start_declares_the_munit_plugin_of_a_parent_pom_and_keeps_the_parent(tmp_path, monkeypatch):
    (tmp_path / "pom.xml").write_text(PARENT_POM, encoding="utf-8")
    root = project(tmp_path, {**ENVS, "pom.xml": CHILD_POM})
    seen: dict[str, str] = {}

    def fake_run(work: Path, maven: list[str], **options: Any) -> dict[str, Any]:  # noqa: ANN401
        seen["pom"] = (work / "pom.xml").read_text(encoding="utf-8")
        seen["parent"] = str((work / "../../../pom.xml").resolve())
        return {"status": "passed", "findings": []}

    monkeypatch.setattr(project_check, "run_tests", fake_run)
    result = project_check.check(root, starts=["prod"], maven=["mvn"])
    assert result["starts"] == [{"environment": "prod", "status": "started"}]
    assert "<artifactId>munit-maven-plugin</artifactId>" in seen["pom"]
    assert "<mule.env>prod</mule.env>" in seen["pom"]
    assert "<relativePath>../../../pom.xml</relativePath>" in seen["pom"]
    assert seen["parent"] == str((tmp_path / "pom.xml").resolve())


def test_start_with_a_parent_pom_that_is_not_there_is_a_usage_error(tmp_path, monkeypatch):
    monkeypatch.setattr(project_check, "local_repository", lambda: tmp_path / "empty-repository")
    root = project(tmp_path, {**ENVS, "pom.xml": CHILD_POM})
    with pytest.raises(project_check.UsageError, match="parent POM is neither next to the project"):
        project_check.check(root, starts=["prod"], maven=["mvn"])


def test_a_property_file_with_a_name_this_check_cannot_resolve_is_not_reported_as_missing(tmp_path):
    flow = (
        f'<mule {NS}>\n  <configuration-properties file="${{region}}-${{mule.env}}.yaml"/>\n'
        '  <flow name="f"><set-payload value="${carrier.host}"/></flow>\n</mule>\n'
    )
    result = project_check.check(project(tmp_path, {"src/main/mule/global.xml": flow}))
    assert "property-files" not in rules(result)


def test_one_property_without_a_property_file_is_singular(tmp_path):
    flow = f'<mule {NS}>\n  <flow name="f"><set-payload value="${{carrier.host}}"/></flow>\n</mule>\n'
    result = project_check.check(project(tmp_path, {"src/main/mule/global.xml": flow}))
    [finding] = [f for f in result["findings"] if f["rule"] == "property-files"]
    assert "reads 1 property," in finding["message"]


def test_a_deployment_section_for_another_target_than_the_team_file_is_a_warning(tmp_path):
    files = {
        **ENVS,
        "pom.xml": DEPLOY_POM.format(section="runtimeFabricDeployment"),
        "mule-conventions.yaml": "version: 1\ndeployment:\n  target: cloudhub2\n",
    }
    result = project_check.check(project(tmp_path, files))
    [finding] = [f for f in result["findings"] if f["rule"] == "deployment-target"]
    assert (finding["file"], finding["line"], finding["severity"]) == ("pom.xml", 6, "warning")
    assert "deploys to runtime-fabric (runtimeFabricDeployment)" in finding["message"]
    assert "deployment.target to cloudhub2" in finding["message"]


def test_a_deployment_section_repeated_in_profiles_is_one_warning(tmp_path):
    section = "<runtimeFabricDeployment/>"
    pom = (
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><profiles>'
        f"<profile><build><plugins><plugin><configuration>{section}</configuration></plugin></plugins></build></profile>"
        f"<profile><build><plugins><plugin><configuration>{section}</configuration></plugin></plugins></build></profile>"
        "</profiles></project>"
    )
    files = {**ENVS, "pom.xml": pom, "mule-conventions.yaml": "version: 1\ndeployment:\n  target: cloudhub2\n"}
    result = project_check.check(project(tmp_path, files))
    assert len([f for f in result["findings"] if f["rule"] == "deployment-target"]) == 1


DB_NS = 'xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:db="http://www.mulesoft.org/schema/mule/db"'
DRIVER = "org.example.net.jdbc.Driver"
GROUP = ("org.example.db", "org.apache.derby")


def library(repository: Path, artifact: str, *entries: str, needs: str = "") -> None:
    """A library of the group org.example.db with its POM in the local Maven repository, or of Derby."""
    folder = repository / GROUP[artifact.startswith("derby")].replace(".", "/") / artifact / "1.0.0"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / f"{artifact}-1.0.0.jar", "w") as jar:
        for entry in entries:
            jar.writestr(entry, "")
    (folder / f"{artifact}-1.0.0.pom").write_text(
        f'<project xmlns="http://maven.apache.org/POM/4.0.0"><artifactId>{artifact}</artifactId>'
        f"<dependencies>{needs}</dependencies></project>",
        encoding="utf-8",
    )


def coordinates(element: str, artifact: str, more: str = "") -> str:
    group = GROUP[artifact.startswith("derby")]
    return f"<{element}><groupId>{group}</groupId><artifactId>{artifact}</artifactId>{more}</{element}>"


def driver_findings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    needs: list[str],
    shared: list[str],
    connection: str = f'<db:generic-connection url="${{db.url}}" driverClassName="{DRIVER}"/>',
    more: str = "",
) -> list[dict[str, Any]]:
    """Findings for a project whose local repository holds db-client, db-tools (the driver class), db-all, which
    depends on db-tools, and three jars of Derby with db-derby, which depends on derbyclient."""
    repository = tmp_path / "repository"
    library(repository, "db-client", "org/example/net/client/Driver.class")
    library(repository, "db-tools", DRIVER.replace(".", "/") + ".class", "com/mysql/cj/jdbc/Driver.class")
    library(repository, "db-all", needs=coordinates("dependency", "db-tools", "<version>1.0.0</version>"))
    library(repository, "db-lost", needs=coordinates("dependency", "db-elsewhere", "<version>1.0.0</version>"))
    library(repository, "derby", "org/apache/derby/iapi/jdbc/AutoloadedDriver.class")
    library(repository, "derbyclient", "org/apache/derby/client/ClientAutoloadedDriver.class")
    library(repository, "derbytools", *(f"org/apache/derby/jdbc/{n}Driver.class" for n in ("Client", "Embedded")))
    library(repository, "db-derby", needs=coordinates("dependency", "derbyclient", "<version>1.0.0</version>"))
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={repository}")
    listed = "".join(coordinates("sharedLibrary", name) for name in shared)
    pom = (
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><build><plugins><plugin>'
        f"<artifactId>mule-maven-plugin</artifactId><configuration><sharedLibraries>{listed}</sharedLibraries>{more}"
        "</configuration></plugin></plugins></build><dependencies>"
        + "".join(
            coordinates("dependency", name, f"<version>1.0.0</version><scope>{scope or 'compile'}</scope>")
            for name, _, scope in (need.partition("@") for need in needs)
        )
        + "</dependencies></project>"
    )
    config = f'<mule {DB_NS}>\n  <db:config name="d">\n    {connection}\n  </db:config>\n</mule>\n'
    result = project_check.check(project(tmp_path, {"pom.xml": pom, "src/main/mule/global.xml": config}))
    return [f for f in result["findings"] if f["rule"] == "driver-library"]


@pytest.mark.parametrize(
    ("needs", "shared", "expected"),
    [
        (["db-tools"], [], "lists no <sharedLibrary>. "),
        (["db-client", "db-tools"], ["db-client"], "the listed libraries (db-client) do not hold it"),
        (["db-client"], ["db-client"], "db-tools holds it. Add it as a <dependency>, and list <sharedLibrary>"),
        (["db-client"], [], "db-tools holds it. Add it as a <dependency>, and list <sharedLibrary>"),
        (["db-client", "db-tools"], ["db-client"], "db-tools holds it. List <sharedLibrary><groupId>org.example.db"),
        (["db-tools@test"], [], "has the scope test, so it is not in the packaged application. "),
        (["db-tools@test"], ["db-tools"], "Remove that scope from its <dependency>, and list <sharedLibrary>"),
    ],
)
def test_a_driver_class_in_no_shared_library_is_an_error(tmp_path, monkeypatch, needs, shared, expected):
    [finding] = driver_findings(tmp_path, monkeypatch, needs=needs, shared=shared)
    assert (finding["file"], finding["line"], finding["severity"]) == ("src/main/mule/global.xml", 3, "error")
    assert expected in finding["message"]
    assert DRIVER in finding["message"]


@pytest.mark.parametrize(
    ("needs", "shared", "more"),
    [
        pytest.param(["db-tools"], ["db-tools"], "", id="listed"),
        pytest.param(["db-all"], ["db-all"], "", id="a dependency of a listed library holds it"),
        pytest.param(["db-lost"], ["db-lost"], "", id="a dependency of a listed library is not local"),
        pytest.param(["db-client"], ["db-client", "db-unknown"], "", id="a listed library is not local"),
        pytest.param(["db-tools@provided"], [], "", id="the runtime gives it"),
        pytest.param(["db-tools"], [], "<additionalPluginDependencies/>", id="given to the connector alone"),
        pytest.param(["db-tools"], [], "<classifier>mule-domain</classifier>", id="a domain"),
    ],
)
def test_a_driver_class_that_is_or_may_be_shared_is_not_reported(tmp_path, monkeypatch, needs, shared, more):
    assert not driver_findings(tmp_path, monkeypatch, needs=needs, shared=shared, more=more)


@pytest.mark.parametrize(
    ("connection", "reported"),
    [
        ('<db:my-sql-connection host="h" port="1" user="u" password="p"/>', True),
        ('<db:generic-connection url="u" driverClassName="${db.driver}"/>', False),
        ('<db:generic-connection url="u"/>', False),
        ('<db:data-source-connection dataSourceRef="ds"/>', False),
    ],
)
def test_the_driver_of_a_typed_connection_is_checked_and_an_unknown_one_is_not(
    tmp_path, monkeypatch, connection, reported
):
    found = driver_findings(tmp_path, monkeypatch, needs=["db-tools"], shared=[], connection=connection)
    assert [f["message"].split(" loads")[0] for f in found] == (["db:my-sql-connection"] if reported else [])


@pytest.mark.parametrize(
    ("needs", "shared"),
    [
        (["db-client", "db-tools"], ["db-client"]),
        (["db-client@test", "db-tools"], []),
        (["db-client@provided", "db-tools"], []),
    ],
)
def test_a_jar_that_is_listed_or_not_packaged_is_not_named_too(tmp_path, monkeypatch, needs, shared):
    [finding] = driver_findings(tmp_path, monkeypatch, needs=needs, shared=shared)
    assert "db-client</artifactId>" not in finding["message"]
    assert "in the same way" not in finding["message"]


@pytest.mark.parametrize(
    ("driver", "needs", "shared", "expected"),
    [
        ("Client", ["derbyclient", "derbytools"], ["derbytools"], 'driver found"); '),
        ("Client", ["derbyclient", "derbytools"], ["derbytools"], " List <sharedLibrary>"),
        ("Embedded", ["derby", "derbytools"], ["derbytools"], "the rest of this driver is in derby, which"),
        ("Embedded", ["derbytools"], ["derbytools"], "operation fails; a test"),
        ("Embedded", ["derbytools"], ["derbytools"], "Add it as a <dependency>, and list <sharedLibrary>"),
        ("Client", ["derbyclient@test", "derbytools"], ["derbytools"], "Remove that scope, and list <sharedLibrary>"),
        ("Client", ["derbyclient", "derbytools"], ["derbyclient"], "derbytools holds it. List"),
        ("Client", ["derbyclient", "derbytools"], [], "This driver needs derbyclient in the same way"),
        ("Client", ["derbyclient", "derbytools"], ["derbyclient", "derbytools"], None),
        ("Client", ["derbyclient", "derbytools", "derby"], ["derbyclient", "derbytools"], None),
        ("Embedded", ["derby", "derbytools"], ["derby", "derbytools"], None),
        ("Client", ["db-derby", "derbytools"], ["db-derby", "derbytools"], None),
        ("Client", ["derbyclient@provided", "derbytools"], ["derbytools"], None),
    ],
)
def test_a_derby_driver_needs_two_jars(tmp_path, monkeypatch, driver, needs, shared, expected):
    connection = f'<db:generic-connection url="u" driverClassName="org.apache.derby.jdbc.{driver}Driver"/>'
    found = driver_findings(tmp_path, monkeypatch, needs=needs, shared=shared, connection=connection)
    assert len(found) == (expected is not None)
    assert not found or expected in found[0]["message"]


@pytest.mark.parametrize(
    ("needs", "shared"),
    [(["derbyclient@provided", "derbytools"], []), (["db-derby", "derbytools"], ["db-derby"])],
)
def test_a_second_derby_jar_that_is_there_is_not_named(tmp_path, monkeypatch, needs, shared):
    connection = '<db:generic-connection url="u" driverClassName="org.apache.derby.jdbc.ClientDriver"/>'
    [finding] = driver_findings(tmp_path, monkeypatch, needs=needs, shared=shared, connection=connection)
    assert "derbytools holds it" in finding["message"]
    assert "in the same way" not in finding["message"]


@pytest.mark.parametrize("shared", [["db-tools"], ["db-all"]])
def test_the_poms_of_a_driver_can_have_no_namespace(tmp_path, monkeypatch, shared):
    original = Path.write_text

    def without_namespace(path: Path, text: str, encoding: str) -> int:
        return original(path, text.replace(' xmlns="http://maven.apache.org/POM/4.0.0"', ""), encoding=encoding)

    monkeypatch.setattr(Path, "write_text", without_namespace)
    assert not driver_findings(tmp_path, monkeypatch, needs=shared, shared=shared)
    assert "xmlns" not in (tmp_path / "app" / "pom.xml").read_text(encoding="utf-8")


def test_a_driver_is_reported_with_another_prefix_and_an_artifact_named_like_a_domain(tmp_path, monkeypatch):
    connection = f'<x:generic-connection xmlns:x="http://www.mulesoft.org/schema/mule/db" driverClassName="{DRIVER}"/>'
    [finding] = driver_findings(
        tmp_path, monkeypatch, needs=["db-tools"], shared=[], connection=connection, more="<name>mule-domain-app</name>"
    )
    assert finding["line"] == 3
