import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import mule_validate
import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MAVEN_VERSION_OUTPUT = "Apache Maven 3.9.16 (abc)\nMaven home: /opt/maven\n"
# The smallest model the plugin could write: an application without global elements.
EMPTY_MODEL = 'JSON#1.0#UTF-8#\n{"artifactType": "APPLICATION", "topLevelComponentAsts": []}\n'


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "src" / "main" / "mule" / "sub").mkdir(parents=True)
    (root / "src" / "main" / "mule" / "app.xml").write_text("<mule/>\n", encoding="utf-8")
    (root / "src" / "main" / "mule" / "sub" / "nested.xml").write_text("<mule/>\n", encoding="utf-8")
    (root / "pom.xml").write_text(
        "<project><packaging>mule-application</packaging>"
        "<dependencies><dependency><artifactId>mule-http-connector</artifactId></dependency>"
        "</dependencies></project>\n",
        encoding="utf-8",
    )
    return root


def fake_maven(
    monkeypatch,
    build_output: str,
    exit_code: int,
    version_output: str = MAVEN_VERSION_OUTPUT,
    *,
    model: bool = True,
    model_text: str = EMPTY_MODEL,
) -> None:
    """Replace Maven; a successful build writes the application model, as the real plugin does."""

    def run(command, project, timeout):
        if command[-1] == "-v":
            return subprocess.CompletedProcess(command, 0, version_output, "")
        if "help:effective-pom" in command:
            return write_effective_pom(command, project)
        if model and exit_code == 0:
            model_file = project / mule_validate.MODEL_FILE
            model_file.parent.mkdir(parents=True, exist_ok=True)
            model_file.write_text(model_text, encoding="utf-8")
        return subprocess.CompletedProcess(command, exit_code, build_output, "")

    monkeypatch.setattr(mule_validate, "_run", run)


def write_effective_pom(command: list[str], project: Path) -> subprocess.CompletedProcess[str]:
    """Stand in for help:effective-pom: the test poms are already effective."""
    output = Path(next(arg for arg in command if arg.startswith("-Doutput=")).split("=", 1)[1])
    shutil.copy(project / "pom.xml", output)
    return subprocess.CompletedProcess(command, 0, "", "")


def fixture(name: str) -> str:
    return (FIXTURES / "maven" / f"{name}.log").read_text(encoding="utf-8")


def validate(project: Path) -> dict[str, Any]:
    return mule_validate.validate(project, ["mvn"], offline=False)


def test_clean_run_needs_the_process_classes_goal(project, monkeypatch):
    fake_maven(monkeypatch, fixture("clean"), 0)
    result = validate(project)
    assert result["status"] == "clean"
    assert result["complete"] is True
    assert result["findings"] == []
    assert result["maven"]["version"] == "3.9.16"


def test_goal_banner_of_older_maven_is_recognised(project, monkeypatch):
    old_banner = fixture("clean").replace("--- mule:", "--- mule-maven-plugin:")
    fake_maven(monkeypatch, old_banner, 0)
    assert validate(project)["status"] == "clean"


def test_success_without_the_goal_is_not_clean(project, monkeypatch):
    fake_maven(monkeypatch, fixture("no-goal"), 0)
    result = validate(project)
    assert result["status"] == "environment"
    assert "process-classes goal did not run" in result["findings"][0]["message"]


def test_schema_errors_have_file_line_and_column(project, monkeypatch):
    fake_maven(monkeypatch, fixture("schema-errors"), 1)
    result = validate(project)
    assert result["status"] == "errors"
    assert result["complete"] is False
    assert [(f["file"], f["line"], f["column"]) for f in result["findings"]] == [
        ("src/main/mule/app.xml", 19, 113),
        ("src/main/mule/app.xml", 19, 156),
        ("src/main/mule/app.xml", 19, 156),
    ]
    assert "Attribute 'paramName' is not allowed" in result["findings"][1]["message"]


def test_schema_errors_in_a_subfolder_resolve_to_the_file(project, monkeypatch):
    fake_maven(monkeypatch, fixture("schema-errors-subfolder"), 1)
    findings = validate(project)["findings"]
    assert {f["file"] for f in findings} == {"src/main/mule/sub/nested.xml"}


def test_semantic_errors_are_all_reported(project, monkeypatch):
    fake_maven(monkeypatch, fixture("semantic-errors"), 1)
    result = validate(project)
    assert result["status"] == "errors"
    assert result["complete"] is True
    assert [f["message"] for f in result["findings"]] == [
        "'flow-ref' is pointing to 'missing-flow' which does not exist",
        "Could not find error 'HTTP:NOT_EXISTING_TYPE'",
    ]
    assert all(f["file"] == "src/main/mule/app.xml" and f["line"] == 19 for f in result["findings"])


SCHEMA_HEADER = (
    '<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:os="http://www.mulesoft.org/schema/mule/os"\n'
    ' xsi:schemaLocation="http://www.mulesoft.org/schema/mule/core '
    "http://www.mulesoft.org/schema/mule/core/current/mule.xsd\n"
    " http://www.mulesoft.org/schema/mule/os http://www.mulesoft.org/schema/mule/os/current/mule-os.xsd\n"
    " http://www.mulesoft.org/schema/mule/documentation "
    'http://www.mulesoft.org/schema/mule/documentation/current/mule-documentation.xsd">\n</mule>\n'
)


def test_a_schema_without_its_dependency_is_located_and_explained(project, monkeypatch):
    (project / "src" / "main" / "mule" / "app.xml").write_text(SCHEMA_HEADER, encoding="utf-8")
    fake_maven(monkeypatch, fixture("unresolved-schema"), 1)
    result = validate(project)
    assert result["status"] == "errors"
    assert result["complete"] is False
    [finding] = result["findings"]
    assert (finding["file"], finding["line"]) == ("src/main/mule/app.xml", 3)
    assert "provides the namespace http://www.mulesoft.org/schema/mule/os" in finding["message"]


def test_a_load_error_is_located(project, monkeypatch):
    config = (
        '<mule xmlns="http://www.mulesoft.org/schema/mule/core">\n'
        '  <configuration-properties doc:name="Properties" file="config.yaml"/>\n</mule>\n'
    )
    (project / "src" / "main" / "mule" / "global-config.xml").write_text(config, encoding="utf-8")
    fake_maven(monkeypatch, fixture("load-error"), 1)
    result = validate(project)
    assert result["status"] == "errors"
    assert result["complete"] is False
    [finding] = result["findings"]
    assert (finding["file"], finding["line"]) == ("src/main/mule/global-config.xml", 2)
    assert 'The prefix "doc" for attribute "doc:name"' in finding["message"]
    assert "-> [Help" not in finding["message"]


def test_a_schema_load_error_is_reported_once(project, monkeypatch):
    (project / "src" / "main" / "mule" / "app.xml").write_text(SCHEMA_HEADER, encoding="utf-8")
    fake_maven(monkeypatch, fixture("unresolved-schema"), 1)
    assert len(validate(project)["findings"]) == 1


