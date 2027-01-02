import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import conventions
import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "shared" / "scripts" / "conventions.py"


def write_team_file(project: Path, text: str) -> None:
    (project / conventions.TEAM_FILE).write_text(text, encoding="utf-8")


def rule_ids(result: dict[str, Any]) -> set[str]:
    return {rule["id"] for section in result.values() if isinstance(section, dict) for rule in section.get("rules", [])}


def test_default_profile_is_valid_and_typed():
    default = conventions.load_file(conventions.DEFAULT_FILE, team=False)
    assert default["runtime"] == {"mule": "4.9", "java": 17}
    assert default["testing"]["coverage-application"] == 80
    assert default["testing"]["coverage-fail-build"] is True
    assert default["testing"]["secrets"] == "test-properties"
    assert default["configuration"]["secrets-provider"] == "secure-configuration-properties"
    assert default["messaging"]["vm-queues"] is False
    assert default["naming"]["layer-tokens"]["process"] == "prc"


def test_project_without_team_file_gets_the_default(tmp_path):
    result = conventions.effective(tmp_path)
    assert result["team_file"] is None
    assert result["team_keys"] == []
    assert result["conventions"]["errors"]["custom-namespace"] == "APP"


def test_team_file_in_the_parent_folder_serves_each_application(tmp_path):
    write_team_file(tmp_path, "version: 1\nerrors:\n  custom-namespace: ORDERS\n")
    for name in ("app-a", "app-b"):
        (tmp_path / name).mkdir()
        result = conventions.effective(tmp_path / name)
        assert result["team_file"] == str((tmp_path / conventions.TEAM_FILE).resolve())
        assert result["conventions"]["errors"]["custom-namespace"] == "ORDERS"


def test_team_file_of_the_project_wins_over_the_parent_folder(tmp_path):
    write_team_file(tmp_path, "version: 1\nerrors:\n  custom-namespace: ORDERS\n")
    app = tmp_path / "app"
    app.mkdir()
    write_team_file(app, "version: 1\nerrors:\n  custom-namespace: BILLING\n")
    result = conventions.effective(app)
    assert result["team_file"] == str((app / conventions.TEAM_FILE).resolve())
    assert result["conventions"]["errors"]["custom-namespace"] == "BILLING"


def test_team_file_two_levels_up_is_not_used(tmp_path):
    write_team_file(tmp_path, "version: 1\nerrors:\n  custom-namespace: ORDERS\n")
    app = tmp_path / "group" / "app"
    app.mkdir(parents=True)
    assert conventions.effective(app)["team_file"] is None


def test_a_linked_project_uses_the_parent_of_its_real_folder(tmp_path):
    real = tmp_path / "elsewhere" / "app"
    real.mkdir(parents=True)
    group = tmp_path / "group"
    group.mkdir()
    write_team_file(group, "version: 1\nerrors:\n  custom-namespace: ORDERS\n")
    write_team_file(real.parent, "version: 1\nerrors:\n  custom-namespace: BILLING\n")
    (group / "app").symlink_to(real, target_is_directory=True)
    result = conventions.effective(group / "app")
    assert result["team_file"] == str((real.parent / conventions.TEAM_FILE).resolve())


def test_cli_finds_the_parent_team_file_from_a_relative_project(tmp_path):
    write_team_file(tmp_path, "version: 1\nerrors:\n  custom-namespace: ORDERS\n")
    (tmp_path / "app").mkdir()
    done = run_cli("--project", ".", cwd=tmp_path / "app")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["conventions"]["errors"]["custom-namespace"] == "ORDERS"


def test_team_file_overrides_settings_and_reports_them(tmp_path):
    write_team_file(tmp_path, "version: 1\nerrors:\n  custom-namespace: ORDERS\ntesting:\n  coverage-application: 90\n")
    result = conventions.effective(tmp_path)
    effective = result["conventions"]
    assert effective["errors"]["custom-namespace"] == "ORDERS"
    assert effective["errors"]["global-handler-file"] == "error-handling.xml"
    assert effective["testing"]["coverage-application"] == 90
    assert result["team_keys"] == ["errors.custom-namespace", "testing.coverage-application"]


