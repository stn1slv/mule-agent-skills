from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import mule_validate
import munit_run
import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MAVEN_VERSION_OUTPUT = "Apache Maven 3.9.16 (abc)\n"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "src" / "main" / "mule").mkdir(parents=True)
    (root / "src" / "main" / "mule" / "orders.xml").write_text("<mule/>\n", encoding="utf-8")
    (root / "src" / "test" / "munit").mkdir(parents=True)
    (root / "src" / "test" / "munit" / "orders-suite.xml").write_text("<mule/>\n", encoding="utf-8")
    (root / "pom.xml").write_text("<project/>\n", encoding="utf-8")
    return root


def fixture(name: str) -> str:
    return (FIXTURES / "munit" / name).read_text(encoding="utf-8")


def fake_maven(monkeypatch, output: str, exit_code: int, report: str | None = None) -> list[list[str]]:
    """Replace Maven; the test run writes the given MUnit report (a fixture or its text), as the real plugin does."""
    commands: list[list[str]] = []

    def run(command, project, timeout):
        commands.append(command)
        if command[-1] == "-v":
            return subprocess.CompletedProcess(command, 0, MAVEN_VERSION_OUTPUT, "")
        if report:
            reports = project / "target" / "surefire-reports"
            reports.mkdir(parents=True, exist_ok=True)
            text = report if report.startswith("<") else fixture(report)
            (reports / "TEST-munit.MULE_EE.4.9.9.orders-suite.xml").write_text(text, encoding="utf-8")
        return subprocess.CompletedProcess(command, exit_code, output, "")

    monkeypatch.setattr(munit_run, "_run", run)
    monkeypatch.setattr(munit_run, "maven_version", lambda *_, **__: "3.9.16")
    return commands


def run(
    project: Path, *, check_all_flows: bool = False, test: str | None = None, properties: dict[str, str] | None = None
) -> dict[str, Any]:
    return munit_run.run_tests(
        project, ["mvn"], offline=False, check_all_flows=check_all_flows, test=test, properties=properties
    )


def test_a_passing_run_reports_the_counts(project, monkeypatch):
    commands = fake_maven(monkeypatch, fixture("pass.log"), 0)
    result = run(project)
    assert result["status"] == "passed"
    assert result["tests"] == {"tests": 2, "errors": 0, "failures": 0, "skipped": 1}
    assert result["findings"] == []
    # As text, not as NO_SKIP: a flag deleted there must fail this test.
    skips = {"-DskipTests=false", "-DskipMunitTests=false", "-Dmaven.test.skip=false", "-Dmunit.failIfNoTests=true"}
    assert skips <= set(commands[-1])
    assert munit_run.EAGER not in commands[-1]


def test_check_all_flows_and_test_filter_reach_maven(project, monkeypatch):
    commands = fake_maven(monkeypatch, fixture("pass.log"), 0)
    run(project, check_all_flows=True, test="orders-suite.xml#orders-passes")
    assert munit_run.EAGER in commands[-1]
    assert "-Dmunit.test=orders-suite.xml#orders-passes" in commands[-1]


def test_property_values_are_masked_in_the_output(project, monkeypatch):
    output = fixture("startup-property.log").replace("${orders.api.host}", "${orders.api.host} near s3cr3t-value")
    commands = fake_maven(monkeypatch, output, 1)
    result = run(project, properties={"orders.token": "s3cr3t-value", "orders.retries": "1"})
    assert "-Dorders.token=s3cr3t-value" in commands[-1]
    assert "-Dorders.token=****" in result["maven"]["command"]
    assert "-Dorders.retries=****" in result["maven"]["command"]
    assert "s3cr3t-value" not in json.dumps(result)
    assert "orders.api.host" in result["findings"][0]["message"]


def test_a_failed_assertion_points_at_the_test_suite(project, monkeypatch):
    fake_maven(monkeypatch, fixture("assertion.log"), 1, "assertion.xml")
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert (finding["file"], finding["line"]) == ("src/test/munit/orders-suite.xml", 14)
    assert finding["message"].startswith(
        "Test 'orders-maps-items' in orders-suite.xml failed: java.lang.AssertionError"
    )
    assert 'Expected: "Bob"' in finding["message"]
    assert "do-not-print" not in json.dumps(result)


def test_a_parameterization_with_a_space_in_its_name_counts(project, monkeypatch):
    log = fixture("pass.log").replace(">> orders-suite.xml", ">> orders-suite.xml[old order, 2 (a)]")
    assert "[old order, 2 (a)] test result" in log
    fake_maven(monkeypatch, log, 0)
    result = run(project)
    assert result["status"] == "passed"
    assert result["tests"] == {"tests": 2, "errors": 0, "failures": 0, "skipped": 1}


def test_a_failure_in_a_parameterization_names_it_and_points_at_the_suite(project, monkeypatch):
    log = fixture("assertion.log").replace("orders-suite.xml test", "orders-suite.xml[new order] test")
    fake_maven(monkeypatch, log, 1, fixture("assertion.xml").replace('orders-suite"', 'orders-suite[new order]"'))
    [finding] = run(project)["findings"]
    assert (finding["file"], finding["line"]) == ("src/test/munit/orders-suite.xml", 14)
    assert finding["message"].startswith("Test 'orders-maps-items' in orders-suite.xml[new order] failed: ")


def test_a_parameterization_that_did_not_start_is_counted():
    line = "[INFO]  >> orders-suite.xml[new order] (No tests run) <<< ERROR\n"
    assert (munit_run.summary(line) or {})["suites_not_run"] == 1


def test_a_test_error_points_at_the_configuration_file_mule_names(project, monkeypatch):
    fake_maven(monkeypatch, fixture("test-error.log"), 1, "test-error.xml")
    [finding] = run(project)["findings"]
    assert (finding["file"], finding["line"]) == ("src/main/mule/orders.xml", 12)
    assert "ended with an error" in finding["message"]
    assert "dw::core::Strngs" in finding["message"]


def test_failures_ignored_by_maven_still_fail(project, monkeypatch):
    fake_maven(monkeypatch, fixture("assertion.log").replace("BUILD FAILURE", "BUILD SUCCESS"), 0, "assertion.xml")
    assert run(project)["status"] == "failed"


def test_without_reports_the_console_names_the_failed_test(project, monkeypatch):
    fake_maven(monkeypatch, fixture("assertion.log"), 1)
    [finding] = run(project)["findings"]
    assert finding["message"] == "Test 'orders-maps-items' failed; see the MUnit output for details."


def test_a_report_from_an_earlier_run_is_ignored(project, monkeypatch):
    reports = project / "target" / "surefire-reports"
    reports.mkdir(parents=True)
    old = reports / "TEST-munit.MULE_EE.4.9.9.orders-suite.xml"
    old.write_text(fixture("assertion.xml"), encoding="utf-8")
    past = time.time() - 3600
    os.utime(old, (past, past))
    fake_maven(monkeypatch, fixture("assertion.log"), 1)
    [finding] = run(project)["findings"]
    assert finding["file"] is None


def test_a_startup_failure_in_the_application_fails(project, monkeypatch):
    fake_maven(monkeypatch, fixture("startup-config.log"), 1)
    result = run(project, check_all_flows=True)
    assert result["status"] == "failed"
    assert result["tests"] == {"tests": 0, "errors": 0, "failures": 0, "skipped": 0}
    [finding] = result["findings"]
    assert (finding["file"], finding["line"]) == ("src/main/mule/orders.xml", 9)
    assert finding["message"].startswith("The application did not start: ")


def expect_real_problem_first(findings: list[dict[str, Any]]) -> None:
    error, *warnings = findings
    assert (error["severity"], error["file"], error["line"]) == ("error", "src/main/mule/orders.xml", 6)
    assert error["message"].startswith(
        "The application did not start: org.mule.runtime.core.api.config.ConfigurationException: "
        '[orders.xml:6]: Invalid input "-h"'
    )
    assert [(w["severity"], w["file"], w["line"]) for w in warnings] == [
        ("warning", "global-config.xml", 21),
        ("warning", "global-config.xml", 27),
    ]
    assert all("Connection is not secure" in w["message"] for w in warnings)


@pytest.mark.parametrize("log", ["startup-several-problems.log", "startup-json-one-suite.log"])
def test_a_startup_failure_names_the_real_problem_before_known_warnings(project, monkeypatch, log):
    fake_maven(monkeypatch, fixture(log), 1)
    expect_real_problem_first(run(project, check_all_flows=True)["findings"])


def test_an_unknown_log_layout_still_names_the_startup_cause(project, monkeypatch):
    output = "\n".join(
        line for line in fixture("startup-json-one-suite.log").splitlines() if "DefaultMuleApp" not in line
    )
    fake_maven(monkeypatch, output, 1)
    expect_real_problem_first(run(project, check_all_flows=True)["findings"])


def test_a_run_that_did_not_start_never_says_that_no_test_ran(project, monkeypatch):
    output = "\n".join(
        line
        for line in fixture("startup-json-one-suite.log").splitlines()
        if "DefaultMuleApp" not in line and "ConfigurationException" not in line
    )
    fake_maven(monkeypatch, output, 1)
    [finding] = run(project, check_all_flows=True)["findings"]
    assert finding["message"] == munit_run.NOT_STARTED_UNKNOWN


def test_a_runtime_older_than_min_mule_version_is_named(project, monkeypatch):
    fake_maven(monkeypatch, fixture("startup-runtime-version.log"), 1)
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert finding["file"] == "mule-artifact.json"
    assert "minMuleVersion 4.9.10 in mule-artifact.json is higher than the runtime 4.9.9" in finding["message"]


def test_a_text_max_concurrency_is_located_when_the_build_fails_before_tests(project, monkeypatch):
    flows = '<mule>\n  <flow name="f" maxConcurrency="${flow.max}"/>\n</mule>\n'
    (project / "src" / "main" / "mule" / "orders.xml").write_text(flows, encoding="utf-8")
    output = (FIXTURES / "maven" / "number-cast.log").read_text(encoding="utf-8")
    fake_maven(monkeypatch, output, 1)
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert (finding["file"], finding["line"]) == ("src/main/mule/orders.xml", 2)
    assert "mule-maven-plugin 4.3.0 failed the build" in finding["message"]


def test_a_munit_version_that_cannot_create_the_runtime_is_named_once(project, monkeypatch):
    fake_maven(monkeypatch, fixture("container-create.log"), 1)
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert finding["file"] == "pom.xml"
    assert "Cannot create embedded container" in finding["message"]
    assert "MUnit 3.4.0 failed this way with Mule 4.9.12 to 4.9.24" in finding["message"]
    assert "Do not change the runtime version" in finding["message"]


def test_a_runtime_missing_from_the_local_repository_is_the_environment(project, monkeypatch):
    fake_maven(monkeypatch, fixture("container-offline.log"), 1)
    result = munit_run.run_tests(project, ["mvn"], offline=True, check_all_flows=False)
    assert result["status"] == "environment"
    [finding] = result["findings"]
    assert "mule-module-embedded-impl-bom:pom:4.9.12 is not in the local Maven repository" in finding["message"]


def test_a_runtime_missing_offline_is_not_blamed_on_the_munit_version(project, monkeypatch):
    # Measured: MUnit 3.4.0 prints "Cannot create" when the runtime was never downloaded.
    fake_maven(monkeypatch, fixture("container-create-offline.log"), 1)
    result = munit_run.run_tests(project, ["mvn"], offline=True, check_all_flows=False)
    assert result["status"] == "environment"
    [finding] = result["findings"]
    assert "mule-runtime-impl-no-services-bom:pom:4.9.13 is not in the local Maven repository" in finding["message"]
    assert "MUnit version" not in finding["message"]


def test_an_offline_text_without_the_offline_option_is_not_called_offline(project, monkeypatch):
    fake_maven(monkeypatch, fixture("container-offline.log"), 1)
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert "Maven could not resolve" in finding["message"]


def test_an_unresolved_artifact_in_an_offline_run_without_the_offline_text_is_not_called_offline(project, monkeypatch):
    fake_maven(monkeypatch, fixture("container-offline.log").replace(" in offline mode", ""), 1)
    result = munit_run.run_tests(project, ["mvn"], offline=True, check_all_flows=False)
    assert result["status"] == "failed"
    assert "Maven could not resolve" in result["findings"][0]["message"]