def test_a_doc_schema_location_is_explained(project, monkeypatch):
    (project / "src" / "main" / "mule" / "app.xml").write_text(SCHEMA_HEADER, encoding="utf-8")
    doc = "http://www.mulesoft.org/schema/mule/documentation/current/mule-documentation.xsd"
    output = fixture("unresolved-schema").replace("http://www.mulesoft.org/schema/mule/os/current/mule-os.xsd", doc)
    fake_maven(monkeypatch, output, 1)
    [finding] = validate(project)["findings"]
    assert finding["line"] == 4
    assert "the doc namespace has no schema" in finding["message"]
    assert "keep the xmlns:doc declaration" in finding["message"]


def error_enum_class(name: str, constants: list[str]) -> bytes:
    """A minimal class file: an enum that implements ErrorTypeDefinition, with one field per constant."""
    texts = [name, "java/lang/Enum", "org/mule/runtime/extension/api/error/ErrorTypeDefinition", "L;", *constants]
    pool = b""
    for text in texts:  # constant 1..n: UTF-8 entries
        pool += b"\x01" + struct.pack(">H", len(text)) + text.encode()
    for index in (1, 2, 3):  # constants n+1..n+3: classes for this, super and the interface
        pool += b"\x07" + struct.pack(">H", index)
    first_class = len(texts) + 1
    data = b"\xca\xfe\xba\xbe" + struct.pack(">HHH", 0, 61, len(texts) + 4) + pool
    data += struct.pack(">HHHHH", 0x4031, first_class, first_class + 1, 1, first_class + 2)
    data += struct.pack(">H", len(constants))
    for index in range(len(constants)):
        data += struct.pack(">HHHH", 0x4019, 5 + index, 4, 0)
    return data + struct.pack(">HH", 0, 0)


def test_an_unknown_error_type_lists_the_types_of_the_connector_jar(project, monkeypatch, tmp_path):
    repository = tmp_path / "repository"
    folder = repository / "org" / "mule" / "connectors" / "mule-http-connector" / "1.11.1"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / "mule-http-connector-1.11.1-mule-plugin.jar", "w") as jar:
        jar.writestr("org/x/HttpError.class", error_enum_class("org/x/HttpError", ["NOT_FOUND", "TIMEOUT"]))
        jar.writestr("org/x/Other.class", b"not a class")
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={repository}")
    (project / "pom.xml").write_text(
        "<project><packaging>mule-application</packaging><dependencies><dependency>"
        "<groupId>org.mule.connectors</groupId><artifactId>mule-http-connector</artifactId>"
        "<version>1.11.1</version><classifier>mule-plugin</classifier></dependency></dependencies></project>\n",
        encoding="utf-8",
    )
    output = fixture("semantic-errors").replace("HTTP:NOT_EXISTING_TYPE", "HTTP:NOTFOUND")
    fake_maven(monkeypatch, output, 1)
    message = validate(project)["findings"][1]["message"]
    assert message.startswith("Could not find error 'HTTP:NOTFOUND'. Did you mean HTTP:NOT_FOUND?")
    assert message.endswith("these HTTP types: NOT_FOUND, TIMEOUT.")


def test_an_unknown_error_type_without_a_local_jar_keeps_its_message(project, monkeypatch, tmp_path):
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={tmp_path / 'empty'}")
    fake_maven(monkeypatch, fixture("semantic-errors"), 1)
    assert validate(project)["findings"][1]["message"] == "Could not find error 'HTTP:NOT_EXISTING_TYPE'"


def test_a_shared_library_without_its_dependency_points_at_the_pom(project, monkeypatch):
    (project / "pom.xml").write_text(
        "<project><packaging>mule-application</packaging>\n<build><plugins><plugin>\n"
        "<configuration><sharedLibraries><sharedLibrary><groupId>com.h2database</groupId>"
        "<artifactId>h2</artifactId></sharedLibrary></sharedLibraries></configuration>\n"
        "</plugin></plugins></build></project>\n",
        encoding="utf-8",
    )
    output = (
        "[INFO] --- mule:4.3.0:process-classes (default-process-classes) @ orders-app ---\n[INFO] BUILD FAILURE\n"
        "[ERROR] Failed to execute goal org.mule.tools.maven:mule-maven-plugin:4.3.0:process-classes "
        "(default-process-classes) on project orders-app: process-classes exception: The mule application does not "
        "contain the following shared libraries: [h2:com.h2database] -> [Help 1]\n"
    )
    fake_maven(monkeypatch, output, 1)
    result = validate(project)
    assert result["status"] == "errors"
    assert result["complete"] is False
    [finding] = result["findings"]
    assert (finding["file"], finding["line"]) == ("pom.xml", 3)
    assert "[h2:com.h2database]" in finding["message"]


def test_unresolved_dependency_names_the_artifact_and_both_causes(project, monkeypatch):
    fake_maven(monkeypatch, fixture("missing-dependency"), 1)
    result = validate(project)
    assert result["status"] == "environment"
    assert result["complete"] is False
    message = result["findings"][0]["message"]
    assert "org.mule.connectors:mule-http-connector:jar:mule-plugin:1.99.0" in message
    assert "a version or name in pom.xml is wrong" in message
    assert "credentials" in message


def test_unauthorized_repository_is_an_environment_problem(project, monkeypatch):
    fake_maven(monkeypatch, fixture("unauthorized"), 1)
    result = validate(project)
    assert result["status"] == "environment"
    assert "(authentication)" in result["findings"][0]["message"]
    assert (
        "Repository 'anypoint-exchange-v2' (https://maven.anypoint.mulesoft.com/api/v2/maven) answered 401"
        in result["findings"][0]["message"]
    )
    assert "<id>anypoint-exchange-v2</id>" in result["findings"][0]["message"]


def test_maven_incompatibility_names_the_version(project, monkeypatch):
    fake_maven(monkeypatch, fixture("maven-incompatible"), 1, "Apache Maven 3.10.2 (x)\n")
    result = validate(project)
    assert result["status"] == "environment"
    assert "Maven 3.10.2 does not work with the Mule Maven plugin; use Maven 3.9.x" in result["findings"][0]["message"]


def test_unrecognised_failure_is_never_clean_or_complete(project, monkeypatch):
    fake_maven(monkeypatch, fixture("unknown-failure"), 1)
    result = validate(project)
    assert result["status"] == "errors"
    assert result["complete"] is False
    assert "Something unexpected happened" in result["findings"][0]["message"]


def test_model_checks_are_never_skipped_by_inherited_settings(project, monkeypatch):
    commands = []

    def run(command, project, timeout):
        commands.append(command)
        if "help:effective-pom" in command:
            return write_effective_pom(command, project)
        return subprocess.CompletedProcess(command, 0, MAVEN_VERSION_OUTPUT if command[-1] == "-v" else "", "")

    monkeypatch.setattr(mule_validate, "_run", run)
    validate(project)
    assert "-DskipAST=false" in commands[-1]
    assert "-Dorg.slf4j.simpleLogger.showDateTime=false" in commands[-1]
    assert "-DskipASTValidation=false" in commands[-1]
    assert "-DskipValidation=false" in commands[-1]


def test_application_without_a_model_is_partial(project, monkeypatch):
    fake_maven(monkeypatch, fixture("no-model"), 0)
    result = validate(project)
    assert result["status"] == "partial"
    assert result["complete"] is False
    assert "error types and flow-ref targets were not checked" in result["findings"][-1]["message"]