def test_team_rules_add_replace_and_disable(tmp_path):
    write_team_file(
        tmp_path,
        "version: 1\n"
        "errors:\n"
        "  rules:\n"
        "    - id: ERR-01\n      severity: must\n      text: Replaced text.\n"
        "    - id: TEAM-01\n      severity: should\n      text: A team rule.\n"
        "messaging:\n"
        "  rules:\n"
        "    - id: MSG-02\n      severity: off\n      text: Not used here.\n",
    )
    result = conventions.effective(tmp_path)
    errors = {rule["id"]: rule for rule in result["conventions"]["errors"]["rules"]}
    assert errors["ERR-01"] == {"id": "ERR-01", "severity": "must", "text": "Replaced text."}
    assert "TEAM-01" in errors
    assert "MSG-02" not in rule_ids(result["conventions"])
    assert result["disabled_rules"] == ["MSG-02"]
    assert result["team_keys"] == ["ERR-01", "TEAM-01", "MSG-02"]


def team_rule(rule_id: str, severity: str, text: str = "") -> str:
    return f"version: 1\nerrors:\n  rules:\n    - id: {rule_id}\n      severity: {severity}\n" + (
        f"      text: {text}\n" if text else ""
    )


def test_a_rule_that_is_off_needs_no_text(tmp_path):
    write_team_file(tmp_path, team_rule("ERR-01", "off"))
    result = conventions.effective(tmp_path)
    assert "ERR-01" not in rule_ids(result["conventions"])
    assert (result["disabled_rules"], result["warnings"]) == (["ERR-01"], [])


@pytest.mark.parametrize(
    ("rule", "part"),
    [
        (team_rule("ERR-1", "off"), "so it does not change ERR-01. To change that rule, write ERR-01"),
        (team_rule("ERR-001", "must", "Another text."), "so it does not change ERR-01"),
        (team_rule("ERR-77", "off"), "ERR-77 is off, but no rule has this id"),
        (team_rule("TEAM-07", "off", "A rule of the team, not used now."), ""),
        (team_rule("ERR-10", "must", "A rule of the team."), ""),
        (team_rule("ERR-1", "off").replace("version: 1", "version: 1\nextends: none"), ""),
    ],
)
def test_a_rule_id_that_no_rule_has_is_a_warning(tmp_path, rule, part):
    write_team_file(tmp_path, rule)
    warnings = conventions.effective(tmp_path)["warnings"]
    assert len(warnings) == bool(part)
    assert all(part in warning for warning in warnings)


def test_a_team_file_with_the_ending_yml_is_a_warning(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (tmp_path / "mule-conventions.yml").write_text("version: 1\n", encoding="utf-8")
    result = conventions.effective(app)
    assert result["team_file"] is None
    [warning] = result["warnings"]
    assert "mule-conventions.yml is not read: rename it to mule-conventions.yaml" in warning
    write_team_file(app, "version: 1\n")
    assert conventions.effective(app)["warnings"] == []


def test_extends_none_ignores_the_default(tmp_path):
    write_team_file(tmp_path, "version: 1\nextends: none\nruntime:\n  java: 17\n")
    effective = conventions.effective(tmp_path)["conventions"]
    assert effective == {"version": 1, "runtime": {"java": 17}}


def test_map_settings_merge_key_by_key(tmp_path):
    write_team_file(tmp_path, "version: 1\nnaming:\n  layer-tokens:\n    process: proc\n")
    result = conventions.effective(tmp_path)
    assert result["conventions"]["naming"]["layer-tokens"] == {"experience": "exp", "process": "proc", "system": "sys"}
    assert result["team_keys"] == ["naming.layer-tokens.process"]


def test_merge_does_not_change_the_default():
    default = conventions.load_file(conventions.DEFAULT_FILE, team=False)
    team = conventions.parse(
        {"version": "1", "naming": {"layer-tokens": {"process": "proc"}}, "testing": {"suite-dir": "x"}},
        "team",
        team=True,
    )
    conventions.merge(default, team)
    assert default["naming"]["layer-tokens"]["process"] == "prc"
    assert default["testing"]["suite-dir"] == "src/test/munit"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("version: 1\nlogs:\n  level: info\n", "unknown section"),
        ("version: 1\nerrors:\n  namespace: APP\n", "unknown setting"),
        ("errors:\n  custom-namespace: APP\n", "'version: 1' is required"),
        ("version: 1\ntesting:\n  coverage-application: high\n", "whole number"),
        ("version: 1\nruntime:\n  java: " + "9" * 5000 + "\n", "at most 9 digits"),
        ("version: 1\ntesting:\n  coverage-application: 180\n", "expected a number from 0 to 100, got 180"),
        ("version: 1\ntesting:\n  coverage-application: -5\n", "expected a number from 0 to 100, got -5"),
        ("version: 1\nruntime:\n  java: -7\n", "expected a number of 1 or more, got -7"),
        ("version: 1\nmessaging:\n  vm-queues: yes\n", "true or false"),
        ("version: 1\nlogging:\n  correlation-id-outbound: sometimes\n", "expected one of"),
        ("version: 1\ntesting:\n  secrets: vault\n", "expected one of test-properties, provider"),
        ("version: 1\nconfiguration:\n  secrets-provider: azure-keyvault\n", "one of secure-configuration-properties"),
        ("version: 1\nmessaging:\n  kafka-producer-ack: LEADER\n", "expected one of ALL, LEADER_ONLY, NONE"),
        ("version: 1\nextends: base\n", "expected one of default, none"),
        ("version: 1\nerrors:\n  custom-namespace: APP:X\n", "is not an error namespace"),
        ("version: 1\nerrors:\n  custom-namespace: []\n", "expected a namespace or a list"),
        ("version: 1\nerrors:\n  custom-namespace:\n    - APP\n    - 9X\n", r"custom-namespace\[1\]: '9X'"),
        ("version: 1\nerrors:\n  rules:\n    - id: bad\n      severity: must\n      text: x\n", "must look like"),
        ("version: 1\nerrors:\n  rules:\n    - id: A-1\n      severity: never\n      text: x\n", "expected one of"),
        ("version: 1\nerrors:\n  rules:\n    - id: A-1\n      severity: must\n", "expected a non-empty text"),
        (
            "version: 1\nerrors:\n  rules:\n    - id: A-1\n      severity: must\n      text: x\n      owner: me\n",
            "unknown",
        ),
        (
            "version: 1\nmessaging:\n  rules:\n    - id: ERR-01\n      severity: must\n      text: x\n",
            "belongs to section",
        ),
        ("version: 1\nerrors: {custom-namespace: APP}\n", "flow mappings are not supported"),
    ],
)
def test_invalid_team_file_is_rejected(tmp_path, text, message):
    write_team_file(tmp_path, text)
    with pytest.raises(conventions.ConventionsError, match=message):
        conventions.effective(tmp_path)