def test_a_property_value_that_matches_a_maven_word_does_not_change_the_cause(project, monkeypatch):
    fake_maven(monkeypatch, fixture("container-create-offline.log"), 1)
    result = munit_run.run_tests(project, ["mvn"], offline=True, check_all_flows=False, properties={"marker": "absent"})
    assert result["status"] == "environment"
    assert "is not in the local Maven repository" in result["findings"][0]["message"]


def test_a_container_message_without_tests_that_ran_keeps_the_other_cause(project, monkeypatch):
    line = "[ERROR] An error occurred: java.lang.IllegalStateException: Cannot create embedded container\n"
    fake_maven(monkeypatch, line + fixture("startup-port.log"), 1)
    result = run(project)
    assert not any("embedded container" in f["message"] for f in result["findings"])


def test_a_container_message_does_not_hide_results_of_tests_that_ran(project, monkeypatch):
    line = "[ERROR] An error occurred: java.lang.IllegalStateException: Cannot create embedded container\n"
    fake_maven(monkeypatch, line + fixture("pass.log"), 0)
    result = run(project)
    assert result["status"] == "passed"
    assert not any("embedded container" in f["message"] for f in result["findings"])


def test_a_runtime_version_that_does_not_exist_is_named_online(project, monkeypatch):
    # Measured online with app.runtime 4.9.999 and MUnit 3.4.0.
    fake_maven(monkeypatch, fixture("container-unknown-runtime.log"), 1)
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert finding["file"] == "pom.xml"
    assert (
        "could not resolve com.mulesoft.mule.distributions:mule-runtime-impl-no-services-bom:pom:4.9.999"
        in (finding["message"])
    )
    assert "offline" not in finding["message"]
    assert "MUnit version" not in finding["message"]


def test_a_runtime_that_cannot_be_created_stops_after_the_start_check(project, monkeypatch):
    write_suites(project, "a-suite.xml", "b-suite.xml")
    commands = fake_maven_sequence(monkeypatch, [(fixture("container-create.log"), 1)])
    result = run(project, check_all_flows=True)
    assert len(commands) == 1
    assert result["startup_check"]["started"] is False
    assert "Cannot create embedded container" in result["findings"][0]["message"]


def test_a_runtime_that_cannot_start_for_another_reason_points_to_the_cause(project, monkeypatch):
    output = fixture("container-offline.log").replace("The following artifacts could not be resolved", "Other")
    fake_maven(monkeypatch, output, 1)
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert "Cannot start embedded container" in finding["message"]


def test_a_java_version_the_plugin_does_not_know_stops_the_run_on_pom(project, monkeypatch):
    output = (Path(__file__).resolve().parent / "fixtures" / "maven" / "java-enum-unknown.log").read_text()
    fake_maven(monkeypatch, output, 1)
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert finding["file"] == "pom.xml"
    assert "JAVA_21" in finding["message"]


def test_a_schema_without_its_dependency_is_located_before_the_tests(project, monkeypatch):
    (project / "src" / "main" / "mule" / "orders.xml").write_text(
        '<mule xmlns:os="http://www.mulesoft.org/schema/mule/os"\n'
        ' xsi:schemaLocation="http://www.mulesoft.org/schema/mule/os '
        'http://www.mulesoft.org/schema/mule/os/current/mule-os.xsd">\n</mule>\n',
        encoding="utf-8",
    )
    output = (FIXTURES / "maven" / "unresolved-schema.log").read_text(encoding="utf-8")
    fake_maven(monkeypatch, output.replace("Error loading: app.xml", "Error loading: orders.xml"), 1)
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert (finding["file"], finding["line"]) == ("src/main/mule/orders.xml", 2)
    assert "Maven cannot find the schema" in finding["message"]


def started_with_errors(log: str) -> str:
    """The summary of a run whose application failed to deploy after MUnit counted the suite (measured)."""
    return fixture(log).replace(
        "[INFO]  >> orders-suite.xml (No tests run) <<< ERROR (org.mule.munit.remote.exception.DeploymentExceptio...)",
        "[ERROR] Run failed to start: org.mule.munit.remote.exception.DeploymentException: Failed to deploy\n"
        "[INFO]  >> orders-suite.xml test result: Tests: 2, Errors: 1, Failures: 1, Skipped: 0 <<< ERROR (org...)",
    )


def test_a_test_error_for_the_failed_deployment_is_not_repeated(project, monkeypatch):
    fake_maven(monkeypatch, started_with_errors("startup-several-problems.log"), 1, "deployment-error.xml")
    findings = run(project, check_all_flows=True)["findings"]
    expect_real_problem_first(findings[:3])
    [kept] = findings[3:]
    assert "orders-reports-deployment-text" in kept["message"]


def test_a_test_error_for_the_failed_deployment_stays_when_the_cause_is_unknown(project, monkeypatch):
    output = "\n".join(
        line
        for line in started_with_errors("startup-several-problems.log").splitlines()
        if "ConfigurationException" not in line and not re.match(r"\[[\w-]+\.xml:\d+\]", line)
    )
    fake_maven(monkeypatch, output, 1, "deployment-error.xml")
    findings = run(project, check_all_flows=True)["findings"]
    assert findings[0]["message"] == munit_run.NOT_STARTED_UNKNOWN
    assert any("DeploymentException" in f["message"] for f in findings[1:])


def test_only_known_warnings_are_still_errors(project, monkeypatch):
    output = fixture("startup-several-problems.log").replace(
        '[orders.xml:6]: Invalid input "-h", expected ~, Alpha Numeric Character, directive or --- '
        "(line 2, column 21):",
        "[global-config.xml:30]: Connection is not secure. Should use `HTTPS`",
    )
    fake_maven(monkeypatch, output, 1)
    findings = run(project, check_all_flows=True)["findings"]
    assert [f["severity"] for f in findings] == ["error", "error", "error"]


def test_an_empty_json_message_falls_back_to_the_plain_exception(project, monkeypatch):
    output = "\n".join(
        re.sub(r'"message":".*"}$', '"message":""}', line) if "DefaultMuleApplication" in line else line
        for line in fixture("startup-json-one-suite.log").splitlines()
    )
    fake_maven(monkeypatch, output, 1)
    expect_real_problem_first(run(project, check_all_flows=True)["findings"])


def test_a_startup_failure_without_a_summary_falls_back_to_the_plain_exception(project, monkeypatch):
    output = "\n".join(
        line
        for line in fixture("startup-json-one-suite.log").splitlines()
        if "DefaultMuleApp" not in line and ">> orders-suite.xml" not in line and "> Tests:" not in line
    )
    fake_maven(monkeypatch, output, 1)
    expect_real_problem_first(run(project, check_all_flows=True)["findings"])


def test_a_startup_error_in_a_suite_points_at_the_suite_line(project, monkeypatch):
    output = fixture("startup-config.log").replace(
        "[orders.xml:9]: Referenced component 'missing-config' must be one of stereotypes [HTTP:REQUEST_CONFIG].",
        "[orders-suite.xml:12]: Cannot use error type 'KAFKA:NOT_FOUND': namespace already exists.",
    )
    fake_maven(monkeypatch, output, 1)
    [finding] = run(project, check_all_flows=True)["findings"]
    assert (finding["file"], finding["line"]) == ("src/test/munit/orders-suite.xml", 12)
    assert finding["message"].endswith("namespace already exists.")


def test_a_missing_property_at_startup_has_no_location(project, monkeypatch):
    fake_maven(monkeypatch, fixture("startup-property.log"), 1)
    [finding] = run(project)["findings"]
    assert (finding["file"], finding["line"]) == (None, None)
    assert "${orders.api.host}" in finding["message"]


def test_a_port_in_use_is_an_environment_problem(project, monkeypatch):
    fake_maven(monkeypatch, fixture("startup-port.log"), 1)
    result = run(project, check_all_flows=True)
    assert result["status"] == "environment"
    assert "not from the application" in result["findings"][0]["message"]


def test_a_skipped_run_is_never_passed(project, monkeypatch):
    fake_maven(monkeypatch, fixture("skipped.log"), 0)
    result = run(project)
    assert result["status"] == "environment"
    assert result["tests"] is None
    assert "skipMunitTests" in result["findings"][0]["message"]


def test_a_run_without_tests_is_never_passed(project, monkeypatch):
    output = fixture("pass.log").replace(
        "Tests: 2, Errors: 0, Failures: 0, Skipped: 1", "Tests: 0, Errors: 0, Failures: 0, Skipped: 0"
    )
    fake_maven(monkeypatch, output, 0)
    result = run(project)
    assert result["status"] == "failed"
    assert result["findings"][0]["message"].startswith("MUnit ran no test (none found or all ignored)")


def test_a_suite_with_every_test_ignored_is_never_passed(project, monkeypatch):
    fake_maven(monkeypatch, fixture("ignored.log"), 1)
    result = run(project)
    assert result["status"] == "failed"
    assert result["findings"][0]["message"].startswith("MUnit ran no test (none found or all ignored)")


def test_a_coverage_gate_says_that_the_tests_passed(project, monkeypatch):
    fake_maven(monkeypatch, fixture("coverage.log"), 1)
    result = run(project, test="orders-suite.xml")
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert finding["message"].startswith("All 1 tests passed, but the project fails the build on coverage: ")
    assert "Required: 80.0% - Current: 66.67%" in finding["message"]
    assert "Only the tests selected with --test ran" in finding["message"]


def test_a_startup_failure_without_a_suite_summary_keeps_its_cause(project, monkeypatch):
    fake_maven(monkeypatch, fixture("startup-no-summary.log"), 1)
    result = run(project)
    assert result["status"] == "failed"
    assert "${secure.key}" in result["findings"][0]["message"]


@pytest.mark.parametrize(
    "message",
    [
        pytest.param(
            "org.mule.runtime.core.api.config.ConfigurationException: [orders.xml:9]: Referenced component "
            "'TLS_Context' must be one of stereotypes [TLS:CONTEXT].",
            id="config name with TLS",
        ),
        pytest.param("Couldn't find configuration property value for key ${keystore.password}", id="keystore property"),
    ],
)
def test_tls_words_in_application_names_are_not_environment_problems(project, monkeypatch, message):
    output = fixture("startup-port.log").replace(
        "Could not start HTTP server for 'api-listener' on port 8081: Address already in use", message
    )
    fake_maven(monkeypatch, output, 1)
    assert run(project, check_all_flows=True)["status"] == "failed"


def test_a_test_that_cannot_bind_its_port_is_an_environment_problem(project, monkeypatch):
    report = fixture("test-error.xml").replace(
        "Error [MULE:EXPRESSION] while running test 'orders-maps-items': Unable to resolve module with identifier "
        "dw::core::Strngs. [orders.xml:12]",
        "LifecycleException: Could not start HTTP server for 'api' on port 8081: Address already in use",
    )
    commands = fake_maven(monkeypatch, fixture("test-error.log"), 1)
    reports = project / "target" / "surefire-reports"
    reports.mkdir(parents=True)

    def run_and_report(command, project, timeout):
        (reports / "TEST-munit.MULE_EE.4.9.9.orders-suite.xml").write_text(report, encoding="utf-8")
        commands.append(command)
        return subprocess.CompletedProcess(command, 1, fixture("test-error.log"), "")

    monkeypatch.setattr(munit_run, "_run", run_and_report)
    assert run(project)["status"] == "environment"


def test_a_timeout_does_not_print_property_values(project, monkeypatch, capsys):
    def slow(command, project, timeout):
        raise mule_validate.MavenEnvironmentError(f"{' '.join(command)} did not finish within 900 seconds")

    monkeypatch.setattr(munit_run, "_run", slow)
    monkeypatch.setattr(munit_run, "maven_version", lambda *_, **__: "3.9.16")
    monkeypatch.setattr(munit_run, "select_maven", lambda project, explicit: ["mvn"])
    assert munit_run.main(["--project", str(project), "--property", "token=s3cr3t-value"]) == 3
    out = capsys.readouterr().out
    assert "s3cr3t-value" not in out
    assert "-Dtoken=****" in out


@pytest.mark.parametrize("key", ["munit.disable.lazy.initialization", "skipMunitTests", "munit.test"])
def test_a_property_cannot_change_what_the_script_controls(project, key, capsys):
    with pytest.raises(SystemExit):
        munit_run.main(["--project", str(project), "--check-all-flows", "--property", f"{key}=false"])
    assert "set by this script" in capsys.readouterr().err
    with pytest.raises(ValueError, match=key):
        run(project, properties={key: "false"})