def test_success_without_a_model_is_partial(project, monkeypatch):
    fake_maven(monkeypatch, fixture("clean"), 0, model=False)
    result = validate(project)
    assert result["status"] == "partial"
    assert result["complete"] is False
    assert "did not build the application model" in result["findings"][-1]["message"]


def test_a_model_from_an_earlier_run_does_not_count(project, monkeypatch):
    stale = project / mule_validate.MODEL_FILE
    stale.parent.mkdir(parents=True)
    stale.write_text(EMPTY_MODEL, encoding="utf-8")
    old = stale.stat().st_mtime - 3600
    os.utime(stale, (old, old))
    fake_maven(monkeypatch, fixture("clean"), 0, model=False)
    assert validate(project)["status"] == "partial"


MULE_PLUGIN = "<artifactId>mule-maven-plugin</artifactId>"
CLASSIFIER = "<configuration><classifier>mule-plugin</classifier></configuration>"


def execution(goal: str) -> str:
    return f"<executions><execution><goals><goal>{goal}</goal></goals>{CLASSIFIER}</execution></executions>"


@pytest.mark.parametrize(
    "pom",
    [
        pytest.param("<project><packaging>mule-plugin</packaging></project>", id="packaging"),
        pytest.param(
            f'<project xmlns="http://maven.apache.org/POM/4.0.0"><packaging>mule-application</packaging><build>'
            f"<plugins><plugin>{MULE_PLUGIN}{CLASSIFIER}</plugin></plugins></build></project>",
            id="plugin classifier",
        ),
        pytest.param(
            f"<project><build><plugins><plugin>{MULE_PLUGIN}{execution('process-classes')}</plugin></plugins>"
            "</build></project>",
            id="process-classes execution classifier",
        ),
    ],
)
def test_mule_plugin_projects_are_refused(project, monkeypatch, pom):
    (project / "pom.xml").write_text(pom + "\n", encoding="utf-8")
    fake_maven(monkeypatch, fixture("clean"), 0)
    with pytest.raises(mule_validate.MavenEnvironmentError, match="validates Mule applications"):
        validate(project)


def test_any_process_classes_execution_with_the_classifier_is_refused(project, monkeypatch):
    early = (
        "<execution><id>early-model</id><phase>initialize</phase><goals><goal>process-classes</goal></goals>"
        f"{CLASSIFIER}</execution>"
    )
    default = "<execution><id>default-process-classes</id><goals><goal>process-classes</goal></goals></execution>"
    (project / "pom.xml").write_text(
        f"<project><build><plugins><plugin>{MULE_PLUGIN}<executions>{default}{early}</executions></plugin>"
        "</plugins></build></project>\n",
        encoding="utf-8",
    )
    fake_maven(monkeypatch, fixture("clean"), 0)
    with pytest.raises(mule_validate.MavenEnvironmentError, match="validates Mule applications"):
        validate(project)


def test_the_effective_pom_uses_the_same_forced_properties(project, monkeypatch):
    commands = []

    def run(command, project, timeout):
        commands.append(command)
        if "help:effective-pom" in command:
            return write_effective_pom(command, project)
        return subprocess.CompletedProcess(command, 0, MAVEN_VERSION_OUTPUT if command[-1] == "-v" else "", "")

    monkeypatch.setattr(mule_validate, "_run", run)
    validate(project)
    effective = next(command for command in commands if "help:effective-pom" in command)
    assert set(mule_validate.FORCED_PROPERTIES) <= set(effective)


def test_an_effective_pom_timeout_does_not_stop_the_check(project, monkeypatch):
    def run(command, project, timeout):
        if command[-1] == "-v":
            return subprocess.CompletedProcess(command, 0, MAVEN_VERSION_OUTPUT, "")
        if "help:effective-pom" in command:
            raise mule_validate.MavenEnvironmentError("did not finish within 900 seconds")
        model = project / mule_validate.MODEL_FILE
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_text(EMPTY_MODEL, encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, fixture("clean"), "")

    monkeypatch.setattr(mule_validate, "_run", run)
    result = validate(project)
    assert result["status"] == "clean"
    assert result["complete"] is False


def test_a_classifier_for_packaging_only_does_not_count(project, monkeypatch):
    (project / "pom.xml").write_text(
        f"<project><build><plugins><plugin>{MULE_PLUGIN}{execution('package')}</plugin></plugins></build></project>\n",
        encoding="utf-8",
    )
    fake_maven(monkeypatch, fixture("clean"), 0)
    assert validate(project)["status"] == "clean"


def test_an_unreadable_effective_pom_makes_the_result_incomplete(project, monkeypatch):
    def run(command, project, timeout):
        if command[-1] == "-v":
            return subprocess.CompletedProcess(command, 0, MAVEN_VERSION_OUTPUT, "")
        if "help:effective-pom" in command:
            return subprocess.CompletedProcess(command, 1, "[ERROR] No plugin found for prefix 'help'", "")
        model = project / mule_validate.MODEL_FILE
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_text(EMPTY_MODEL, encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, fixture("clean"), "")

    monkeypatch.setattr(mule_validate, "_run", run)
    result = validate(project)
    assert result["status"] == "clean"
    assert result["complete"] is False
    assert "effective pom could not be read" in result["findings"][-1]["message"]


def test_a_failed_effective_pom_is_read_again_offline(project, monkeypatch):
    effective = []

    def run(command, project, timeout):
        if command[-1] == "-v":
            return subprocess.CompletedProcess(command, 0, MAVEN_VERSION_OUTPUT, "")
        if "help:effective-pom" in command:
            effective.append(command)
            if "-o" not in command:
                refused = "[ERROR] resolver-status.properties: Operation not permitted"
                return subprocess.CompletedProcess(command, 1, refused, "")
            return write_effective_pom(command, project)
        model = project / mule_validate.MODEL_FILE
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_text(EMPTY_MODEL, encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, fixture("clean"), "")

    monkeypatch.setattr(mule_validate, "_run", run)
    result = validate(project)
    assert result["status"] == "clean"
    assert result["complete"] is True
    assert ["-o" in command for command in effective] == [False, True]
    build = result["maven"]["command"].split()
    assert "-o" not in build


def test_an_effective_pom_timeout_is_not_tried_again(project, monkeypatch):
    effective = []

    def run(command, project, timeout):
        if command[-1] == "-v":
            return subprocess.CompletedProcess(command, 0, MAVEN_VERSION_OUTPUT, "")
        if "help:effective-pom" in command:
            effective.append(command)
            raise mule_validate.MavenEnvironmentError("did not finish within 900 seconds")
        model = project / mule_validate.MODEL_FILE
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_text(EMPTY_MODEL, encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, fixture("clean"), "")

    monkeypatch.setattr(mule_validate, "_run", run)
    assert validate(project)["complete"] is False
    assert len(effective) == 1


def test_an_offline_run_reads_the_effective_pom_once(project, monkeypatch):
    effective = []

    def run(command, project, timeout):
        if command[-1] == "-v":
            return subprocess.CompletedProcess(command, 0, MAVEN_VERSION_OUTPUT, "")
        if "help:effective-pom" in command:
            effective.append(command)
            return subprocess.CompletedProcess(command, 1, "[ERROR] No plugin found for prefix 'help'", "")
        model = project / mule_validate.MODEL_FILE
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_text(EMPTY_MODEL, encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, fixture("clean"), "")

    monkeypatch.setattr(mule_validate, "_run", run)
    assert mule_validate.validate(project, ["mvn"], offline=True)["complete"] is False
    assert len(effective) == 1