def test_duplicate_rule_ids_in_one_file_are_rejected(tmp_path):
    rule = "    - id: TEAM-01\n      severity: must\n      text: x\n"
    write_team_file(tmp_path, f"version: 1\nerrors:\n  rules:\n{rule}testing:\n  rules:\n{rule}")
    with pytest.raises(conventions.ConventionsError, match="used more than once"):
        conventions.effective(tmp_path)


def run_cli(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603


def test_cli_runs_from_another_directory(tmp_path):
    write_team_file(tmp_path, "version: 1\nruntime:\n  java: 17\n")
    completed = run_cli("--project", str(tmp_path), cwd=tmp_path.parent)
    assert completed.returncode == 0, completed.stderr
    output = json.loads(completed.stdout)
    assert output["team_keys"] == ["runtime.java"]
    assert output["conventions"]["runtime"]["mule"] == "4.9"


def test_cli_reports_invalid_file_with_exit_code_3(tmp_path):
    write_team_file(tmp_path, "version: 1\nerrors:\n  custom-namespace: APP\n  custom-namespace: B\n")
    completed = run_cli(cwd=tmp_path)
    assert completed.returncode == 3
    assert "duplicate key 'custom-namespace'" in completed.stderr
    assert completed.stdout == ""


def test_cli_rejects_a_missing_project_directory(tmp_path):
    completed = run_cli("--project", str(tmp_path / "absent"), cwd=tmp_path)
    assert completed.returncode == 2
    assert "is not a directory" in completed.stderr


def test_rule_id_with_a_final_newline_is_rejected(tmp_path):
    rule = '    - id: "ERR-01\\n"\n      severity: off\n      text: x\n'
    write_team_file(tmp_path, f"version: 1\nerrors:\n  rules:\n{rule}")
    with pytest.raises(conventions.ConventionsError, match="must look like"):
        conventions.effective(tmp_path)


def test_invalid_utf8_is_reported_with_exit_code_3(tmp_path):
    (tmp_path / conventions.TEAM_FILE).write_bytes(b"version: 1\n#\xff\n")
    completed = run_cli("--project", str(tmp_path), cwd=tmp_path)
    assert completed.returncode == 3
    assert "not valid UTF-8" in completed.stderr


def test_extends_none_works_without_the_default_profile(tmp_path):
    write_team_file(tmp_path, "version: 1\nextends: none\nruntime:\n  java: 17\n")
    result = conventions.effective(tmp_path, default_file=tmp_path / "absent.yaml")
    assert result["conventions"] == {"version": 1, "runtime": {"java": 17}}


def test_default_rules_with_severity_off_are_disabled_without_a_team_file(tmp_path):
    default_file = tmp_path / "default.yaml"
    default_file.write_text(
        "version: 1\nerrors:\n  rules:\n    - id: ERR-09\n      severity: off\n      text: x\n", encoding="utf-8"
    )
    project = tmp_path / "project"
    project.mkdir()
    result = conventions.effective(project, default_file=default_file)
    assert result["conventions"]["errors"]["rules"] == []
    assert result["disabled_rules"] == ["ERR-09"]


@pytest.mark.parametrize("value", ["azure-key-vault", "hashicorp-vault", "aws-secrets-manager", "other"])
def test_secrets_provider_accepts_the_named_sources_and_other(tmp_path, value):
    write_team_file(tmp_path, f"version: 1\nconfiguration:\n  secrets-provider: {value}\n")
    result = conventions.effective(tmp_path)
    assert result["conventions"]["configuration"]["secrets-provider"] == value
    assert "configuration.secrets-provider" in result["team_keys"]


def test_custom_namespace_accepts_one_namespace_or_a_list(tmp_path):
    write_team_file(tmp_path, "version: 1\nerrors:\n  custom-namespace:\n    - APP\n    - ORDER-ERRORS\n")
    result = conventions.effective(tmp_path)
    assert result["conventions"]["errors"]["custom-namespace"] == ["APP", "ORDER-ERRORS"]
    assert "errors.custom-namespace" in result["team_keys"]


DEPLOY_POM = (
    '<project xmlns="http://maven.apache.org/POM/4.0.0"><build><plugins><plugin>'
    "<artifactId>mule-maven-plugin</artifactId><configuration><{section}/></configuration>"
    "</plugin></plugins></build></project>"
)


def test_the_deployment_target_is_detected_from_a_pom(tmp_path):
    (tmp_path / ".github" / "config").mkdir(parents=True)
    (tmp_path / ".github" / "config" / "deployment-pom.xml").write_text(
        DEPLOY_POM.format(section="runtimeFabricDeployment"), encoding="utf-8"
    )
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "pom.xml").write_text(DEPLOY_POM.format(section="cloudHubDeployment"), encoding="utf-8")
    result = conventions.effective(tmp_path)
    assert result["conventions"]["deployment"]["target"] == "runtime-fabric"
    assert result["detected"] == {"deployment.target": ".github/config/deployment-pom.xml"}