def test_a_rejected_property_is_not_repeated(project, capsys):
    with pytest.raises(SystemExit):
        munit_run.main(["--project", str(project), "--property", "bad/key=CANARY_SECRET_123"])
    assert "CANARY_SECRET_123" not in capsys.readouterr().err


def test_values_are_masked_before_messages_are_cut(project, monkeypatch):
    long_secret = "L" * 1200
    output = fixture("startup-property.log").replace("${orders.api.host}", f"${{orders.api.host}} {long_secret}")
    fake_maven(monkeypatch, output, 1)
    result = run(project, properties={"long.token": long_secret, "short.token": "LLLLL"})
    assert "LLLLL" not in json.dumps(result)


def test_an_assertion_about_a_port_message_is_an_application_failure(project, monkeypatch):
    report = fixture("assertion.xml").replace('Expected: "Bob"', 'Expected: "Address already in use"')
    fake_maven(monkeypatch, fixture("assertion.log"), 1)
    reports = project / "target" / "surefire-reports"

    def run_and_report(command, project, timeout):
        reports.mkdir(parents=True, exist_ok=True)
        (reports / "TEST-munit.MULE_EE.4.9.9.orders-suite.xml").write_text(report, encoding="utf-8")
        return subprocess.CompletedProcess(command, 1, fixture("assertion.log"), "")

    monkeypatch.setattr(munit_run, "_run", run_and_report)
    assert run(project)["status"] == "failed"


def test_an_assertion_keeps_its_test_location_whatever_its_values_contain(project):
    text = 'java.lang.AssertionError:  at file: [orders-suite.xml], line: [14]\nExpected: 1\n but: "[orders.xml:9]"'
    assert munit_run._test_location(project, "orders-suite.xml", text) == ("src/test/munit/orders-suite.xml", 14)


def test_a_broken_report_link_is_skipped(project, monkeypatch):
    reports = project / "target" / "surefire-reports"
    reports.mkdir(parents=True)
    (reports / "TEST-munit.broken.xml").symlink_to("does-not-exist.xml")
    fake_maven(monkeypatch, fixture("pass.log"), 0)
    assert run(project)["status"] == "passed"


def test_a_property_value_that_appears_in_maven_markers_does_not_change_the_result(project, monkeypatch):
    fake_maven(monkeypatch, fixture("pass.log"), 0)
    result = run(project, properties={"mule.env": "test"})
    assert result["status"] == "passed"
    assert result["tests"]["tests"] == 2


def test_a_port_error_does_not_hide_an_assertion_failure_without_a_report(project, monkeypatch):
    output = fixture("assertion.log").replace("Errors: 0, Failures: 1", "Errors: 1, Failures: 1")
    report = fixture("test-error.xml").replace(
        "Error [MULE:EXPRESSION] while running test 'orders-maps-items': Unable to resolve module with identifier "
        "dw::core::Strngs. [orders.xml:12]",
        "LifecycleException: Could not start HTTP server for 'api' on port 8081: Address already in use",
    )

    def run_and_report(command, project, timeout):
        reports = project / "target" / "surefire-reports"
        reports.mkdir(parents=True, exist_ok=True)
        (reports / "TEST-munit.MULE_EE.4.9.9.port-suite.xml").write_text(report, encoding="utf-8")
        return subprocess.CompletedProcess(command, 1, output, "")

    monkeypatch.setattr(munit_run, "_run", run_and_report)
    monkeypatch.setattr(munit_run, "maven_version", lambda *_, **__: "3.9.16")
    assert run(project)["status"] == "failed"


def test_a_configuration_file_in_a_subfolder_keeps_its_location(project, monkeypatch):
    (project / "src" / "main" / "mule" / "sub").mkdir()
    (project / "src" / "main" / "mule" / "sub" / "nested.xml").write_text("<mule/>\n", encoding="utf-8")
    message = "Error [MULE:EXPRESSION] while running test 'x': Unable to resolve module. [nested.xml:12]"
    assert munit_run._test_location(project, "orders-suite.xml", message) == ("src/main/mule/sub/nested.xml", 12)


def test_a_port_message_quoted_from_application_source_is_not_an_environment_problem(project, monkeypatch):
    report = fixture("test-error.xml").replace(
        "[orders.xml:12]",
        "[orders.xml:12]\nScript: var message = \"Could not start HTTP server for 'x' on port 1: "
        'Address already in use"',
    )

    def run_and_report(command, project, timeout):
        reports = project / "target" / "surefire-reports"
        reports.mkdir(parents=True, exist_ok=True)
        (reports / "TEST-munit.MULE_EE.4.9.9.orders-suite.xml").write_text(report, encoding="utf-8")
        return subprocess.CompletedProcess(command, 1, fixture("test-error.log"), "")

    monkeypatch.setattr(munit_run, "_run", run_and_report)
    monkeypatch.setattr(munit_run, "maven_version", lambda *_, **__: "3.9.16")
    assert run(project)["status"] == "failed"


def test_a_full_port_message_inside_a_one_line_script_is_not_an_environment_problem(project, monkeypatch):
    script = (
        '%dw 2.0 import dw::Missing var message = "Could not start HTTP server for '
        "'probe' on port 8081: Address already in use\" output application/json --- message"
    )
    report = fixture("test-error.xml").replace("[orders.xml:12]", f"[orders.xml:12] Script: {script}")

    def run_and_report(command, project, timeout):
        reports = project / "target" / "surefire-reports"
        reports.mkdir(parents=True, exist_ok=True)
        (reports / "TEST-munit.MULE_EE.4.9.9.orders-suite.xml").write_text(report, encoding="utf-8")
        return subprocess.CompletedProcess(command, 1, fixture("test-error.log"), "")

    monkeypatch.setattr(munit_run, "_run", run_and_report)
    monkeypatch.setattr(munit_run, "maven_version", lambda *_, **__: "3.9.16")
    assert run(project)["status"] == "failed"


def test_configuration_errors_before_munit_are_reported(project, monkeypatch):
    fake_maven(monkeypatch, (FIXTURES / "maven" / "semantic-errors.log").read_text(encoding="utf-8"), 1)
    result = run(project)
    assert result["status"] == "failed"
    assert result["tests"] is None
    assert result["findings"]
    assert all(finding["check"] == "munit-run" for finding in result["findings"])


def test_a_blocked_local_repository_is_an_environment_problem(project, monkeypatch):
    log = (FIXTURES / "maven" / "local-repository-blocked.log").read_text(encoding="utf-8")
    fake_maven(monkeypatch, log, 1)
    result = run(project)
    assert result["status"] == "environment"
    assert "may not write to the local Maven repository" in result["findings"][0]["message"]


def test_credentials_problems_are_environment_problems(project, monkeypatch):
    fake_maven(monkeypatch, (FIXTURES / "maven" / "unauthorized.log").read_text(encoding="utf-8"), 1)
    result = run(project)
    assert result["status"] == "environment"
    assert "authentication" in result["findings"][0]["message"]


def test_cli_rejects_a_malformed_property(project, capsys):
    with pytest.raises(SystemExit) as info:
        munit_run.main(["--project", str(project), "--property", "no-equals-sign"])
    assert info.value.code == 2
    assert "expected KEY=VALUE" in capsys.readouterr().err


def test_cli_exit_code_follows_the_status(project, monkeypatch, capsys):
    fake_maven(monkeypatch, fixture("startup-port.log"), 1)
    monkeypatch.setattr(munit_run, "select_maven", lambda project, explicit: ["mvn"])
    assert munit_run.main(["--project", str(project), "--check-all-flows"]) == 3
    assert json.loads(capsys.readouterr().out)["check_all_flows"] is True


@pytest.mark.skipif(
    os.environ.get("MULESOFT_SKILLS_MAVEN_TESTS") != "1",
    reason="needs Maven 3.9 and the MuleSoft repositories; set MULESOFT_SKILLS_MAVEN_TESTS=1",
)
@pytest.mark.parametrize(
    ("change", "eager", "status"),
    [
        pytest.param(None, False, "passed", id="valid app"),
        pytest.param(("equalTo('Ann Lee')", "equalTo('Bob')"), False, "failed", id="failed assertion"),
        pytest.param(
            ("</mule>", '<flow name="unused"><logger message="${not.defined}"/></flow></mule>'),
            False,
            "passed",
            id="unused flow, lazy",
        ),
        pytest.param(
            ("</mule>", '<flow name="unused"><logger message="${not.defined}"/></flow></mule>'),
            True,
            "failed",
            id="unused flow, all flows",
        ),
    ],
)
def test_real_maven_run(tmp_path, change, eager, status):
    app = tmp_path / "app"
    shutil.copytree(FIXTURES / "apps" / "minimal", app)
    if change:
        target = app / ("src/test/munit/app-suite.xml" if "equalTo" in change[0] else "src/main/mule/app.xml")
        target.write_text(target.read_text(encoding="utf-8").replace(*change), encoding="utf-8")
    maven = mule_validate.select_maven(app, os.environ.get("MULESOFT_SKILLS_MAVEN"))
    result = munit_run.run_tests(app, maven, offline=False, check_all_flows=eager)
    assert result["status"] == status, result
    if status == "failed":
        assert result["findings"], result


SUITE = """<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:munit="http://www.mulesoft.org/schema/mule/munit">
  <munit:config name="{name}"/>
  <munit:test name="t1"{ignore}/>
</mule>
"""


def write_suites(project: Path, *names: str, ignored: tuple[str, ...] = ()) -> None:
    folder = project / "src" / "test" / "munit"
    (folder / "orders-suite.xml").unlink()
    for name in (*names, *ignored):
        flag = ' ignore="true"' if name in ignored else ""
        (folder / name).write_text(SUITE.format(name=name, ignore=flag), encoding="utf-8")


def fake_maven_sequence(monkeypatch, outputs: list[tuple[str, int]]) -> list[list[str]]:
    """Replace Maven; each test run prints the next output."""
    commands: list[list[str]] = []
    remaining = list(outputs)

    def run(command, project, timeout):
        commands.append(command)
        output, code = remaining.pop(0)
        return subprocess.CompletedProcess(command, code, output, "")

    monkeypatch.setattr(munit_run, "_run", run)
    monkeypatch.setattr(munit_run, "maven_version", lambda *_, **__: "3.9.16")
    return commands


def test_active_suites_leave_out_ignored_and_foreign_files(project):
    write_suites(project, "b-suite.xml", "a-suite.xml", ignored=("c-suite.xml",))
    off = SUITE.format(name="off", ignore="").replace('name="off"/>', 'name="off" ignore="true"/>')
    (project / "src" / "test" / "munit" / "0-off-suite.xml").write_text(off, encoding="utf-8")
    (project / "src" / "test" / "munit" / "data.xml").write_text("<data/>", encoding="utf-8")
    (project / "src" / "test" / "munit" / "broken.xml").write_text("<mule", encoding="utf-8")
    assert [p.name for p in munit_run.active_suites(project)] == ["a-suite.xml", "b-suite.xml"]


def test_several_suites_start_every_flow_with_one_suite_then_run_all(project, monkeypatch):
    write_suites(project, "a-suite.xml", "b-suite.xml")
    commands = fake_maven_sequence(monkeypatch, [(fixture("pass.log"), 0), (fixture("pass.log"), 0)])
    result = run(project, check_all_flows=True)
    probe, full = commands
    assert munit_run.EAGER in probe
    assert "-Dmunit.test=\\Qa-suite.xml\\E" in probe
    assert munit_run.EAGER not in full
    assert not any(part.startswith("-Dmunit.test") for part in full)
    assert result["status"] == "passed"
    assert result["check_all_flows"] is True
    assert result["startup_check"] == {"suite": "src/test/munit/a-suite.xml", "started": True}


def test_a_failed_test_in_the_start_check_still_runs_all_suites(project, monkeypatch):
    write_suites(project, "a-suite.xml", "b-suite.xml")
    commands = fake_maven_sequence(monkeypatch, [(fixture("assertion.log"), 1), (fixture("pass.log"), 0)])
    result = run(project, check_all_flows=True)
    assert len(commands) == 2
    assert result["status"] == "passed"