def test_a_dependency_classifier_is_not_a_plugin_project(project, monkeypatch):
    (project / "pom.xml").write_text(
        "<project><packaging>mule-application</packaging><dependencies><dependency>"
        "<classifier>mule-plugin</classifier></dependency></dependencies></project>\n",
        encoding="utf-8",
    )
    fake_maven(monkeypatch, fixture("clean"), 0)
    assert validate(project)["status"] == "clean"


def test_packaging_resolved_to_mule_plugin_is_refused(project, monkeypatch):
    banner = "[INFO] -----------------------------[ mule-plugin ]------------------------------\n"
    fake_maven(monkeypatch, banner + fixture("clean"), 0)
    result = validate(project)
    assert result["status"] == "environment"
    assert result["complete"] is False
    assert "resolved the packaging to 'mule-plugin'" in result["findings"][-1]["message"]


def test_a_model_in_a_renamed_build_directory_counts(project, monkeypatch):
    def run(command, project, timeout):
        if command[-1] == "-v":
            return subprocess.CompletedProcess(command, 0, MAVEN_VERSION_OUTPUT, "")
        if "help:effective-pom" in command:
            return write_effective_pom(command, project)
        model = project / "build" / "META-INF" / "mule-artifact" / "artifact.ast"
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_text(EMPTY_MODEL, encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, fixture("clean"), "")

    monkeypatch.setattr(mule_validate, "_run", run)
    assert validate(project)["status"] == "clean"


def test_located_warnings_are_warnings(project, monkeypatch):
    fake_maven(monkeypatch, fixture("no-model"), 0)
    warnings = [f for f in validate(project)["findings"] if f["line"] == 9]
    assert warnings == [
        {
            "check": "mule-validate",
            "severity": "warning",
            "message": "Connection is not secure. Should use `HTTPS`",
            "file": "src/main/mule/app.xml",
            "line": 9,
            "column": None,
        }
    ]


def test_java_compile_error_is_an_application_error(project, monkeypatch):
    fake_maven(monkeypatch, fixture("java-compile-error"), 1)
    result = validate(project)
    assert result["status"] == "errors"
    assert "cannot find symbol" in result["findings"][0]["message"]


def test_a_blocked_local_repository_is_an_environment_problem(project, monkeypatch):
    fake_maven(monkeypatch, fixture("local-repository-blocked"), 1)
    result = validate(project)
    assert result["status"] == "environment"
    assert "may not write to the local Maven repository" in result["findings"][0]["message"]


def test_a_blocked_marker_names_the_repository_that_the_project_does_not_declare(project, monkeypatch, tmp_path):
    folder = tmp_path / "azure"
    folder.mkdir()
    name = "mule4-azure-key-vault-properties-provider-2.2.4.pom"
    (folder / "_remote.repositories").write_text(f"{name}>exchange-v2=\n", encoding="utf-8")
    log = re.sub(r"/home/user/\S*/2\.2\.4", lambda _: str(folder), fixture("local-repository-undeclared"))
    fake_maven(monkeypatch, log, 1)
    result = validate(project)
    assert result["status"] == "environment"
    message = result["findings"][0]["message"]
    assert f"has {name}, downloaded through the repository 'exchange-v2'" in message
    assert "Keep the version" in message


def test_a_warning_about_the_local_repository_does_not_hide_the_real_error(project, monkeypatch):
    blocked = fixture("local-repository-blocked").split("[INFO] BUILD FAILURE")[0]
    fake_maven(monkeypatch, blocked + fixture("java-compile-error"), 1)
    assert validate(project)["status"] == "errors"


def test_broken_java_home_is_an_environment_problem(project, monkeypatch):
    fake_maven(monkeypatch, fixture("java-home"), 1, version_output=fixture("java-home"))
    result = validate(project)
    assert result["status"] == "environment"
    message = result["findings"][0]["message"]
    assert "(java)" in message
    assert "JAVA_HOME environment variable is not defined correctly" in message


def test_unsupported_java_version_is_an_environment_problem(project, monkeypatch):
    fake_maven(monkeypatch, fixture("java-version"), 1)
    result = validate(project)
    assert result["status"] == "environment"
    assert "(java)" in result["findings"][0]["message"]


def test_a_java_version_the_plugin_does_not_know_points_to_pom(project, monkeypatch):
    fake_maven(monkeypatch, fixture("java-enum-unknown"), 1)
    result = validate(project)
    assert result["status"] == "errors"
    [finding] = result["findings"]
    assert finding["file"] == "pom.xml"
    assert "declares JAVA_21, which mule-maven-plugin 4.3.0 does not know" in finding["message"]
    assert "not the installed JDK" in finding["message"]


def test_a_newer_java_version_of_a_module_is_named_too(project, monkeypatch):
    fake_maven(monkeypatch, fixture("java-enum-unknown").replace("JAVA_21", "JAVA_25"), 1)
    assert "declares JAVA_25" in validate(project)["findings"][0]["message"]


def test_the_plugin_version_is_read_after_a_packaging_qualifier(project, monkeypatch):
    output = "[INFO] org.mule.tools.maven:mule-maven-plugin:jar:4.3.0:compile\n" + fixture("java-enum-unknown")
    fake_maven(monkeypatch, output, 1)
    message = validate(project)["findings"][0]["message"]
    assert "which mule-maven-plugin 4.3.0 does not know" in message
    assert "raise mule-maven-plugin" in message
    assert "propose it to the user first" in message


def test_a_java_version_without_a_plugin_goal_still_points_to_pom(project, monkeypatch):
    output = "[ERROR] Failed: java.lang.EnumConstantNotPresentException: org.mule.sdk.api.meta.JavaVersion.JAVA_21\n"
    fake_maven(monkeypatch, output, 1)
    [finding] = validate(project)["findings"]
    assert finding["file"] == "pom.xml"
    assert "which the mule-maven-plugin version in pom.xml does not know" in finding["message"]


def test_a_module_without_support_for_the_runtime_java_points_to_pom(project, monkeypatch):
    fake_maven(monkeypatch, fixture("extension-java-unsupported"), 1)
    result = validate(project)
    assert result["status"] == "errors"
    [finding] = result["findings"]
    assert finding["file"] == "pom.xml"
    assert "The 'JSON' connector or module in pom.xml supports Java 1.8, 11, not Java 17" in finding["message"]
    assert "not the installed JDK" in finding["message"]


def test_a_jdk_that_is_too_new_for_a_module_is_a_problem_of_the_machine(project, monkeypatch):
    output = fixture("extension-java-unsupported")
    assert "does not support Java 17. Supported versions are: [1.8, 11]" in output
    output = output.replace("support Java 17", "support Java 21").replace("[1.8, 11]", "[1.8, 11, 17]")
    fake_maven(monkeypatch, output, 1)
    result = validate(project)
    assert result["status"] == "environment"
    [finding] = result["findings"]
    assert finding["file"] is None
    assert "Set JAVA_HOME to a JDK 17" in finding["message"]