def test_the_team_file_wins_over_the_detected_deployment_target(tmp_path):
    (tmp_path / "pom.xml").write_text(DEPLOY_POM.format(section="cloudhub2Deployment"), encoding="utf-8")
    write_team_file(tmp_path, "version: 1\ndeployment:\n  target: hybrid\n")
    result = conventions.effective(tmp_path)
    assert result["conventions"]["deployment"]["target"] == "hybrid"
    assert result["detected"] == {}
    assert "deployment.target" in result["team_keys"]


def test_no_deployment_section_leaves_the_target_unset(tmp_path):
    result = conventions.effective(tmp_path)
    assert "deployment" not in result["conventions"]
    assert result["detected"] == {}


def write_config(project: Path, name: str, body: str, folder: str = "src/main/mule") -> None:
    path = project / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    namespaces = " ".join(
        f'xmlns{prefix}="http://www.mulesoft.org/schema/mule/{uri}"'
        for prefix, uri in (
            (":http", "http"),
            (":munit", "munit"),
            (":mt", "munit-tools"),
            (":acme-log", "acme-log"),
            ("", "core"),
        )
    )
    path.write_text(f"<mule {namespaces}>{body}</mule>", encoding="utf-8")


def suite(*attributes: str) -> str:
    return "<munit:test name='t'/>" + "".join(f'<mt:with-attribute attributeName="{name}"/>' for name in attributes)