def test_an_application_that_cannot_start_stops_after_the_start_check(project, monkeypatch):
    write_suites(project, "a-suite.xml", "b-suite.xml")
    commands = fake_maven_sequence(monkeypatch, [(fixture("startup-property.log"), 1)])
    result = run(project, check_all_flows=True)
    assert len(commands) == 1
    assert result["status"] == "failed"
    assert result["startup_check"]["started"] is False
    assert "did not start" in result["findings"][0]["message"]


def test_a_start_failure_with_test_errors_reports_its_cause(project, monkeypatch):
    fake_maven_sequence(monkeypatch, [(fixture("startup-several-suites.log"), 1)])
    result = run(project, check_all_flows=True, test="a-suite.xml|b-suite.xml")
    assert result["status"] == "failed"
    message = result["findings"][0]["message"]
    assert message.startswith("The application did not start: Error creating bean")
    assert "select a single suite with --test" in message


def test_one_suite_keeps_a_single_eager_run(project, monkeypatch):
    write_suites(project, "a-suite.xml")
    commands = fake_maven_sequence(monkeypatch, [(fixture("pass.log"), 0)])
    result = run(project, check_all_flows=True)
    assert len(commands) == 1
    assert munit_run.EAGER in commands[0]
    assert "startup_check" not in result


def test_the_start_check_names_a_suite_in_a_subfolder_by_its_relative_path(project, monkeypatch):
    write_suites(project)
    path = project / "src" / "test" / "munit" / "orders" / "a-suite.xml"
    path.parent.mkdir()
    path.write_text(SUITE.format(name="orders/a-suite.xml", ignore=""), encoding="utf-8")
    (project / "src" / "test" / "munit" / "z-suite.xml").write_text(SUITE.format(name="z", ignore=""), encoding="utf-8")
    commands = fake_maven_sequence(monkeypatch, [(fixture("pass.log"), 0), (fixture("pass.log"), 0)])
    result = run(project, check_all_flows=True)
    assert "-Dmunit.test=\\Qorders/a-suite.xml\\E" in commands[0]
    assert result["startup_check"]["suite"] == "src/test/munit/orders/a-suite.xml"


def test_a_start_check_where_no_test_ran_is_not_proof_of_a_start(project, monkeypatch):
    write_suites(project, "a-suite.xml", "b-suite.xml")
    commands = fake_maven_sequence(monkeypatch, [(fixture("ignored.log"), 0)])
    result = run(project, check_all_flows=True)
    assert len(commands) == 1
    assert result["startup_check"]["started"] is False
    assert result["status"] != "passed"


def test_a_suite_that_breaks_its_schema_names_each_error(project, monkeypatch):
    (project / "src" / "test" / "munit" / "snippets-suite.xml").write_text("<mule/>\n", encoding="utf-8")
    fake_maven_sequence(monkeypatch, [(fixture("startup-suite-schema.log"), 1)])
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]  # the same error is printed three times
    assert finding["file"] == "src/test/munit/snippets-suite.xml"
    assert (finding["line"], finding["column"]) == (75, 27)
    assert "breaks its schema: cvc-complex-type.2.4.a: Invalid content" in finding["message"]


def test_a_suite_schema_error_is_found_with_a_custom_log_layout(project, monkeypatch):
    # A project's own log4j2.xml (here the Anypoint Studio pattern) changes the shape of Mule's error lines.
    (project / "src" / "test" / "munit" / "snippets-suite.xml").write_text("<mule/>\n", encoding="utf-8")
    fake_maven_sequence(monkeypatch, [(fixture("startup-suite-schema-custom-layout.log"), 1)])
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert finding["file"] == "src/test/munit/snippets-suite.xml"
    assert (finding["line"], finding["column"]) == (75, 27)
    assert "breaks its schema: cvc-complex-type.2.4.a: Invalid content" in finding["message"]


@pytest.mark.parametrize(
    "line",
    [
        "INFO  2026-11-30 06:57:24,010 [main] [event: ] com.example.Audit: saw ERROR "
        "org.mule.runtime.module.deployment.impl.internal.application.DefaultMuleApplication: quoted text",
        "ERROR 2026-11-30 06:57:24,010 [main] [event: ] com.example.OrdersFlow: copied "
        "org.mule.runtime.module.deployment.impl.internal.application.DefaultMuleApplication: quoted text",
        'expected:<"ERROR org.mule.runtime.module.deployment.impl.internal.application.DefaultMuleApplication - x">',
    ],
)
def test_a_line_that_only_quotes_a_start_error_is_not_one(line):
    assert munit_run.STARTUP_ERROR.search(line) is None


def test_both_log_layouts_match_a_start_error():
    logger = "org.mule.runtime.module.deployment.impl.internal.application.DefaultMuleApplication"
    default = f"06:57:24.010 [Embedded] ERROR {logger} - There was '1' error"
    custom = f"ERROR 2026-11-30 06:57:24,010 [Embedded] [event: ] {logger}: There was '1' error"
    for line in (default, custom):
        match = munit_run.STARTUP_ERROR.search(line)
        assert match is not None
        assert match.group("message") == "There was '1' error"


@pytest.mark.parametrize("exit_code", [1, 0])
def test_a_suite_schema_error_is_found_with_an_unknown_log_layout(project, monkeypatch, exit_code):
    # A layout that puts the level after the logger: the start line is not recognised, the SAX lines still are.
    (project / "src" / "test" / "munit" / "snippets-suite.xml").write_text("<mule/>\n", encoding="utf-8")
    log = fixture("startup-suite-schema.log").replace(
        "06:57:24.010 [Embedded] ERROR org.mule.runtime.module.deployment.impl.internal.application."
        "DefaultMuleApplication - ",
        "org.mule.runtime.module.deployment.impl.internal.application.DefaultMuleApplication [ERROR] ",
    )
    assert munit_run.STARTUP_ERROR.search(log) is None
    if exit_code == 0:  # second case: no MUnit summary at all, as when the run stops before it
        log = log.split("[INFO] MUnit Run Summary")[0] + "[INFO] BUILD FAILURE\n"
        exit_code = 1
    fake_maven_sequence(monkeypatch, [(log, exit_code)])
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert finding["file"] == "src/test/munit/snippets-suite.xml"
    assert (finding["line"], finding["column"]) == (75, 27)


@pytest.mark.parametrize("exit_code", [0, 1])
def test_a_broken_suite_is_reported_when_other_suites_pass(project, monkeypatch, exit_code):
    # The broken suite is left out and the others run: its tests vanish from the counts without an error.
    (project / "src" / "test" / "munit" / "snippets-suite.xml").write_text("<mule/>\n", encoding="utf-8")
    block = fixture("startup-suite-schema-custom-layout.log").split("[INFO] MUnit Run Summary")[0]
    log = fixture("pass.log").replace(
        "[INFO] Running MULE_EE with version 4.9.9\n", "[INFO] Running MULE_EE with version 4.9.9\n" + block
    )
    fake_maven_sequence(monkeypatch, [(log, exit_code)])
    result = run(project)
    assert result["status"] == "failed"
    assert result["tests"]["tests"] == 2
    schema = [f for f in result["findings"] if "breaks its schema" in f["message"]]
    assert [(f["file"], f["line"], f["column"]) for f in schema] == [("src/test/munit/snippets-suite.xml", 75, 27)]
    assert schema[0]["message"].startswith("snippets-suite.xml breaks its schema, so its tests did not run: ")


def test_schema_errors_stay_with_their_own_file(project, monkeypatch):
    for name in ("a-suite.xml", "b-suite.xml"):
        (project / "src" / "test" / "munit" / name).write_text("<mule/>\n", encoding="utf-8")
    block = fixture("startup-suite-schema.log")
    second = block.replace("snippets-suite.xml", "b-suite.xml").replace("lineNumber: 75", "lineNumber: 9")
    unrelated = "org.xml.sax.SAXParseException; lineNumber: 1; columnNumber: 1; Content is not allowed in prolog.\n"
    output = unrelated + block.replace("snippets-suite.xml", "a-suite.xml") + second
    fake_maven_sequence(monkeypatch, [(output, 1)])
    result = run(project)
    located = sorted((f["file"], f["line"]) for f in result["findings"])
    assert located == [("src/test/munit/a-suite.xml", 75), ("src/test/munit/b-suite.xml", 9)]


COVERAGE_DATA = {
    "resources": [
        {
            "name": "orders.xml",
            "weight": 100.0,
            "flows": [
                {
                    "name": "get-order",
                    "type": "FLOW",
                    "locations": [
                        {"path": "get-order/processors/0", "lineNumber": 10},
                        {"path": "get-order/processors/1", "lineNumber": 12},
                        {"path": "get-order/errorHandler/0/processors/0", "lineNumber": 15},
                    ],
                    "coveredLocations": [{"path": "get-order/processors/0", "lineNumber": 10}],
                },
                {
                    "name": "build-problem",
                    "type": "SUB_FLOW",
                    "locations": [{"path": "build-problem/processors/0", "lineNumber": 20}],
                    "coveredLocations": [{"path": "build-problem/processors/0", "lineNumber": 20}],
                },
            ],
        }
    ]
}


def fake_coverage_run(monkeypatch, output: str, exit_code: int, data: str | None) -> None:
    """Replace Maven; the test run writes the MUnit plugin's coverage data file when data is given."""

    def run(command, project, timeout):
        if data is not None:
            folder = project / "target" / "munit-reports"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "coverage-report.data").write_text(data, encoding="utf-8")
        return subprocess.CompletedProcess(command, exit_code, output, "")

    monkeypatch.setattr(munit_run, "_run", run)
    monkeypatch.setattr(munit_run, "maven_version", lambda *_, **__: "3.9.16")


def test_coverage_is_null_when_the_project_does_not_run_it(project, monkeypatch):
    fake_maven(monkeypatch, fixture("pass.log"), 0)
    assert run(project)["coverage"] is None


def test_coverage_that_the_kernel_skips_is_a_warning(project, monkeypatch):
    warning = "[WARNING] Coverage is a EE only feature and you've selected to run over CE\n"
    fake_maven(monkeypatch, fixture("pass.log") + warning, 0)
    result = run(project)
    assert (result["status"], result["coverage"]) == ("passed", None)
    [finding] = [f for f in result["findings"] if "Mule Kernel" in f["message"]]
    assert finding["severity"] == "warning"


def test_coverage_lists_the_flows_no_test_ran(project, monkeypatch):
    fake_coverage_run(monkeypatch, fixture("coverage.log"), 1, json.dumps(COVERAGE_DATA))
    result = run(project)
    assert result["status"] == "failed"
    assert result["coverage"] == {
        "application_percent": 66.67,
        "below_limit": ["Application coverage is below defined limit. Required: 80.0% - Current: 66.67%"],
        "uncovered": [
            {"file": "src/main/mule/orders.xml", "flow": "get-order", "processors": 3, "not_run": 2, "lines": [12, 15]}
        ],
        "uncovered_truncated": False,
        "selected_tests_only": False,
    }
    assert 'See "coverage" for details, and references/coverage.md' in result["findings"][0]["message"]


def test_coverage_data_from_an_earlier_run_is_not_used(project, monkeypatch):
    folder = project / "target" / "munit-reports"
    folder.mkdir(parents=True)
    (folder / "coverage-report.data").write_text(json.dumps(COVERAGE_DATA), encoding="utf-8")
    fake_coverage_run(monkeypatch, fixture("coverage.log"), 1, None)
    result = run(project, test="orders-suite.xml")
    assert result["coverage"]["application_percent"] == 66.67
    assert result["coverage"]["uncovered"] is None
    assert result["coverage"]["selected_tests_only"] is True


@pytest.mark.parametrize("data", ["not json", "[]", '{"resources": [{"name": "orders.xml"}]}'])
def test_coverage_data_in_another_shape_keeps_the_summary(project, monkeypatch, data):
    fake_coverage_run(monkeypatch, fixture("coverage.log"), 1, data)
    result = run(project)
    assert result["coverage"]["uncovered"] is None
    assert result["coverage"]["below_limit"]


def test_coverage_lists_a_limited_number_of_flows(project, monkeypatch):
    flows = [
        {
            "name": f"flow-{n}",
            "locations": [{"path": f"flow-{n}/processors/0", "lineNumber": n}],
            "coveredLocations": [],
        }
        for n in range(munit_run.MAX_UNCOVERED_FLOWS + 1)
    ]
    data = {"resources": [{"name": "orders.xml", "flows": flows}]}
    fake_coverage_run(monkeypatch, fixture("coverage.log"), 1, json.dumps(data))
    result = run(project)["coverage"]
    assert len(result["uncovered"]) == munit_run.MAX_UNCOVERED_FLOWS
    assert result["uncovered_truncated"] is True