def test_a_java_version_the_plugin_does_not_know_wins_over_an_offline_text(project, monkeypatch):
    offline = "[ERROR] Cannot access central (https://repo.maven.apache.org/maven2/) in offline mode\n"
    fake_maven(monkeypatch, offline + fixture("java-enum-unknown"), 1)
    result = validate(project)
    assert result["status"] == "errors"
    assert "JAVA_21" in result["findings"][0]["message"]


def write_flows(project: Path, text: str) -> None:
    (project / "src" / "main" / "mule" / "sub" / "nested.xml").write_text(text, encoding="utf-8")


def test_a_placeholder_in_max_concurrency_is_located(project, monkeypatch):
    write_flows(project, '<mule>\n  <flow name="f" maxConcurrency="${flow.max}">\n  </flow>\n</mule>\n')
    fake_maven(monkeypatch, fixture("number-cast"), 1)
    result = validate(project)
    assert result["status"] == "errors"
    [finding] = result["findings"]
    assert (finding["file"], finding["line"]) == ("src/main/mule/sub/nested.xml", 2)
    assert 'maxConcurrency="${flow.max}" is not a number' in finding["message"]
    assert "mule-maven-plugin 4.3.0 failed the build" in finding["message"]
    assert "Fix: write a number" in finding["message"]
    assert "propose it to the user first" in finding["message"]


def test_an_expression_in_max_concurrency_is_named_before_placeholders(project, monkeypatch):
    write_flows(
        project,
        '<mule>\n  <flow name="f" maxConcurrency="${flow.max}">\n'
        '    <parallel-foreach collection="#[payload]" maxConcurrency="#[vars.max]"/>\n  </flow>\n</mule>\n',
    )
    fake_maven(monkeypatch, fixture("number-cast-ast"), 1)
    [finding] = validate(project)["findings"]
    assert (finding["file"], finding["line"]) == ("src/main/mule/sub/nested.xml", 3)
    assert "mule-maven-plugin 4.10.3 failed the build" in finding["message"]


def test_a_number_cast_without_a_text_max_concurrency_names_no_file(project, monkeypatch):
    write_flows(project, '<mule>\n  <flow name="f" maxConcurrency="2"/>\n</mule>\n')
    fake_maven(monkeypatch, fixture("number-cast"), 1)
    [finding] = validate(project)["findings"]
    assert finding["file"] is None
    assert "Maven does not name the file" in finding["message"]


def test_another_type_incompatibility_is_not_called_a_number_cast(project, monkeypatch):
    output = fixture("number-cast").replace("class java.lang.Number", "class java.lang.Integer")
    fake_maven(monkeypatch, output, 1)
    [finding] = validate(project)["findings"]
    assert finding["message"].startswith("Maven failed without a recognised error")


def test_environment_errors_from_the_command_line_are_capped(tmp_path, capsys):
    (tmp_path / "pom.xml").write_text("<project><packaging>mule-application</packaging></project>\n", encoding="utf-8")
    long_path = "/" + "/".join("d" * 120 for _ in range(10)) + "/mvn"
    assert mule_validate.main(["--project", str(tmp_path), "--maven", long_path]) == 3
    message = json.loads(capsys.readouterr().out)["findings"][0]["message"]
    assert message.startswith("cannot start")
    assert len(message) == mule_validate.MESSAGE_LIMIT


def test_sax_text_in_a_warning_is_not_an_error(project, monkeypatch):
    warning = "[WARNING] org.xml.sax.SAXParseException; lineNumber: 1; columnNumber: 1; handled elsewhere\n"
    fake_maven(monkeypatch, fixture("clean") + warning, 0)
    assert validate(project)["status"] == "clean"


def test_a_file_outside_the_project_keeps_its_path(project, tmp_path, monkeypatch):
    outside = tmp_path / "shared.xml"
    outside.write_text("<mule/>\n", encoding="utf-8")
    output = (
        f"[ERROR] Failed: There was '1' error while parsing the given file '{outside}'.\n"
        "[ERROR] org.xml.sax.SAXParseException; lineNumber: 2; columnNumber: 3; bad element\n"
    )
    fake_maven(monkeypatch, output, 1)
    finding = validate(project)["findings"][0]
    assert (finding["file"], finding["line"]) == (str(outside), 2)


def test_a_maven_file_that_cannot_run_is_an_environment_problem(project, tmp_path):
    script = tmp_path / "mvn-not-executable"
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    script.chmod(0o644)
    with pytest.raises(mule_validate.MavenEnvironmentError, match="cannot start"):
        mule_validate.validate(project, [str(script)], offline=False)


def test_failure_with_empty_output_is_never_clean(project, monkeypatch):
    fake_maven(monkeypatch, "", 1)
    assert validate(project)["status"] == "errors"


def test_unreadable_version_does_not_stop_the_check(project, monkeypatch):
    fake_maven(monkeypatch, fixture("clean"), 0, "something else\n")
    result = validate(project)
    assert result["status"] == "clean"
    assert result["maven"]["version"] is None


def test_long_messages_are_capped(project, monkeypatch):
    long_line = "[ERROR] org.xml.sax.SAXParseException; lineNumber: 1; columnNumber: 1; " + "x" * 5000
    fake_maven(monkeypatch, long_line, 1)
    message = validate(project)["findings"][0]["message"]
    assert len(message) == mule_validate.MESSAGE_LIMIT
    assert message.endswith("...")


def test_select_maven_prefers_the_wrapper(project):
    wrapper = project / "mvnw"
    wrapper.write_text("#!/bin/sh\n", encoding="utf-8")
    wrapper.chmod(0o755)
    assert mule_validate.select_maven(project, None) == [str(wrapper.resolve())]