@pytest.mark.parametrize(
    ("files", "setting", "value", "evidence"),
    [
        (
            {"globals.xml": "<http:request-config/><http:listener-config/>", "b.xml": "<http:request-config/><flow/>"},
            "structure.global-config-file",
            "globals.xml",
            "2 of 3 connector configurations",
        ),
        (
            {"app.xml": "<http:request-config/><flow name='a'/>"},
            "structure.global-config-file",
            "global-config.xml",
            "",
        ),
        (
            {"config/globals.xml": "<http:config/>"},
            "structure.global-config-file",
            "config/globals.xml",
            "1 of 1 connector configurations",
        ),
        (
            {
                "logs.xml": "".join(f"<sub-flow name='log-{n}'><logger/></sub-flow>" for n in ("a", "b", "c", "d")),
                "a.xml": "<flow name='a'><flow-ref name='log-a'/></flow>",
            },
            "logging.component",
            "flow-ref",
            "1 of 1 log calls, to log-a (1)",
        ),
        (
            {"a.xml": f"<flow name='a' xmlns:mule='{conventions.CORE[1:-1]}'><logger/><mule:logger/></flow>"},
            "logging.component",
            "core-logger",
            "",
        ),
        (
            {"a.xml": "<http:config/>", "b.xml": "<http:config/>"},
            "structure.global-config-file",
            "global-config.xml",
            "",
        ),
        (
            {
                "logs.xml": "<sub-flow name='log-start'><logger/><logger/></sub-flow>",
                "a.xml": "<flow name='a'><logger/><flow-ref name='log-start'/>"
                "<try><flow-ref name='writeErrorLog'/></try></flow>",
            },
            "logging.component",
            "flow-ref",
            "2 of 3 log calls, to log-start (1), writeErrorLog (1)",
        ),
        (
            {"a.xml": "<flow name='a'><acme-log:logger/><acme-log:logger/><logger/></flow>"},
            "logging.component",
            "acme-log:logger",
            "2 of 3 log calls",
        ),
        (
            {
                "a.xml": "<flow name='a'><flow-ref name='login'/><flow-ref name='readCatalog'/>"
                "<flow-ref name='#[vars.log]'/></flow>"
            },
            "logging.component",
            "core-logger",
            "",
        ),
        ({"a.xml": "<flow name='a'><logger/><flow-ref name='log-x'/></flow>"}, "logging.component", "core-logger", ""),
    ],
)
def test_a_clear_pattern_of_the_flows_replaces_the_default(tmp_path, files, setting, value, evidence):
    for name, body in files.items():
        write_config(tmp_path, name, body)
    result = conventions.effective(tmp_path)
    section, key = setting.split(".")
    assert result["conventions"][section][key] == value
    assert result["detected"].get(setting, "") == evidence
    assert result["team_keys"] == []


@pytest.mark.parametrize(
    ("names", "suffix"),
    [
        (["orders-test-suite.xml", "items-test-suite.xml", "old-suite.xml"], "-test-suite.xml"),
        (["orders_test.xml"], "_test.xml"),
        (["orders-suite.xml", "items-test-suite.xml"], "-suite.xml"),
        (["orders.xml"], "-suite.xml"),
    ],
)
def test_the_suffix_of_most_suites_replaces_the_default(tmp_path, names, suffix):
    for name in names:
        write_config(tmp_path, name, suite(), "src/test/munit")
    write_config(tmp_path, "stubs-mocks.xml", "<flow name='stub'/>", "src/test/munit")
    assert conventions.effective(tmp_path)["conventions"]["testing"]["suite-suffix"] == suffix


def test_the_attribute_of_most_mocks_replaces_the_default(tmp_path):
    write_config(tmp_path, "a-suite.xml", suite("doc:id", "doc:id", "doc:name", "config-ref"), "src/test/munit")
    result = conventions.effective(tmp_path)
    assert result["conventions"]["testing"]["processor-match"] == "doc:id"
    assert result["detected"]["testing.processor-match"] == "2 of 3 matchers"


def test_the_team_file_wins_over_the_patterns_of_the_application(tmp_path):
    write_config(tmp_path, "globals.xml", "<http:config/>")
    write_config(tmp_path, "a.test.xml", suite("doc:id"), "tests")
    write_team_file(
        tmp_path,
        "version: 1\nstructure:\n  global-config-file: shared.xml\n"
        "testing:\n  suite-dir: tests\n  processor-match: doc:name\n",
    )
    result = conventions.effective(tmp_path)
    assert result["conventions"]["structure"]["global-config-file"] == "shared.xml"
    assert result["conventions"]["testing"]["processor-match"] == "doc:name"
    assert result["detected"] == {"testing.suite-suffix": "1 of 1 suites"}