def test_coverage_with_a_decimal_comma_is_read(project, monkeypatch):
    output = fixture("coverage.log").replace("Application Coverage: 66.67%", "Application Coverage: 66,67%")
    fake_coverage_run(monkeypatch, output, 1, None)
    assert run(project)["coverage"]["application_percent"] == 66.67


@pytest.mark.parametrize("folder", ["inside", "elsewhere"])
def test_a_suite_that_is_not_well_formed_points_at_its_line(project, monkeypatch, folder):
    root = str(project) if folder == "inside" else "/somewhere/else/build"
    fake_maven(monkeypatch, fixture("not-well-formed.log").replace("PROJECT", root), 1)
    result = run(project)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert finding["file"] == "src/test/munit/orders-suite.xml"
    assert (finding["line"], finding["column"]) == (36, 7)
    assert finding["message"].startswith("src/test/munit/orders-suite.xml is not well-formed XML: The element type")
    assert "[Help 1]" not in finding["message"]


DEAD_SUITE = """<?xml version="1.0" encoding="UTF-8"?>
<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:munit="http://www.mulesoft.org/schema/mule/munit"
      xmlns:munit-tools="http://www.mulesoft.org/schema/mule/munit-tools">
  <munit:config name="errors-suite.xml"/>
  <munit:test name="dead" expectedErrorType="APP:NOT_FOUND">
    <munit:execution><flow-ref name="get-order"/></munit:execution>
    <munit:validation>
      <munit-tools:assert-that expression="#[vars.httpStatus]" is="#[MunitTools::equalTo(404)]"/>
    </munit:validation>
  </munit:test>
  <munit:test name="alive">
    <munit:execution><flow-ref name="get-order"/></munit:execution>
    <munit:validation>
      <munit-tools:assert-that expression="#[payload]" is="#[MunitTools::notNullValue()]"/>
    </munit:validation>
  </munit:test>
  <munit:test name="ignored" expectedErrorType="APP:NOT_FOUND" ignore="true">
    <munit:execution><flow-ref name="get-order"/></munit:execution>
    <munit:validation>
      <munit-tools:assert-that expression="#[payload]" is="#[MunitTools::notNullValue()]"/>
    </munit:validation>
  </munit:test>
  <munit:test name="no-validation" expectedErrorType="APP:NOT_FOUND">
    <munit:execution><flow-ref name="get-order"/></munit:execution>
  </munit:test>
</mule>
"""


def test_a_validation_after_an_expected_error_is_reported_as_a_warning(project, monkeypatch):
    (project / "src" / "test" / "munit" / "errors-suite.xml").write_text(DEAD_SUITE, encoding="utf-8")
    fake_maven(monkeypatch, fixture("pass.log"), 0)
    result = run(project)
    assert result["status"] == "passed"
    warnings = [
        f for f in result["findings"] if f["severity"] == "warning" and "munit:validation never runs" in f["message"]
    ]
    assert [(f["file"], f["line"]) for f in warnings] == [("src/test/munit/errors-suite.xml", 7)]
    assert "'dead'" in warnings[0]["message"]


CHECKED = '<munit-tools:assert-equals actual="#[payload]" expected="x"/>'


@pytest.mark.parametrize(
    ("expected", "steps", "found"),
    [
        ('expectedErrorType="ANY"', '<flow-ref name="main"/>' + CHECKED, 1),
        ('expectedErrorType="APP:X"', f'<flow-ref name="main"/><logger/>{CHECKED}<logger/>{CHECKED}', 1),
        ('expectedErrorType="ANY"', f'<try><flow-ref name="main"/></try>{CHECKED}', 1),
        ('expectedErrorType="ANY"', f'{CHECKED}<flow-ref name="main"/>', 0),
        ('expectedErrorType="ANY"', f'<flow-ref name="main"/>{CHECKED}<raise-error type="A:B"/>', 0),
        ('expectedErrorType="ANY"', f"<munit:set-event/>{CHECKED}", 0),  # the assertion itself is what is tested
        ('expectedErrorType="ANY"', f'<try><flow-ref name="main"/>{CHECKED}</try>', 0),
        ('expectedErrorType="ANY"', '<flow-ref name="main"/>', 0),
        ("", '<flow-ref name="main"/>' + CHECKED, 0),
    ],
)
def test_an_assertion_after_the_call_that_must_fail_is_reported(project, expected, steps, found):
    head = WEAK_SUITE.partition('  <munit:test name="empty">')[0]
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(
        f'{head}<munit:test name="t" {expected}>\n<munit:execution>{steps}</munit:execution></munit:test></mule>',
        encoding="utf-8",
    )
    findings = munit_run.dead_validations(project)
    assert [finding.line for finding in findings] == [head.count("\n") + 2] * found
    assert all("the assertion after the call checks nothing" in finding.message for finding in findings)


def test_a_suite_that_cannot_be_parsed_gives_no_warning(project):
    (project / "src" / "test" / "munit" / "broken-suite.xml").write_text("<mule><munit:test", encoding="utf-8")
    assert munit_run.dead_validations(project) == []


def test_a_suite_that_is_switched_off_gives_no_warning(project):
    suite = DEAD_SUITE.replace(
        '<munit:config name="errors-suite.xml"/>', '<munit:config name="errors-suite.xml" ignore="true"/>'
    )
    (project / "src" / "test" / "munit" / "errors-suite.xml").write_text(suite, encoding="utf-8")
    assert munit_run.dead_validations(project) == []


def test_an_absolute_location_is_kept_inside_the_project_only(project, tmp_path):
    inside = project / "src" / "main" / "mule" / "orders.xml"
    assert munit_run._source_file(project, str(inside)) == "src/main/mule/orders.xml"
    outside = tmp_path / "elsewhere.xml"
    outside.write_text("<mule/>", encoding="utf-8")
    assert munit_run._source_file(project, str(outside)) is None


def test_the_maven_output_is_kept_masked_in_the_build_folder(project, monkeypatch):
    (project / "target").mkdir(exist_ok=True)
    fake_maven(monkeypatch, fixture("pass.log") + "\nINFO token=do-not-print-this\n", 0)
    result = run(project, properties={"secret.token": "do-not-print-this"})
    assert result["log"] == "target/munit-run.log"
    text = (project / "target" / "munit-run.log").read_text(encoding="utf-8")
    assert "MUnit Run Summary" in text
    assert "do-not-print-this" not in text


def test_the_log_is_kept_when_maven_stops_before_it_makes_the_build_folder(project, monkeypatch):
    fake_maven(monkeypatch, "[ERROR] Non-parseable POM pom.xml\n", 1)
    assert run(project)["log"] == "target/munit-run.log"
    assert "Non-parseable POM" in (project / "target" / "munit-run.log").read_text(encoding="utf-8")


def test_a_log_that_cannot_be_written_is_null(project, monkeypatch):
    (project / "target").write_text("a file", encoding="utf-8")
    fake_maven(monkeypatch, fixture("pass.log"), 0)
    assert run(project)["log"] is None


FAKE_MAVEN = """#!/bin/sh
if [ "$1" = "-v" ]; then echo "Apache Maven 3.9.16 (abc)"; exit 0; fi
echo "[INFO] Running token do-not-print-this"
sh -c 'sleep 60 & echo $! > child.pid; wait'
"""


@pytest.mark.skipif(os.name == "nt", reason="a shell script stands in for Maven")
def test_a_timeout_stops_the_child_processes_and_keeps_the_log(project, capsys):
    maven = project / "fake-mvn"
    maven.write_text(FAKE_MAVEN, encoding="utf-8")
    maven.chmod(0o755)
    code = munit_run.main(
        ["--project", str(project), "--maven", str(maven), "--timeout", "2", "--property", "a.token=do-not-print-this"]
    )
    result = json.loads(capsys.readouterr().out)
    assert (code, result["status"], result["log"]) == (3, "environment", "target/munit-run.log")
    [finding] = result["findings"]
    assert "did not finish within 2 seconds" in finding["message"]
    assert "--timeout SECONDS" in finding["message"]
    log = (project / result["log"]).read_text(encoding="utf-8")
    assert log == "[INFO] Running token ****\n"
    child = int((project / "child.pid").read_text(encoding="utf-8"))
    for _ in range(50):  # the system removes a stopped process a moment later
        command = ["ps", "-o", "stat=", "-p", str(child)]
        listed = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
        if not listed.stdout.strip() or listed.stdout.strip().startswith("Z"):
            return
        time.sleep(0.1)
    pytest.fail("the child process is still there")


@pytest.mark.skipif(os.name == "nt", reason="Windows stops the processes with taskkill")
@pytest.mark.parametrize("missing", ["ps", "/proc"])
def test_the_child_processes_are_found_without_ps_or_without_proc(monkeypatch, missing):
    source = "/proc/self/stat" if missing == "ps" else shutil.which("ps")
    if not source or not Path(source).exists():
        pytest.skip("this system has only the other source")

    def refuse(*_: object, **__: object) -> None:
        raise FileNotFoundError(missing)

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        name = ("subprocess", "run") if missing == "ps" else ("os", "listdir")
        monkeypatch.setattr(getattr(mule_validate, name[0]), name[1], refuse)
        assert child.pid in mule_validate._descendants(os.getpid())
    finally:
        child.kill()
        child.wait()


@pytest.mark.parametrize("value", ["0", "-1", "1.5", ""])
def test_the_time_limit_is_a_positive_number(project, capsys, value):
    with pytest.raises(SystemExit) as stopped:
        munit_run.main(["--project", str(project), f"--timeout={value}"])
    assert stopped.value.code == 2
    assert "expected a whole number of seconds, 1 or more" in capsys.readouterr().err


def test_after_a_start_check_the_log_is_the_full_run(project, monkeypatch):
    (project / "target").mkdir(exist_ok=True)
    write_suites(project, "a-suite.xml", "b-suite.xml")
    fake_maven_sequence(
        monkeypatch, [(fixture("pass.log") + "\nSTART CHECK RUN\n", 0), (fixture("pass.log") + "\nFULL RUN\n", 0)]
    )
    result = run(project, check_all_flows=True)
    text = (project / result["log"]).read_text(encoding="utf-8")
    assert "FULL RUN" in text
    assert "START CHECK RUN" not in text


def test_a_test_that_cannot_be_built_names_the_cause(project, monkeypatch):
    fake_maven(monkeypatch, fixture("assertion.log"), 1, "bean-error.xml")
    [finding] = run(project)["findings"]
    assert finding["message"].startswith(
        "Test 'orders-suite.xml' in orders-suite.xml ended with an error: "
        "org.mule.runtime.core.api.config.ConfigurationException: Element 'plain text' is not defined in the Mule "
        "Registry (the test could not be built: "
    )


def test_an_assertion_that_quotes_a_bean_error_is_left_as_it_is(project, monkeypatch, tmp_path):
    report = tmp_path / "bean-failure.xml"
    report.write_text(
        fixture("bean-error.xml").replace("<error>", "<failure>").replace("</error>", "</failure>"), encoding="utf-8"
    )
    fake_maven(monkeypatch, fixture("assertion.log"), 1, str(report))
    [finding] = run(project)["findings"]
    assert finding["message"].startswith("Test 'orders-suite.xml' in orders-suite.xml failed: ")
    assert "the test could not be built" not in finding["message"]


# MUnit 3.7.5 logs "<ISO time> <thread> ERROR <message>" without the logger name (measured on Mule 4.9.9 and 4.9.22).


def test_munit_375_startup_error_names_the_missing_property(project, monkeypatch):
    fake_maven(monkeypatch, fixture("munit375-property-eager.log"), 1)
    result = run(project, check_all_flows=True)
    assert result["status"] == "failed"
    [finding] = result["findings"]
    assert "Couldn't find configuration property value for key ${missing.property.key}" in finding["message"]
    assert "could not read the cause" not in finding["message"]


def test_munit_375_startup_error_joins_the_place_and_the_cause(project, monkeypatch):
    fake_maven(monkeypatch, fixture("munit375-property-default.log"), 1)
    [finding] = run(project)["findings"]
    assert (
        "Exception thrown for param value @ uses-prop/processors/0: Couldn't find configuration property"
        in (finding["message"])
    )