def test_select_maven_resolves_a_relative_path_from_the_caller(project, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert mule_validate.select_maven(project, "tools/mvn") == [str((tmp_path / "tools" / "mvn").resolve())]
    assert mule_validate.select_maven(project, "mvn") == ["mvn"]


def test_select_maven_without_maven_is_an_environment_problem(project, tmp_path, monkeypatch):
    monkeypatch.setattr(mule_validate, "MAVEN_SEARCH", [tmp_path / "none"])
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(mule_validate.MavenEnvironmentError, match="Maven was not found"):
        mule_validate.select_maven(project, None)


def _maven_home(root: Path, relative: str) -> str:
    command = root / relative / "bin" / "mvn"
    command.parent.mkdir(parents=True)
    command.write_text("#!/bin/sh\n", encoding="utf-8")
    command.chmod(0o755)
    return str(command)


@pytest.fixture
def installed(tmp_path, monkeypatch):
    dists, sdkman = tmp_path / "dists", tmp_path / "sdkman"
    monkeypatch.setattr(mule_validate, "MAVEN_SEARCH", [dists, sdkman])
    _maven_home(dists, "apache-maven-3.9.8-bin/abc/apache-maven-3.9.8")
    newest = _maven_home(dists, "apache-maven-3.9.16/def")  # 3.9.16 is newer than 3.9.8, not older
    _maven_home(sdkman, "3.9.12")
    (dists / "apache-maven-3.9.20-bin" / "ghi").mkdir(parents=True)  # only the zip, not unpacked
    return newest


def _path_maven(monkeypatch, version: str) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/mvn")
    monkeypatch.setattr(
        mule_validate,
        "_run",
        lambda command, project, timeout: subprocess.CompletedProcess(command, 0, f"Apache Maven {version} (x)\n", ""),
    )


@pytest.mark.parametrize("version", ["3.10.2", "4.0.0"])  # 4.0.0: a selection rule, not a measured failure
def test_select_maven_replaces_a_newer_maven_on_path_with_an_installed_3_9(project, installed, monkeypatch, version):
    _path_maven(monkeypatch, version)
    assert mule_validate.select_maven(project, None) == [installed]


@pytest.mark.parametrize("version", ["3.9.16", "3.8.8"])
def test_select_maven_keeps_maven_before_3_10_on_path(project, installed, monkeypatch, version):
    _path_maven(monkeypatch, version)
    assert mule_validate.select_maven(project, None) == ["/usr/local/bin/mvn"]


def test_select_maven_uses_an_installed_3_9_without_maven_on_path(project, installed, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert mule_validate.select_maven(project, None) == [installed]


def test_select_maven_keeps_maven_3_10_on_path_when_no_3_9_is_installed(project, tmp_path, monkeypatch):
    monkeypatch.setattr(mule_validate, "MAVEN_SEARCH", [tmp_path / "none"])
    _path_maven(monkeypatch, "3.10.2")
    assert mule_validate.select_maven(project, None) == ["/usr/local/bin/mvn"]


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions as a normal user")
def test_select_maven_skips_an_install_it_cannot_read(project, installed, tmp_path, monkeypatch):
    locked = tmp_path / "sdkman" / "3.9.99"
    locked.mkdir(mode=0o000)
    try:
        monkeypatch.setattr(shutil, "which", lambda name: None)
        assert mule_validate.select_maven(project, None) == [installed]
    finally:
        locked.chmod(0o755)


def test_select_maven_prefers_the_wrapper_and_the_option_to_an_installed_3_9(project, installed, monkeypatch):
    _path_maven(monkeypatch, "3.10.2")
    assert mule_validate.select_maven(project, "/opt/mvn") == [str(Path("/opt/mvn").resolve())]
    wrapper = project / "mvnw"
    wrapper.write_text("#!/bin/sh\n", encoding="utf-8")
    wrapper.chmod(0o755)
    assert mule_validate.select_maven(project, None) == [str(wrapper.resolve())]


def test_cli_reports_a_missing_pom_as_usage_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as info:
        mule_validate.main(["--project", str(tmp_path)])
    assert info.value.code == 2
    assert "no pom.xml" in capsys.readouterr().err


def references_model() -> str:
    return (FIXTURES / "ast" / "references.ast").read_text(encoding="utf-8")


def test_a_literal_config_ref_without_a_global_element_is_an_error(project, monkeypatch):
    fake_maven(monkeypatch, fixture("clean"), 0, model_text=references_model())
    result = validate(project)
    assert result["status"] == "errors"
    assert result["complete"] is True
    assert result["findings"] == [
        {
            "check": "mule-validate",
            "severity": "error",
            "message": "config-ref 'missing-config' does not name a global element; global elements in the same "
            "namespace: imported-config, listener-config, request-config",
            "file": "src/main/mule/sub/nested.xml",
            "line": 12,
            "column": None,
        }
    ]
    assert mule_validate.EXIT_CODES[result["status"]] == 1


def test_config_ref_check_skips_properties_expressions_and_implicit_defaults(project):
    model = project / mule_validate.MODEL_FILE
    model.parent.mkdir(parents=True)
    text = references_model().replace('"missing-config"', '"#[vars.configName]"')
    model.write_text(text, encoding="utf-8")
    assert mule_validate.check_config_refs(model, project) == []


def test_config_ref_check_finds_references_in_imported_files(project):
    model = project / mule_validate.MODEL_FILE
    model.parent.mkdir(parents=True)
    tree = json.loads(references_model().split("\n", 1)[1])
    library = tree["topLevelComponentAsts"][2]
    library["directChildren"] = [
        {
            "identifier": {"namespaceUri": "http://www.mulesoft.org/schema/mule/http"},
            "parameters": [
                {
                    "modelName": "config-ref",
                    "unresolvedValue": "absent",
                    "value": {"aString": "absent"},
                    "metadata": {"fileName": "lib.xml", "startLine": 5, "importLocationChain": ["lib.xml"]},
                }
            ],
        }
    ]
    model.write_text("JSON#1.0#UTF-8#\n" + json.dumps(tree), encoding="utf-8")
    messages = [
        (finding.file, finding.line, finding.message)
        for finding in mule_validate.check_config_refs(model, project) or []
    ]
    assert [(file, line) for file, line, _ in messages] == [("lib.xml", 5), ("src/main/mule/sub/nested.xml", 12)]
    assert messages[0][2].startswith("config-ref 'absent' does not name a global element")


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("{}", id="no header"),
        pytest.param("JSON#2.0#UTF-8#\n{}", id="other format"),
        pytest.param('JSON#1.0#UTF-8#\n{"artifactType": "DOMAIN", "topLevelComponentAsts": []}', id="domain"),
        pytest.param('JSON#1.0#UTF-8#\n{"artifactType": "APPLICATION"}', id="no components"),
        pytest.param("JSON#1.0#UTF-8#\n{not json", id="broken json"),
    ],
)
def test_an_unreadable_model_leaves_the_result_incomplete(project, monkeypatch, text):
    fake_maven(monkeypatch, fixture("clean"), 0, model_text=text)
    result = validate(project)
    assert result["status"] == "clean"
    assert result["complete"] is False
    assert "config-ref targets were not checked" in result["findings"][-1]["message"]


def test_a_plugin_project_is_not_checked_for_config_refs(project, monkeypatch):
    banner = "[INFO] -----------------------------[ mule-plugin ]------------------------------\n"
    fake_maven(monkeypatch, banner + fixture("clean"), 0, model_text=references_model())
    result = validate(project)
    assert result["status"] == "environment"
    assert not any("config-ref" in finding["message"] for finding in result["findings"])


def test_no_config_ref_check_without_the_effective_pom(project, monkeypatch):
    def run(command, project, timeout):
        if command[-1] == "-v":
            return subprocess.CompletedProcess(command, 0, MAVEN_VERSION_OUTPUT, "")
        if "help:effective-pom" in command:
            return subprocess.CompletedProcess(command, 1, "[ERROR] No plugin found for prefix 'help'", "")
        model = project / mule_validate.MODEL_FILE
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_text(references_model(), encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, fixture("clean"), "")

    monkeypatch.setattr(mule_validate, "_run", run)
    result = validate(project)
    assert result["status"] == "clean"
    assert result["complete"] is False
    assert not any("config-ref" in finding["message"] for finding in result["findings"])


def test_a_failed_build_does_not_read_an_old_model(project, monkeypatch):
    model = project / mule_validate.MODEL_FILE
    model.parent.mkdir(parents=True)
    model.write_text(references_model(), encoding="utf-8")
    fake_maven(monkeypatch, fixture("semantic-errors"), 1)
    result = validate(project)
    assert not any("config-ref" in finding["message"] for finding in result["findings"])