def test_a_file_that_cannot_be_parsed_does_not_stop_the_script(tmp_path):
    write_config(tmp_path, "globals.xml", "<http:config/><!-- a comment -->")
    for name, content in (("broken.xml", b"<mule>"), ("empty.xml", b""), ("bytes.xml", b"\xff\xfe\x00")):
        (tmp_path / "src" / "main" / "mule" / name).write_bytes(content)
    (tmp_path / "src" / "main" / "mule" / "encoding.xml").write_text('<?xml version="1.0" encoding="x-none"?><a/>')
    assert conventions.effective(tmp_path)["conventions"]["structure"]["global-config-file"] == "globals.xml"


def write_guide(folder: Path, name: str) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Guide", encoding="utf-8")
    return path.resolve()


def guides(*paths: str) -> str:
    return "version: 1\nlogging:\n  guides:\n" + "".join(f'    - "{path}"\n' for path in paths)


def test_guides_are_printed_as_full_paths_and_a_missing_one_is_a_warning(tmp_path):
    guide = write_guide(tmp_path, "docs/logging.md")
    write_team_file(tmp_path, guides("docs/logging.md", "docs/gone.md"))
    result = conventions.effective(tmp_path)
    assert result["guides"] == {"logging": [str(guide)]}
    assert result["warnings"] == [f"logging.guides: docs/gone.md is missing in {tmp_path.resolve()}"]
    assert result["team_keys"] == ["logging.guides"]
    assert "guides_note" not in result  # the guide lies in the project
    assert "guides" not in result["conventions"]["logging"]


def test_a_team_file_in_the_parent_folder_can_name_a_guide_of_a_neighbour(tmp_path):
    guide = write_guide(tmp_path, "logging-library/docs/guide.md")
    (tmp_path / "orders-api").mkdir()
    write_team_file(tmp_path, guides("logging-library/docs/guide.md"))
    result = conventions.effective(tmp_path / "orders-api")
    assert result["guides"] == {"logging": [str(guide)]}
    assert f"outside the project folder: {guide}." in result["guides_note"]


def test_without_guides_both_lists_are_empty(tmp_path):
    result = conventions.effective(tmp_path)
    assert (result["guides"], result["warnings"]) == ({}, [])


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("/etc/notes.md", "must be relative"),
        ("~/notes.md", "must be relative"),
        ("C:/notes.md", "must be relative"),
        ("../other/notes.md", "outside the folder"),
        ("docs/../../other/notes.md", "outside the folder"),
        ("config/secrets.yaml", "not a text document"),
    ],
)
def test_a_guide_outside_the_folder_or_of_another_type_is_rejected(tmp_path, path, message):
    (tmp_path / "app").mkdir()
    write_guide(tmp_path, "other/notes.md")
    write_team_file(tmp_path / "app", guides(path))
    with pytest.raises(conventions.ConventionsError, match=message):
        conventions.effective(tmp_path / "app")


@pytest.mark.skipif(sys.platform == "win32", reason="links need extra rights on Windows")
def test_a_link_that_leads_out_of_the_folder_is_rejected(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "guide.md").symlink_to(write_guide(tmp_path, "other/notes.md"))
    write_team_file(tmp_path / "app", guides("guide.md"))
    with pytest.raises(conventions.ConventionsError, match="outside the folder"):
        conventions.effective(tmp_path / "app")


@pytest.mark.skipif(sys.platform == "win32", reason="links need extra rights on Windows")
def test_a_link_to_another_type_is_rejected_and_a_loop_is_missing(tmp_path):
    (tmp_path / "secrets.yaml").write_text("a: b", encoding="utf-8")
    (tmp_path / "guide.md").symlink_to(tmp_path / "secrets.yaml")
    write_team_file(tmp_path, guides("guide.md"))
    with pytest.raises(conventions.ConventionsError, match="no text document"):
        conventions.effective(tmp_path)
    (tmp_path / "loop.md").symlink_to(tmp_path / "loop.md")
    write_team_file(tmp_path, guides("loop.md"))
    assert conventions.effective(tmp_path)["warnings"] == [
        f"logging.guides: loop.md is missing in {tmp_path.resolve()}"
    ]


@pytest.mark.parametrize("text", ["version: 1\nlogging:\n  guides: a.md\n", "version: 1\nlogging:\n  guides: []\n"])
def test_guides_must_be_a_list_of_paths(tmp_path, text):
    write_team_file(tmp_path, text)
    with pytest.raises(conventions.ConventionsError, match="expected a list of paths"):
        conventions.effective(tmp_path)