def test_munit_375_startup_error_names_the_cause_for_any_parameter(project, monkeypatch):
    # The lines that MUnit 3.7.5 on Mule 4.9.22 logged for api-gateway:autodiscovery with apiId="${api.missing}".
    output = fixture("munit375-property-default.log").replace(
        "param value @ uses-prop/processors/0", "param apiId @ null"
    )
    fake_maven(monkeypatch, output.replace("missing.property.key", "api.missing"), 1)
    [finding] = run(project)["findings"]
    assert (
        "Exception thrown for param apiId @ null: Couldn't find configuration property value for key ${api.missing}"
        in finding["message"]
    )


def test_munit_375_startup_error_of_a_component_names_the_cause(project, monkeypatch):
    # The lines that MUnit 3.7.5 on Mule 4.9.22 logged for protocol="${proto}" with the value http.
    record = (
        "2026-12-24T21:47:26.659854Z Embedded ERROR Exception processing component request for "
        "`http:request-connection @ requests/connection\n"
        "java.lang.IllegalArgumentException: Could not transform simple value 'http' to type 'Protocol' in parameter "
        "'protocol'\n"
    )
    lines = fixture("munit375-property-default.log").splitlines(keepends=True)
    first = next(i for i, line in enumerate(lines) if "Exception thrown for param" in line)
    fake_maven(monkeypatch, "".join([*lines[:first], record, *lines[first + 2 :]]), 1)
    [finding] = run(project)["findings"]
    assert "requests/connection: Could not transform simple value 'http' to type 'Protocol'" in finding["message"]


def test_munit_375_port_in_use_is_an_environment_problem(project, monkeypatch):
    fake_maven(monkeypatch, fixture("munit375-port-eager.log"), 1)
    result = run(project, check_all_flows=True)
    assert result["status"] == "environment"
    assert "Address already in use" in result["findings"][0]["message"]


def test_munit_375_runtime_wording_points_at_min_mule_version(project, monkeypatch):
    fake_maven(monkeypatch, fixture("munit375-runtime-too-old.log"), 1)
    [finding] = run(project)["findings"]
    assert finding["file"] == "mule-artifact.json"
    assert "minMuleVersion 4.9.24 in mule-artifact.json is higher than the runtime 4.9.22" in finding["message"]


def test_munit_375_suite_schema_error_is_one_finding_for_a_run_that_did_not_start(project, monkeypatch):
    (project / "src" / "test" / "munit" / "bad-suite.xml").write_text("<mule/>\n", encoding="utf-8")
    fake_maven(monkeypatch, fixture("munit375-suite-schema.log"), 1)
    result = run(project)
    [finding] = result["findings"]
    assert (finding["file"], finding["line"]) == ("src/test/munit/bad-suite.xml", 12)
    assert finding["message"].startswith("The application did not start: bad-suite.xml breaks its schema: ")


def test_batch_without_the_enterprise_runtime_names_the_product(project, monkeypatch):
    fake_maven(monkeypatch, fixture("munit375-batch-kernel.log"), 1)
    [finding] = run(project)["findings"]
    assert finding["file"] == "mule-artifact.json"
    assert "mule-batch.xsd" in finding["message"]
    assert '"requiredProduct": "MULE_EE"' in finding["message"]
    assert "MUnit ran the Mule Kernel (MULE_CE)" in finding["message"]


def test_batch_advice_does_not_name_the_kernel_when_the_log_does_not(project, monkeypatch):
    output = fixture("munit375-batch-kernel.log").replace("MULE_CE", "MULE_EE")
    fake_maven(monkeypatch, output, 1)
    [finding] = run(project)["findings"]
    assert "Mule Kernel" not in finding["message"]
    assert "Batch is only in the Enterprise Edition" in finding["message"]


def test_api_gateway_without_the_enterprise_runtime_names_the_product(project, monkeypatch):
    # The schema that the Mule Kernel could not load for api-gateway:autodiscovery (MUnit 3.7.5, Mule 4.9.22).
    output = fixture("munit375-batch-kernel.log").replace("batch.xml", "app.xml").replace("/batch/", "/api-gateway/")
    fake_maven(monkeypatch, output.replace("mule-batch.xsd", "mule-api-gateway.xsd"), 1)
    [finding] = run(project)["findings"]
    assert finding["file"] == "mule-artifact.json"
    assert "could not load the api-gateway schema" in finding["message"]
    assert "Batch" not in finding["message"]
    assert '"requiredProduct": "MULE_EE"' in finding["message"]


def test_batch_advice_does_not_depend_on_the_log_layout(project, monkeypatch):
    output = (
        "[INFO] --- munit:3.4.0:test (test) @ orders-app ---\n"
        "ERROR 2026-12-13 10:00:00,000 [Embedded] [event: ] custom.Logger: Error loading: batch.xml, Can't resolve "
        "http://www.mulesoft.org/schema/mule/batch/current/mule-batch.xsd, A dependency or plugin might be missing\n"
        "[INFO] BUILD FAILURE\n"
    )
    fake_maven(monkeypatch, output, 1)
    [finding] = run(project)["findings"]
    assert finding["file"] == "mule-artifact.json"
    assert "Add the connector" not in finding["message"]


def test_munit_375_error_records_of_a_run_that_started_are_not_a_failed_start(project, monkeypatch):
    output = fixture("pass.log").replace(
        "[INFO] Running MULE_EE with version 4.9.9\n",
        "[INFO] Running MULE_EE with version 4.9.9\n"
        "2026-12-13T15:20:46.982163Z Embedded ERROR Error stopping connection provider of 'Database_Config'\n",
    )
    fake_maven(monkeypatch, output, 0)
    result = run(project)
    assert result["status"] == "passed"
    assert result["findings"] == []
    assert munit_run._startup_findings(output, project, {}) == ([], False)


def test_a_runtime_line_for_another_version_names_no_file(project, monkeypatch):
    (project / "mule-artifact.json").write_text('{"minMuleVersion": "4.9.0"}\n', encoding="utf-8")
    fake_maven(monkeypatch, fixture("munit375-runtime-too-old.log"), 1)
    [finding] = run(project)["findings"]
    assert finding["file"] is None
    assert "Artifact orders-app requires a newer runtime version" in finding["message"]


def test_a_test_error_points_past_a_known_warning(project, monkeypatch):
    (project / "src" / "test" / "munit" / "kafka-suite.xml").write_text("<mule/>\n", encoding="utf-8")
    message = (
        "org.mule.runtime.core.api.config.ConfigurationException: [orders.xml:9]: Connection is not secure. "
        "Should use `HTTPS`\n[kafka-suite.xml:11]: Cannot use error type 'KAFKA:NOT_FOUND': namespace already exists."
    )
    assert munit_run._test_location(project, "kafka-suite.xml", message) == ("src/test/munit/kafka-suite.xml", 11)
    only_warning = "ConfigurationException: [orders.xml:9]: Connection is not secure. Should use `HTTPS`"
    assert munit_run._test_location(project, None, only_warning) == ("src/main/mule/orders.xml", 9)


@pytest.mark.parametrize(
    ("version", "status", "java"), [("4.4.0-20250530", "environment", True), ("4.6.25", "failed", False)]
)
def test_an_old_runtime_that_runs_no_test_is_named(project, monkeypatch, version, status, java):
    fake_maven(monkeypatch, fixture("old-runtime.log").replace("4.4.0-20250530", version), 1)
    result = run(project)
    [finding] = result["findings"]
    assert result["status"] == status
    assert f"MUnit ran no test on Mule {version} and named no cause" in finding["message"]
    assert ("runs on Java 17 only from 4.6" in finding["message"]) is java


def test_an_old_runtime_is_not_blamed_when_another_cause_is_possible(project, monkeypatch):
    fake_maven(monkeypatch, fixture("ignored.log").replace("4.9.9", "4.6.25"), 1)
    assert "none found or all ignored" in run(project)["findings"][0]["message"]
    fake_maven(monkeypatch, fixture("old-runtime.log"), 1)
    assert "Mule 4.4.0" not in run(project, test="orders-suite.xml#no-such-test")["findings"][0]["message"]


def test_no_test_on_a_supported_runtime_blames_no_version(project, monkeypatch):
    fake_maven(monkeypatch, fixture("old-runtime.log").replace("4.4.0-20250530", "4.9.22"), 1)
    [finding] = run(project)["findings"]
    assert "These skills are made for" not in finding["message"]
    assert "No tests were executed" in finding["message"]


def test_a_bare_suite_name_that_finds_nothing_explains_the_path(project, monkeypatch):
    fake_maven(monkeypatch, fixture("no-suites-found.log"), 1)
    result = run(project, test="cov-b-suite.xml")
    [finding] = result["findings"]
    assert result["status"] == "failed"
    assert "found no suite for --test cov-b-suite.xml" in finding["message"]
    assert "path below src/test/munit" in finding["message"]


def test_a_test_error_shows_the_located_problem_after_many_warnings(project):
    (project / "src" / "main" / "mule" / "orders.xml").write_text("<mule/>\n", encoding="utf-8")
    warning = "[orders.xml:{}]: Connection is not secure. Should use `HTTPS`"
    lines = ["org.mule.runtime.core.api.config.ConfigurationException: " + warning.format(1)]
    lines += [warning.format(n) for n in (2, 3, 4)] + ["[orders.xml:108]: Invalid field name identifier"]
    text = "&#10;".join(lines)
    reports = project / "target" / "surefire-reports"
    reports.mkdir(parents=True)
    (reports / "TEST-munit.MULE_EE.4.9.9.orders-suite.xml").write_text(
        '<testsuite><testcase name="t1" classname="munit.MULE_EE.4.9.9.orders-suite">'
        f'<error message="x">{text}</error></testcase></testsuite>\n',
        encoding="utf-8",
    )
    [(finding, _)] = munit_run.read_reports(project, {}, {})
    assert (finding.file, finding.line) == ("src/main/mule/orders.xml", 108)
    assert "Invalid field name identifier" in finding.message


def test_a_test_pattern_after_the_hash_gets_a_hint(project, monkeypatch):
    output = fixture("pass.log").replace(
        "Tests: 2, Errors: 0, Failures: 0, Skipped: 1", "Tests: 0, Errors: 0, Failures: 0, Skipped: 0"
    )
    fake_maven(monkeypatch, output, 1)
    [finding] = run(project, test="orders-suite.xml#orders-.*")["findings"]
    assert "must be the exact test name" in finding["message"]


SEVERAL_PLACES = (
    "[app.xml:7]: Connection is not secure. Should use `HTTPS`\n"
    "[app.xml:8]: Connection is not secure. Should use `HTTPS`\n"
    "[orders-suite.xml:10; orders-suite.xml:11]: The configuration element 'munit:before-test' can only appear once."
)


def test_a_startup_problem_with_several_places_is_the_error_not_the_warnings(project):
    # Measured on Mule 4.9.22 with MUnit 3.7.5: a suite with two before-test elements and an HTTP listener.
    (project / "src" / "main" / "mule" / "app.xml").write_text("<mule/>\n", encoding="utf-8")
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text("<mule/>\n", encoding="utf-8")
    output = (
        "2026-12-15T16:57:01.530988Z Embedded ERROR org.mule.runtime.core.api.config.ConfigurationException: "
        + SEVERAL_PLACES
        + "\n\n2026-12-15T16:57:01.573823Z Embedded ERROR Failed to deploy artifact [orders]\n"
    )
    findings, environment = munit_run._startup_findings(output, project, {}, fallback=True)
    error, *warnings = findings
    assert environment is False
    assert (error.severity, error.file, error.line) == ("error", "src/test/munit/orders-suite.xml", 10)
    assert "'munit:before-test' can only appear once" in error.message
    assert [(w.severity, w.line) for w in warnings] == [("warning", 7), ("warning", 8)]


def test_a_test_error_shows_a_problem_with_several_places_first(project):
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text("<mule/>\n", encoding="utf-8")
    text = "&#10;".join(
        [
            "org.mule.runtime.core.api.config.ConfigurationException: " + SEVERAL_PLACES.splitlines()[0],
            *SEVERAL_PLACES.splitlines()[1:],
        ]
    )
    reports = project / "target" / "surefire-reports"
    reports.mkdir(parents=True)
    (reports / "TEST-munit.MULE_EE.4.9.22.orders-suite.xml").write_text(
        '<testsuite><testcase name="orders-suite.xml" classname="munit.MULE_EE.4.9.22.orders-suite">'
        f'<error message="x">{text}</error></testcase></testsuite>\n',
        encoding="utf-8",
    )
    [(finding, _)] = munit_run.read_reports(project, {}, {})
    assert (finding.file, finding.line) == ("src/test/munit/orders-suite.xml", 10)
    assert finding.message.split(": ", 1)[1].startswith("[orders-suite.xml:10; orders-suite.xml:11]: The configuration")