@pytest.mark.skipif(
    os.environ.get("MULESOFT_SKILLS_MAVEN_TESTS") != "1",
    reason="needs Maven 3.9 and the MuleSoft repositories; set MULESOFT_SKILLS_MAVEN_TESTS=1",
)
@pytest.mark.parametrize(
    ("change", "status"),
    [
        pytest.param(None, "clean", id="valid app"),
        pytest.param(('<flow-ref name="logic"/>', '<flow-ref name="missing-flow"/>'), "errors", id="missing flow-ref"),
        pytest.param(
            ('config-ref="listener-config"', 'config-ref="missing-config"'), "errors", id="missing config-ref"
        ),
        pytest.param(
            ('<sub-flow name="logic">', '<sub-flow name="logic"><set-payload value="1" invented="yes"/>'),
            "errors",
            id="attribute not in the schema",
        ),
    ],
)
def test_real_maven_run(tmp_path, change, status):
    app = tmp_path / "app"
    shutil.copytree(FIXTURES / "apps" / "minimal", app)
    if change:
        config = app / "src" / "main" / "mule" / "app.xml"
        config.write_text(config.read_text(encoding="utf-8").replace(*change), encoding="utf-8")
    maven = os.environ.get("MULESOFT_SKILLS_MAVEN")
    result = mule_validate.validate(app, mule_validate.select_maven(app, maven), offline=False)
    assert result["status"] == status, result
    if status == "clean":
        assert result["complete"] is True, result
    if change and "missing-" in change[1]:
        name = change[1].split('"')[1]
        assert any(name in finding["message"] for finding in result["findings"]), result


OFFLINE_MISSING = (
    "[ERROR] Failed to execute goal on project demo-app: Could not resolve dependencies for project "
    "com.example:demo-app:mule-application:1.0.0-SNAPSHOT\n"
    "[ERROR] dependency: org.mule.modules:mule-json-module:jar:mule-plugin:2.5.3 (compile)\n"
    "[ERROR] \tCannot access mulesoft-releases (https://repository.mulesoft.org/releases/) in offline mode and "
    "the artifact org.mule.modules:mule-json-module:jar:mule-plugin:2.5.3 has not been downloaded from it before.\n"
)


def test_offline_names_the_versions_in_the_local_repository(tmp_path, monkeypatch):
    module = tmp_path / "org" / "mule" / "modules" / "mule-json-module"
    for version in ("2.4.2", "2.5.11", "2.5.4"):
        (module / version).mkdir(parents=True)
        (module / version / f"mule-json-module-{version}-mule-plugin.jar").write_bytes(b"")
    (module / "2.5.3").mkdir()
    (module / "2.5.3" / "mule-json-module-2.5.3-mule-plugin.jar.lastUpdated").write_text("failed")
    (module / "2.6.0").mkdir()  # the pom and a jar without the classifier: not the artifact Maven needs
    (module / "2.6.0" / "mule-json-module-2.6.0.pom").write_text("<project/>")
    (module / "2.6.0" / "mule-json-module-2.6.0.jar").write_bytes(b"")
    monkeypatch.setattr(mule_validate, "local_repository", lambda *_: tmp_path)
    kind, [finding] = mule_validate.classify_failure(OFFLINE_MISSING, "3.9.16")
    assert kind == "environment"
    hint = "The local repository has org.mule.modules:mule-json-module in versions 2.5.11, 2.5.4, 2.4.2, not 2.5.3"
    assert hint in finding.message
    assert finding.message.index(hint) < finding.message.index("Maven said:")


def test_offline_with_no_local_version_says_to_check_the_coordinates(tmp_path, monkeypatch):
    monkeypatch.setattr(mule_validate, "local_repository", lambda *_: tmp_path)
    _, [finding] = mule_validate.classify_failure(OFFLINE_MISSING, "3.9.16")
    assert "has no version of org.mule.modules:mule-json-module; check its group and name" in finding.message


def test_offline_with_the_artifact_in_another_group_names_that_group(tmp_path, monkeypatch):
    folder = tmp_path / "com" / "mulesoft" / "modules" / "mule-json-module" / "2.5.4"
    folder.mkdir(parents=True)
    (folder / "mule-json-module-2.5.4-mule-plugin.jar").write_bytes(b"")
    monkeypatch.setattr(mule_validate, "local_repository", lambda *_: tmp_path)
    _, [finding] = mule_validate.classify_failure(OFFLINE_MISSING, "3.9.16")
    assert (
        "has no version of org.mule.modules:mule-json-module, but it has com.mulesoft.modules:mule-json-module in "
        "versions 2.5.4: the group is probably wrong, use that group." in finding.message
    )


def test_offline_with_the_wanted_version_names_the_recorded_repository(tmp_path, monkeypatch):
    folder = tmp_path / "org" / "mule" / "modules" / "mule-json-module" / "2.5.3"
    folder.mkdir(parents=True)
    (folder / "mule-json-module-2.5.3-mule-plugin.jar").write_bytes(b"")
    (folder / "_remote.repositories").write_text(
        "#NOTE: This is a Maven Resolver internal implementation file\n"
        "mule-json-module-2.5.3.pom>anypoint-exchange-v2=\n"
        "mule-json-module-2.5.3-mule-plugin.jar>anypoint-exchange-v2=\n"
    )
    monkeypatch.setattr(mule_validate, "local_repository", lambda *_: tmp_path)
    _, [finding] = mule_validate.classify_failure(OFFLINE_MISSING, "3.9.16")
    assert (
        "The local repository has org.mule.modules:mule-json-module:2.5.3, downloaded through the repository "
        "'anypoint-exchange-v2'. Offline Maven uses it only when pom.xml or settings.xml declares a repository "
        "with that id"
    ) in finding.message
    assert "use one of them" not in finding.message


def test_a_release_sorts_after_its_snapshot():
    versions = ["2.5.4-SNAPSHOT", "2.5.11", "2.5.4", "2.10.0-rc1"]
    assert sorted(versions, key=mule_validate._version_key, reverse=True) == [
        "2.10.0-rc1",
        "2.5.11",
        "2.5.4",
        "2.5.4-SNAPSHOT",
    ]


def test_a_placeholder_is_not_blamed_on_a_plugin_where_placeholders_built(project, monkeypatch):
    write_flows(project, '<mule>\n  <flow name="f" maxConcurrency="${flow.max}"/>\n</mule>\n')
    fake_maven(monkeypatch, fixture("number-cast-ast"), 1)
    [finding] = validate(project)["findings"]
    assert finding["file"] is None
    assert "a placeholder in maxConcurrency built with 4.5.3, 4.6.1 and 4.10.3" in finding["message"]


def test_a_commented_max_concurrency_is_skipped_and_single_quotes_are_read(project, monkeypatch):
    write_flows(
        project,
        '<mule>\n  <!-- <flow name="old" maxConcurrency="#[1]"/> -->\n'
        "  <flow name=\"f\" maxConcurrency='#[vars.n]'/>\n</mule>\n",
    )
    fake_maven(monkeypatch, fixture("number-cast-ast"), 1)
    [finding] = validate(project)["findings"]
    assert (finding["file"], finding["line"]) == ("src/main/mule/sub/nested.xml", 3)
    assert 'maxConcurrency="#[vars.n]"' in finding["message"]