MATCHED_APP = """<mule xmlns="http://www.mulesoft.org/schema/mule/core"
      xmlns:doc="http://www.mulesoft.org/schema/mule/documentation">
  <flow name="main">
    <logger message="one" doc:name="Log one" doc:id="11111111-1111-4111-8111-111111111111"/>
    <set-payload value="real" doc:name="Set real"/>
  </flow>
</mule>
"""


def with_(name: str, value: str) -> str:
    """A matcher's with-attributes element with one attribute."""
    attribute = f'<munit-tools:with-attribute attributeName="{name}" whereValue="{value}"/>'
    return f"<munit-tools:with-attributes>{attribute}</munit-tools:with-attributes>"


MATCHER_SUITE = f"""<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:munit="http://www.mulesoft.org/schema/mule/munit"
      xmlns:munit-tools="http://www.mulesoft.org/schema/mule/munit-tools">
  <munit:config name="m-suite"/>
  <munit:test name="t">
    <munit:behavior>
      <munit-tools:mock-when processor="set-payload">
        {with_("doc:name", "Set old")}
      </munit-tools:mock-when>
      <munit-tools:mock-when processor="set-payload">
        {with_("doc:name", "Set real")}
      </munit-tools:mock-when>
      <munit-tools:spy processor="mule:logger">
        {with_("doc:id", "99999999-9999-4999-8999-999999999999")}
      </munit-tools:spy>
      <munit-tools:mock-when processor="logger">
        {with_("doc:name", "#[vars.name]")}
      </munit-tools:mock-when>
    </munit:behavior>
    <munit:execution><flow-ref name="main"/></munit:execution>
    <munit:validation>
      <munit-tools:verify-call processor="logger" times="0">
        {with_("doc:name", "Log uno")}
      </munit-tools:verify-call>
      <munit-tools:verify-call processor="logger" times="1">
        {with_("doc:name", "Log uno")}
      </munit-tools:verify-call>
    </munit:validation>
  </munit:test>
  <munit:test name="off" ignore="true">
    <munit:behavior>
      <munit-tools:mock-when processor="set-payload">
        {with_("doc:name", "Set old")}
      </munit-tools:mock-when>
    </munit:behavior>
    <munit:execution><flow-ref name="main"/></munit:execution>
  </munit:test>
</mule>
"""


def test_a_matcher_that_matches_no_processor_is_a_warning(project):
    (project / "src" / "main" / "mule" / "orders.xml").write_text(MATCHED_APP, encoding="utf-8")
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(MATCHER_SUITE, encoding="utf-8")
    found = munit_run.stale_matchers(project)
    # Not reported: the matching mock, the expression, the verify-call with times="1" (MUnit fails it) and the
    # matcher of the ignored test.
    assert [(f.line, f.message.split(" matches")[0]) for f in found] == [
        (6, 'munit-tools:mock-when for set-payload with doc:name="Set old"'),
        (12, 'munit-tools:spy for mule:logger with doc:id="99999999-9999-4999-8999-999999999999"'),
        (21, 'munit-tools:verify-call for logger with doc:name="Log uno"'),
    ]
    assert all(f.severity == "warning" and f.file == "src/test/munit/orders-suite.xml" for f in found)


@pytest.mark.parametrize(
    ("value", "reported"),
    [("#['Set old']", True), ("#['Set real']", False), ("#['Set ' ++ 'old']", False), ("#['Set $(vars.name)']", False)],
)
def test_a_text_in_an_expression_is_compared_like_the_text(project, value, reported):
    (project / "src" / "main" / "mule" / "orders.xml").write_text(MATCHED_APP, encoding="utf-8")
    suite = MATCHER_SUITE.replace('whereValue="Set old"', f'whereValue="{value}"', 1)
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(suite, encoding="utf-8")
    found = munit_run.stale_matchers(project)
    assert ([f.message.split(" matches")[0] for f in found if f.line == 6]) == (
        ['munit-tools:mock-when for set-payload with doc:name="Set old"'] if reported else []
    )


def test_a_flow_matcher_is_not_judged_when_an_import_cannot_be_read(project):
    app = MATCHED_APP.replace('<flow name="main">', '<import file="from-a-library.xml"/>\n  <flow name="main">')
    (project / "src" / "main" / "mule" / "orders.xml").write_text(app, encoding="utf-8")
    suite = MATCHER_SUITE.replace('processor="set-payload">', 'processor="flow-ref">', 1)
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(suite, encoding="utf-8")
    found = munit_run.stale_matchers(project)
    assert [f.line for f in found] == [12, 21]
    assert all("from-a-library.xml" in f.message for f in found)


def test_a_switched_off_suite_gives_no_matcher_warning(project):
    (project / "src" / "main" / "mule" / "orders.xml").write_text(MATCHED_APP, encoding="utf-8")
    suite = MATCHER_SUITE.replace('<munit:config name="m-suite"/>', '<munit:config name="m-suite" ignore="true"/>')
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(suite, encoding="utf-8")
    assert munit_run.stale_matchers(project) == []


@pytest.mark.parametrize(
    ("counts", "reported"),
    [
        pytest.param('atLeast="1" atMost="3"', False, id="at least one"),
        pytest.param('atMost="3"', True, id="only at most"),
        pytest.param('atLeast="0"', True, id="at least zero"),
        pytest.param("", False, id="default count"),
    ],
)
def test_only_a_verify_call_that_allows_zero_calls_is_judged(project, counts, reported):
    (project / "src" / "main" / "mule" / "orders.xml").write_text(MATCHED_APP, encoding="utf-8")
    suite = MATCHER_SUITE.replace(
        '<munit-tools:verify-call processor="logger" times="0">',
        f'<munit-tools:verify-call processor="logger" {counts}>',
    )
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(suite, encoding="utf-8")
    lines = [f.line for f in munit_run.stale_matchers(project)]
    assert (21 in lines) is reported


def test_a_placeholder_on_either_side_is_not_judged(project):
    app = MATCHED_APP.replace('doc:name="Set real"', 'doc:name="${set.name}"')
    (project / "src" / "main" / "mule" / "orders.xml").write_text(app, encoding="utf-8")
    suite = MATCHER_SUITE.replace('whereValue="99999999-9999-4999-8999-999999999999"', 'whereValue="${spy.id}"')
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(suite, encoding="utf-8")
    # The set-payload mock may match "${set.name}", and the spy's value is set at runtime: only the verify-call stays.
    assert [f.line for f in munit_run.stale_matchers(project)] == [21]


CAUSE_LOG = """\
=== Running suite: other-suite.xml                                           ===
+ Running test: rate                                                           +
Message               : "Something else"
=== Running suite: orders-suite.xml                                          ===
+ Running test: rate                                                           +
2026-01-01T10:00:00Z [MuleRuntime].uber.13: [app].main.CPU_LITE @1 ERROR
********************************************************************************
Message               : "Trying to output non-whitespace characters outside main element tree (in prolog or epilog), \
while writing Xml at ." evaluating expression: "payload.reply.rate as Number".
Element               : main/processors/0 @ app:orders.xml:15 (Rate)
Element DSL           : <set-variable doc:name="Rate"></set-variable>
+ Running test: other                                                          +
= Tests run: 2 - Failed: 2 - Errors: 0 - Skipped: 0 - Time elapsed: 0.20 sec   =
"""
COUNT_SUITE = """<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:munit="http://www.mulesoft.org/schema/mule/munit"
    xmlns:munit-tools="http://www.mulesoft.org/schema/mule/munit-tools">
  <munit:test name="rate"><munit:validation>
    <munit-tools:verify-call processor="email:mark-as-read" times="1"><munit-tools:with-attributes>
      <munit-tools:with-attribute attributeName="{name}" whereValue="7"/>
    </munit-tools:with-attributes></munit-tools:verify-call>
  </munit:validation></munit:test>
</mule>
"""


def cause(project: Path, text: str, *, test: str = "rate", tag: str = "failure", log: str = "") -> str:
    """What read_reports adds to the message of a failed test."""
    reports = project / "target" / "surefire-reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "TEST-munit.MULE_EE.4.9.9.orders-suite.xml").write_text(
        f'<testsuite><testcase name="{test}" classname="MULE_EE.4.9.9.orders-suite">'
        f"<{tag}>{text}</{tag}></testcase></testsuite>\n",
        encoding="utf-8",
    )
    [(finding, _)] = munit_run.read_reports(project, {}, {}, log)
    return finding.message.partition("ause: ")[2]


def test_a_handled_xml_error_in_the_log_of_the_test_is_named(project):
    text = "java.lang.AssertionError: \nExpected: 1.5\nbut: null"
    found = cause(project, text, log=CAUSE_LOG)
    assert found.startswith(
        "while this test ran, Mule logged an error at orders.xml:15: Trying to output non-whitespace"
    )
    assert "output application/java ---" in found
    assert cause(project, text, test="other", log=CAUSE_LOG) == ""  # the error belongs to another test
    assert cause(project, text, log=CAUSE_LOG.replace("orders-suite.xml ", "third-suite.xml  ")) == ""
    long = "a-test-with-a-name-that-is-longer-than-the-line-that-munit-prints-for-it"
    cut = CAUSE_LOG.replace("rate                                                           +", f"{long[:63]}+")
    assert cause(project, text, test=long, log=cut) == found


def test_a_csv_error_names_the_missing_output(project):
    text = "CSV Structure should be either an `Array` or an `Object` but got String, while writing CSV."
    found = cause(project, text, tag="error")
    assert found.startswith("The expression writes a value as XML or CSV that this format cannot hold.")
    assert "CSV an object or a list of objects" in found  # the output directive can be there on purpose


@pytest.mark.parametrize(("name", "named"), [("emailId", True), ("doc:name", False), ("topic", False)])
def test_a_count_of_zero_names_the_attributes_that_can_have_another_type(project, name, named):
    suite = COUNT_SUITE.replace("{name}", name)
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(suite, encoding="utf-8")
    text = "java.lang.AssertionError: On email:mark-as-read. Expected 1 but got {} calls"
    assert ("also compares emailId" in cause(project, text.format(0))) is named
    assert cause(project, text.format(2)) == ""
    both = cause(project, text.format(0), log=CAUSE_LOG)
    assert ("also compares emailId" in both) is named
    assert "Mule logged an error at orders.xml:15" in both
    allowed = suite.replace('times="1"', 'times="0"')
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(allowed, encoding="utf-8")
    assert cause(project, text.format(0)) == ""  # this verify-call did not fail


def test_the_lint_rules_about_mocks_and_events_are_in_the_result(tmp_path):
    app = tmp_path / "app"
    shutil.copytree(Path(__file__).resolve().parent.parent / "probes" / "event-and-target-mocks", app)
    found = munit_run._with_warnings({"findings": []}, app)["findings"]
    assert [f["severity"] for f in found] == ["warning"] * 5
    assert sum("See references/mocking.md of the mule-munit skill." in f["message"] for f in found) == 2


@pytest.mark.parametrize("reader", ["src/main/mule/reader.xml", "src/test/munit/other-suite.xml"])
def test_a_variable_of_before_suite_that_only_a_flow_reads_is_in_the_result(project, reader):
    core = 'xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:munit="http://www.mulesoft.org/schema/mule/munit"'
    suite = '<munit:before-suite name="b">\n<set-variable variableName="token" value="1"/></munit:before-suite>'
    (project / "src/test/munit/first-suite.xml").write_text(f"<mule {core}>{suite}</mule>", encoding="utf-8")
    flow = f'<mule {core}><flow name="reads-token"><logger message="#[vars.token]"/></flow></mule>'
    (project / reader).write_text(flow, encoding="utf-8")
    found = [f for f in munit_run.mock_and_event_problems(project) if "vars.token" in f.message]
    # Another suite that reads the variable says nothing about this one.
    assert [f.line for f in found] == ([2] if "main" in reader else [])