def test_both_text_forms_are_named_on_plugin_430(project, monkeypatch):
    write_flows(
        project,
        '<mule>\n  <flow name="f" maxConcurrency="${flow.max}">\n'
        '    <parallel-foreach collection="#[payload]" maxConcurrency="#[vars.max]"/>\n  </flow>\n</mule>\n',
    )
    fake_maven(monkeypatch, fixture("number-cast"), 1)
    findings = validate(project)["findings"]
    assert [(f["file"], f["line"]) for f in findings] == [
        ("src/main/mule/sub/nested.xml", 3),
        ("src/main/mule/sub/nested.xml", 2),
    ]


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        (
            "The Mule Runtime 4.9.0 (as declared in minMuleVersion) does not support the Java version(s) [1.8, 11] "
            "assumed by default (javaSpecificationVersions is not declared in mule-artifact.json, so [1.8, 11] is "
            "used). This runtime supports Java [17]. Declare a javaSpecificationVersions in mule-artifact.json",
            ["is missing, so the plugin assumes Java 1.8, 11", "minMuleVersion 4.9.0 supports only Java 17"],
        ),
        (
            "The Mule Runtime 4.4.0 (as declared in minMuleVersion) does not support the Java version(s) [17] "
            "declared in javaSpecificationVersions. This runtime supports Java [8, 11]. Update",
            ["lists Java 17", "minMuleVersion 4.4.0 supports only Java 8, 11"],
        ),
    ],
)
def test_java_versions_that_the_plugin_rejects_point_to_the_artifact_file(declared: str, expected: list[str]) -> None:
    output = (
        "[ERROR] Failed to execute goal org.mule.tools.maven:mule-maven-plugin:4.10.3:process-classes "
        f"(default-process-classes) on project orders: process-classes exception: {declared} -> [Help 1]\n"
    )
    status, [finding] = mule_validate.classify_failure(output, "3.9.16")
    assert (status, finding.file) == ("errors", "mule-artifact.json")
    assert all(text in finding.message for text in expected)


def test_maven_output_comes_without_colour_codes(tmp_path):
    line = "[\\x1b[1;34mINFO\\x1b[m] \\x1b[1m--- \\x1b[0;32mmule:4.10.3:process-classes\\x1b[m ---"
    code = f"import sys; print('{line}'); print('{line}', file=sys.stderr)"
    completed = mule_validate._run([sys.executable, "-c", code], tmp_path, 60)
    assert completed.stdout.strip() == completed.stderr.strip() == "[INFO] --- mule:4.10.3:process-classes ---"
    assert mule_validate.GOAL_RAN.search(completed.stdout)


@pytest.mark.parametrize("logger", ["org.apache.maven", "org.mule"])
def test_quiet_in_maven_config_does_not_hide_the_lines_that_the_scripts_read(logger):
    # Measured with Maven 3.9.11: these properties win over -q in .mvn/maven.config.
    assert f"-Dorg.slf4j.simpleLogger.log.{logger}=info" in mule_validate.FORCED_PROPERTIES


def test_only_a_time_limit_that_the_option_sets_names_the_option(tmp_path):
    code = "import time; time.sleep(60)"
    with pytest.raises(mule_validate.MavenEnvironmentError, match="The option --timeout SECONDS gives it more time"):
        mule_validate._run([sys.executable, "-c", code], tmp_path, 1)
    with pytest.raises(mule_validate.MavenEnvironmentError) as stopped:
        mule_validate.maven_version([sys.executable, "-c", code], tmp_path, timeout=1)
    assert "did not finish within 1 seconds" in str(stopped.value)
    assert "--timeout" not in str(stopped.value)


def test_every_maven_run_of_a_validation_has_the_time_limit(project, monkeypatch):
    fake_maven(monkeypatch, "", 1)
    replaced, limits = mule_validate._run, []

    def run(command: list[str], project: Path, timeout: int) -> subprocess.CompletedProcess[str]:
        limits.append((command[-1] == "-v", timeout))
        return replaced(command, project, timeout)

    monkeypatch.setattr(mule_validate, "_run", run)
    mule_validate.validate(project, ["mvn"], offline=False, timeout=7)
    assert {timeout for version, timeout in limits if not version} == {7}
    assert len(limits) > 2


FAILED_GOAL = (
    "[ERROR] Failed to execute goal on project app: Could not resolve dependencies for project org.example:app"
)


@pytest.mark.parametrize(
    ("output", "kind", "advice"),
    [
        pytest.param(
            f"{FAILED_GOAL}: org.example:shop:jar:mule-plugin:1.0.0 was not found in https://repo.example.com during a "
            "previous attempt. This failure was cached in the local repository and resolution is not reattempted until "
            "the update interval of central has elapsed or updates are forced -> [Help 1]",
            "cached-failure",
            "run Maven once with -U",
            id="the resolver of Maven 3.9.11",
        ),
        pytest.param(
            f"{FAILED_GOAL}: Failure to find org.example:shop:jar:1.0.0 in https://repo.example.com was cached in the "
            "local repository, resolution will not be reattempted until the update interval of central has elapsed",
            "cached-failure",
            "Unresolved: org.example:shop:jar:1.0.0",
            id="an older resolver",
        ),
        pytest.param(
            "[ERROR] Unresolveable build extension: Plugin org.mule.tools.maven:mule-maven-plugin:9.9.9 or one of its "
            "dependencies could not be resolved: ",
            "dependency-resolution",
            "Either a version or name in pom.xml is wrong",
            id="the Mule Maven plugin itself",
        ),
        pytest.param(
            f"{FAILED_GOAL}: Could not transfer artifact org.example:shop:jar:1.0.0 from/to central "
            "(https://repo.example.com): status code: 429, reason phrase: Too Many Requests (429) -> [Help 1]",
            "too-many-requests",
            "Wait and run the same command again",
            id="too many requests",
        ),
    ],
)
def test_a_download_that_failed_is_an_environment_problem(project, monkeypatch, output, kind, advice):
    fake_maven(monkeypatch, output + "\n", 1)
    result = validate(project)
    assert result["status"] == "environment"
    assert f"({kind})" in result["findings"][0]["message"]
    assert advice in result["findings"][0]["message"]


@pytest.mark.skipif(os.name == "nt", reason="a shell script stands in for the Maven wrapper")
@pytest.mark.parametrize(
    ("said", "part"),
    [
        ("curl: (6) Could not resolve host: repo.example.com", "It said: curl: (6) Could not resolve host"),
        ("The JAVA_HOME environment variable is not defined correctly,", "Set JAVA_HOME to a JDK 17"),
    ],
)
def test_a_maven_wrapper_that_cannot_start_is_an_environment_problem(project, capsys, said, part):
    wrapper = project / "mvnw"
    wrapper.write_text(f"#!/bin/sh\necho '{said}' >&2\nexit 1\n", encoding="utf-8")
    wrapper.chmod(0o755)
    assert mule_validate.main(["--project", str(project)]) == 3
    [finding] = json.loads(capsys.readouterr().out)["findings"]
    assert "ended with exit code 1" in finding["message"]
    assert part in finding["message"]