WEAK_SUITE = """<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:munit="http://www.mulesoft.org/schema/mule/munit"
      xmlns:munit-tools="http://www.mulesoft.org/schema/mule/munit-tools">
  <munit:config name="weak-suite"/>
  <munit:test name="empty">
    <munit:execution><flow-ref name="main"/></munit:execution>
  </munit:test>
  <munit:test name="logged-only">
    <munit:execution><flow-ref name="main"/></munit:execution>
    <munit:validation><logger message="done"/></munit:validation>
  </munit:test>
  <munit:test name="asserts">
    <munit:execution><flow-ref name="main"/></munit:execution>
    <munit:validation><munit-tools:assert-equals actual="#[payload]" expected="x"/></munit:validation>
  </munit:test>
  <munit:test name="expects-error" expectedErrorType="APP:NOT_FOUND">
    <munit:execution><flow-ref name="main"/></munit:execution>
  </munit:test>
  <munit:test name="verifies">
    <munit:execution><flow-ref name="main"/></munit:execution>
    <munit:validation><munit-tools:verify-call processor="logger" times="1"/></munit:validation>
  </munit:test>
  <munit:test name="off" ignore="true">
    <munit:execution><flow-ref name="main"/></munit:execution>
  </munit:test>
</mule>
"""


@pytest.mark.parametrize(
    ("inside", "empty"),
    [
        ('<munit-tools:store key="k"><munit-tools:value>#[payload]</munit-tools:value></munit-tools:store>', True),
        ('<munit-tools:assert-that expression="#[payload]" is="#[MunitTools::equalTo(\'a\')]"/>', False),
        ('<flow-ref name="shared-assertions"/>', False),
    ],
)
def test_a_spy_that_only_stores_a_value_checks_nothing(project, inside, empty):
    spy = f'<munit-tools:spy processor="logger"><munit-tools:before-call>{inside}</munit-tools:before-call>'
    suite = WEAK_SUITE.replace(
        "<munit:execution>", f"<munit:behavior>{spy}</munit-tools:spy></munit:behavior>\n    <munit:execution>", 1
    )
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(suite, encoding="utf-8")
    assert any("Test 'empty' checks nothing" in f.message for f in munit_run.weak_tests(project)) is empty


def test_tests_that_check_nothing_or_are_switched_off_are_warnings(project):
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(WEAK_SUITE, encoding="utf-8")
    found = munit_run.weak_tests(project)
    assert [(f.line, f.message.split(":")[0].split(" is ")[0]) for f in found] == [
        (4, "Test 'empty' checks nothing"),
        (7, "Test 'logged-only' checks nothing"),
        (22, "Test 'off'"),
    ]
    assert "switched off" in found[2].message
    assert all(f.severity == "warning" for f in found)


def test_a_switched_off_suite_is_one_warning(project):
    suite = WEAK_SUITE.replace('<munit:config name="weak-suite"/>', '<munit:config name="weak-suite" ignore="true"/>')
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(suite, encoding="utf-8")
    [finding] = munit_run.weak_tests(project)
    assert finding.line == 3
    assert "The suite is switched off" in finding.message


def test_shared_assertions_and_custom_checks_count(project):
    suite = WEAK_SUITE.replace(
        '<munit:validation><logger message="done"/></munit:validation>',
        '<munit:validation><flow-ref name="assert-response"/></munit:validation>',
    ).replace(
        '<munit:test name="empty">\n    <munit:execution><flow-ref name="main"/></munit:execution>',
        '<munit:test name="empty">\n    <munit:execution><flow-ref name="main"/></munit:execution>\n'
        '    <munit:validation><munit-tools:run-custom assertion="com.example.Check"/></munit:validation>',
    )
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(suite, encoding="utf-8")
    assert [f.message.split(" is ")[0] for f in munit_run.weak_tests(project)] == ["Test 'off'"]


OBJECT_FAILURE = [
    "java.lang.AssertionError:  at file: [orders-suite.xml], line: [8]",
    'Expected: "SHOW" as String {encoding: "UTF-8"}',
    "     but: {",
    '  id: "A1",',
    "  lines: [",
    "    {",
    '      note: "two\\nlines"',
    "    }",
    "  ]",
    '} as Object {mediaType: "application/json"} at (root)',
    "\tat org.hamcrest.MatcherAssert.assertThat(MatcherAssert.java:20)",
]


def test_the_compared_values_of_a_failed_assertion_are_shown_whole():
    assert munit_run._compared_values(OBJECT_FAILURE) == (
        "java.lang.AssertionError:  at file: [orders-suite.xml], line: [8]\n"
        'Expected: "SHOW" as String {encoding: "UTF-8"}\n'
        'but: { id: "A1", lines: [ { note: "two\\nlines" } ] } as Object {mediaType: "application/json"} at (root)'
    )


def test_a_failure_without_compared_values_keeps_its_first_lines():
    assert (
        munit_run._compared_values(["java.lang.AssertionError: On kafka:publish. Expected 1 but got 0 calls"]) is None
    )


def test_a_long_actual_value_points_to_the_log(project, monkeypatch):
    values = "&#10;".join(f"    name: row {number}," for number in range(200))
    failure = f"java.lang.AssertionError: x&#10;Expected: 1&#10;     but: {{&#10;{values}&#10;}} at (root)"
    report = (
        '<testsuite><testcase name="t1" classname="munit.MULE_EE.4.9.22.orders-suite">'
        f"<failure><![CDATA[{failure}]]></failure></testcase></testsuite>\n"
    )
    reports = project / "target" / "surefire-reports"
    fake_maven(monkeypatch, fixture("assertion.log"), 1)

    def run_and_report(command, project, timeout):
        reports.mkdir(parents=True, exist_ok=True)
        (reports / "TEST-munit.MULE_EE.4.9.22.orders-suite.xml").write_text(report, encoding="utf-8")
        return subprocess.CompletedProcess(command, 1, fixture("assertion.log"), "")

    monkeypatch.setattr(munit_run, "_run", run_and_report)
    [finding] = run(project)["findings"]
    assert "but: { name: row 0, name: row 1," in finding["message"]
    assert finding["message"].endswith('(cut; the whole value is in the file that "log" names)')
    assert len(finding["message"]) <= 1000


def test_a_suite_in_another_encoding_does_not_stop_the_script(project, monkeypatch):
    """Java reads GB2312; the parser of Python does not and raises a ValueError, not a parse error."""
    suite = project / "src/test/munit/other-suite.xml"
    suite.write_text(
        '<?xml version="1.0" encoding="GB2312"?>\n<mule xmlns="http://www.mulesoft.org/schema/mule/core"/>\n',
        encoding="utf-8",
    )
    fake_maven(monkeypatch, fixture("pass.log"), 0)
    assert run(project, check_all_flows=True)["status"] == "passed"


def test_a_second_run_in_the_same_project_does_not_start(project, monkeypatch, capsys):
    commands = fake_maven(monkeypatch, fixture("pass.log"), 0)
    call = ["--project", str(project), "--maven", "mvn"]
    with munit_run._only_run(project):
        assert munit_run.main(call) == 3
    [finding] = json.loads(capsys.readouterr().out)["findings"]
    assert "Another munit_run.py is running in this project" in finding["message"]
    assert commands == []
    assert munit_run.main(call) == 0  # the lock ends with the run


@pytest.mark.skipif(os.name == "nt", reason="a shell script stands in for Maven")
def test_the_time_limit_covers_the_question_for_the_version(project, capsys):
    slow = project / "slow-mvn"
    slow.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
    slow.chmod(0o755)
    started = time.monotonic()
    assert munit_run.main(["--project", str(project), "--maven", str(slow), "--timeout", "1"]) == 3
    assert time.monotonic() - started < 20
    [finding] = json.loads(capsys.readouterr().out)["findings"]
    assert "slow-mvn -v did not finish within 1 seconds" in finding["message"]
    assert "only asks Maven for its version" in finding["message"]


def failing_report(*texts: str) -> str:
    cases = "".join(
        f'<testcase name="orders-{number}" classname="MULE_EE.4.9.9.orders-suite"><failure>'
        f"java.lang.AssertionError:  at file: [orders-suite.xml], line: [{number}]&#10;{text}</failure></testcase>"
        for number, text in enumerate(texts, start=1)
    )
    return f'<testsuite name="MULE_EE.4.9.9.orders-suite">{cases}</testsuite>'


def test_many_tests_with_the_same_problem_are_one_finding(project, monkeypatch):
    texts = ["Connection refused"] * 150 + ["Expected: 1"] * 3
    fake_maven(monkeypatch, fixture("assertion.log"), 1, failing_report(*texts))
    result = run(project)
    first, *others = result["findings"]
    assert first["message"].startswith("Test 'orders-1' in orders-suite.xml failed: ")
    assert first["line"] == 1
    names = ", ".join(f"orders-{number}" for number in range(2, 12))
    assert first["message"].endswith(f"149 more tests have the same problem: {names} and 139 more.")
    assert [finding["line"] for finding in others] == [151, 152, 153]  # few enough to name each place


def test_many_different_problems_are_cut_with_the_path_of_the_log(project, monkeypatch):
    texts = [f"Expected: {number}" for number in range(100)]
    fake_maven(monkeypatch, fixture("assertion.log"), 1, failing_report(*texts))
    findings = run(project)["findings"]
    assert len(findings) == munit_run.MAX_PROBLEMS + 1
    assert findings[-1]["message"].startswith("70 more problems of failed tests are not shown; target/munit-run.log")


def suite_with(project: Path, *tests: str) -> list[str]:
    """The names of the tests that check nothing, among tests with the given content (named a, b, ...)."""
    head = WEAK_SUITE.partition('  <munit:test name="empty">')[0]
    body = "".join(f'<munit:test name="{chr(97 + i)}">{text}</munit:test>' for i, text in enumerate(tests))
    (project / "src" / "test" / "munit" / "orders-suite.xml").write_text(f"{head}{body}</mule>", encoding="utf-8")
    return [f.message.split("'")[1] for f in munit_run.weak_tests(project) if "checks nothing" in f.message]


def test_assertions_in_a_flow_of_the_test_files_count(project):
    head = WEAK_SUITE.partition("  <munit:config")[0]
    (project / "src" / "test" / "resources").mkdir(parents=True)
    (project / "src" / "test" / "resources" / "shared.xml").write_text(
        f'{head}<sub-flow name="check-order"><munit-tools:assert-equals actual="#[payload]" expected="7"/></sub-flow>'
        '<sub-flow name="check-all"><flow-ref name="check-order"/></sub-flow>'
        '<sub-flow name="log-all"><logger/></sub-flow></mule>',
        encoding="utf-8",
    )
    call = '<munit:execution><flow-ref name="main"/><flow-ref name="{}"/></munit:execution>'
    names = ("check-order", "check-all", "log-all", "#[vars.check]")
    assert suite_with(project, *(call.format(name) for name in names)) == ["c"]


def test_a_check_that_cannot_fail_is_no_check(project):
    spy = '<munit:behavior><munit-tools:spy processor="logger"><munit-tools:before-call>{}</munit-tools:before-call>'
    spy += '</munit-tools:spy></munit:behavior><munit:execution><flow-ref name="main"/></munit:execution>'
    equal = '<munit:validation><munit-tools:assert-equals actual="{}" expected="{}"/></munit:validation>'
    found = suite_with(
        project,
        spy.format('<logger message="x"/>'),
        spy.format('<munit-tools:assert-equals actual="#[payload]" expected="x"/>'),
        spy.format('<flow-ref name="shared-check"/>'),
        equal.format("#[1]", "#[1]"),
        equal.format("#[payload]", "#[payload]"),
        equal.format("#[uuid()]", "#[uuid()]"),
        equal.format("#[payload.a]", "#[1]"),
    )
    assert found == ["a", "d", "e"]


def test_a_missing_property_is_named_with_a_log_pattern_that_holds_only_the_message(project, monkeypatch):
    """The log4j2-test.xml of the project prints %m%n: no time, thread or level."""
    log = re.sub(r"(?m)^\S+Z +(?:Embedded|ArtifactDeployer\S*) +ERROR +", "", fixture("munit375-property-default.log"))
    assert "Embedded ERROR" not in log
    fake_maven(monkeypatch, log, 1)
    [finding] = [f for f in run(project)["findings"] if f["severity"] == "error"]
    assert "Couldn't find configuration property value for key ${missing.property.key}" in finding["message"]
