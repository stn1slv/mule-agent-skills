import json
import re
import shutil
import time
from pathlib import Path
from typing import Any, Optional

import mule_config
import mule_lint
import project_files
import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NAMESPACES = (
    'xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:http="http://www.mulesoft.org/schema/mule/http" '
    'xmlns:ee="http://www.mulesoft.org/schema/mule/ee/core" '
    'xmlns:secure-properties="http://www.mulesoft.org/schema/mule/secure-properties" '
    'xmlns:api-gateway="http://www.mulesoft.org/schema/mule/api-gateway"'
)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "app"
    shutil.copytree(FIXTURES / "apps" / "minimal", root)
    return root


XMLNS_DOC = 'xmlns:doc="http://www.mulesoft.org/schema/mule/documentation"'


def write(project: Path, relative: str, text: str) -> Path:
    path = project / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def config(project: Path, body: str, name: str = "extra.xml") -> Path:
    return write(project, f"src/main/mule/{name}", f"<mule {NAMESPACES}>\n{body}\n</mule>\n")


def keys(project: Path, rule: str) -> list[tuple[str, str]]:
    """What two runs compare: the file and the subject of every place, without the line."""
    problems, _ = mule_lint.find_problems(project)
    return sorted((file, subject) for finding in problems if finding.rule == rule for file, subject, _ in finding.keys)


def findings(project: Path, rule: str) -> list[dict[str, Any]]:
    """The findings of a rule, after a check that an unrelated edit does not change their keys."""
    result = [finding for finding in mule_lint.lint(project)["findings"] if finding["rule"] == rule]
    before = keys(project, rule)
    main = project / "src" / "main"
    originals = {path: path.read_bytes() for suffix in ("xml", "dwl") for path in main.rglob(f"*.{suffix}")}
    for path, content in originals.items():
        start = b"\n\n\n" + content if path.suffix == ".dwl" else re.sub(rb"(<mule\b[^>]*>)", rb"\1\n\n\n", content)
        path.write_bytes(start)
    unrelated = config(project, '<http:request-config name="aaa-unrelated"/>', "aaa-unrelated.xml")
    assert keys(project, rule) == before
    unrelated.unlink()
    for path, content in originals.items():
        path.write_bytes(content)
    return result


def test_the_minimal_application_is_clean(project):
    assert mule_lint.lint(project) == {"check": "mule-lint", "status": "clean", "complete": True, "findings": []}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        pytest.param("<flow name='a'>\n</flw>", "mismatched tag", id="mismatched tag"),
        pytest.param("<flow name='a'>\n<vm:publish/></flow>", "unbound prefix", id="undeclared prefix"),
    ],
)
def test_broken_xml_is_an_error(project, body, message):
    config(project, body)
    result = mule_lint.lint(project)
    assert result["status"] == "errors"
    assert result["complete"] is False
    [finding] = result["findings"]
    assert finding["file"] == "src/main/mule/extra.xml"
    assert finding["line"] == 3
    assert message in finding["message"]
    assert finding["column"] is not None


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            '<flow name="a">\n<logger doc:name="Log"/></flow>',
            "unbound prefix 'doc'. Declare "
            'xmlns:doc="http://www.mulesoft.org/schema/mule/documentation" on the root element',
            id="doc attribute",
        ),
        pytest.param(
            '<flow name="a">\n<vm:publish doc:name="Send"/></flow>',
            "unbound prefix 'vm'. Declare xmlns:vm and its schema location on the root element",
            id="element before its attribute",
        ),
        pytest.param(
            '<flow name="a"><vm:x xmlns:vm="urn:vm"/>\n<vm:publish/></flow>',
            "unbound prefix 'vm'. Declare xmlns:vm and its schema location on the root element",
            id="declared only on another element",
        ),
        pytest.param(
            '<flow name="a">\n<xmlns:a/><logger doc:name="Log"/></flow>',
            "unbound prefix",
            id="a prefix that cannot be declared, before another one",
        ),
    ],
)
def test_an_unbound_prefix_is_named_with_its_declaration(project, body, expected):
    config(project, body)
    [finding] = mule_lint.lint(project)["findings"]
    assert finding["message"] == f"Not well-formed XML: {expected}"
    assert finding["line"] == 3


def test_a_doctype_is_not_analysed(project):
    write(project, "src/main/mule/extra.xml", '<!DOCTYPE mule [<!ENTITY a "b">]>\n<mule/>\n')
    result = mule_lint.lint(project)
    assert result["status"] == "clean"
    assert result["complete"] is False
    assert "DOCTYPE" in result["findings"][0]["message"]


@pytest.mark.parametrize("encoding", ["no-such-encoding", "rot13", "shift_jis"])
def test_an_encoding_that_python_cannot_read_is_not_analysed(project, encoding):
    # Mule refuses the first one too: the Maven build ends with UnsupportedEncodingException.
    write(project, "src/main/mule/extra.xml", f'<?xml version="1.0" encoding="{encoding}"?>\n<mule/>\n')
    result = mule_lint.lint(project)
    assert result["complete"] is False
    [finding] = result["findings"]
    assert (finding["file"], finding["severity"], finding["rule"]) == ("src/main/mule/extra.xml", "warning", "xml")
    assert finding["message"].startswith("File not analysed: the encoding in its XML declaration cannot be read")


def test_a_single_byte_encoding_is_read(project):
    path = config(project, '<flow name="caf\u00e9"/>')
    text = path.read_text(encoding="utf-8")
    path.write_bytes(b'<?xml version="1.0" encoding="windows-1252"?>\n' + text.encode("windows-1252"))
    assert mule_lint.lint(project)["complete"] is True


def test_a_listener_in_a_global_error_handler_does_not_stop_the_check(project):
    # Mule refuses it, but the other files still need their findings.
    config(project, '<error-handler name="g"><http:listener config-ref="none" path="/a"/></error-handler>')
    result = mule_lint.lint(project)
    assert [finding["rule"] for finding in result["findings"]] == ["config-ref"]


def test_an_import_with_another_case_is_read_once(project):
    config(project, '<import file="Common.xml"/>')
    path = config(project, '<flow name="a"><http:request config-ref="missing-cfg" path="/"/></flow>', "common.xml")
    if not path.with_name("Common.xml").exists():
        pytest.skip("this file system tells the two names apart")
    assert [f["file"] for f in findings(project, "config-ref")] == ["src/main/mule/common.xml"]


def test_a_missing_config_ref_target_is_a_warning(project):
    config(project, '<flow name="a">\n<http:request config-ref="request-cfg" path="/"/>\n</flow>')
    [finding] = findings(project, "config-ref")
    assert finding["severity"] == "warning"
    assert (finding["file"], finding["line"]) == ("src/main/mule/extra.xml", 3)
    assert finding["message"] == (
        "config-ref 'request-cfg' does not name a global element in the project files; global elements in the "
        "same namespace: listener-config, request-config."
    )
    assert mule_lint.lint(project)["status"] == "clean"


def test_config_refs_resolve_through_local_imports_and_skip_dynamic_values(project):
    config(
        project,
        '<import file="shared/common.xml"/>\n<import file="library-config.xml"/>\n<flow name="a">\n'
        '<http:request config-ref="shared-config" path="/"/>\n<http:request config-ref="${config.name}" path="/"/>\n'
        '<http:request config-ref="from-library" path="/"/>\n</flow>',
    )
    write(
        project,
        "src/main/resources/shared/common.xml",
        f'<mule {NAMESPACES}><http:request-config name="shared-config"/></mule>',
    )
    [finding] = findings(project, "config-ref")
    assert "1 config-ref target does not name a global element" in finding["message"]
    assert ": from-library." in finding["message"]
    assert "from 1 imported file that could be read neither" in finding["message"]


def _library_jar(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entries: dict[str, str]) -> None:
    import zipfile

    repository = tmp_path / "repo"
    folder = repository / "com" / "example" / "common-lib" / "1.0.0"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / "common-lib-1.0.0-mule-plugin.jar", "w") as jar:
        for name, text in entries.items():
            jar.writestr(name, text)
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={repository}")
    write(
        project,
        "pom.xml",
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><dependencies><dependency><groupId>com.example</groupId>'
        "<artifactId>common-lib</artifactId><version>1.0.0</version><classifier>mule-plugin</classifier>"
        "</dependency></dependencies></project>",
    )


def test_an_import_and_its_property_file_are_read_from_a_dependency_jar(project, tmp_path, monkeypatch):
    library_xml = (
        f'<mule {NAMESPACES}><configuration-properties file="common/lib.yaml"/>'
        '<http:request-config name="from-library"/><global-property name="lib.flag" value="x"/>'
        '<flow name="library-flow"><http:request config-ref="not-checked-here"/></flow></mule>'
    )
    _library_jar(
        project, tmp_path, monkeypatch, {"common-config.xml": library_xml, "common/lib.yaml": "lib:\n  host: h\n"}
    )
    config(
        project,
        '<import file="common-config.xml"/>\n<flow name="a">\n<http:request config-ref="from-library" path="/"/>\n'
        '<logger message="${lib.host} ${lib.flag}"/>\n<http:request config-ref="typo" path="/"/>\n</flow>',
    )
    result = mule_lint.lint(project)
    [finding] = [f for f in result["findings"] if f["rule"] == "config-ref"]
    assert finding["message"].startswith("config-ref 'typo' does not name a global element")
    assert finding["line"] == 6  # the library's own references are not checked
    assert [f for f in result["findings"] if f["rule"] == "property"] == []
    assert result["complete"] is True


def test_a_property_file_from_a_dependency_jar_counts_without_an_import(project, tmp_path, monkeypatch):
    _library_jar(project, tmp_path, monkeypatch, {"shared/settings.yaml": "shared:\n  name: n\n"})
    config(
        project,
        '<configuration-properties file="shared/settings.yaml"/>\n'
        '<flow name="a"><logger message="${shared.name}"/></flow>',
    )
    result = mule_lint.lint(project)
    assert [f for f in result["findings"] if f["rule"] == "property"] == []
    assert result["complete"] is True


def test_an_unreadable_import_gives_one_finding_per_rule(project):
    config(
        project,
        '<import file="from-a-missing-library.xml"/>\n<flow name="a">\n<http:request config-ref="one" path="/"/>\n'
        '<http:request config-ref="two" path="/"/>\n<logger message="${first.key} ${second.key}"/>\n</flow>',
    )
    [refs] = findings(project, "config-ref")
    assert refs["message"].startswith("2 config-ref targets do not name a global element")
    assert ": one, two." in refs["message"]
    assert "from 1 imported file that could be read neither" in refs["message"]
    assert "(from-a-missing-library.xml)" in refs["message"]
    assert refs["line"] == 4
    [props] = findings(project, "property")
    assert props["message"].startswith("2 properties are not defined")
    assert ": first.key, second.key." in props["message"]


def test_an_unreadable_import_does_not_change_the_keys(project):
    flows = "".join(f'<http:request config-ref="c{n}" path="/"/><logger message="${{k{n}}}"/>\n' for n in range(12))
    config(project, f'<flow name="a">\n{flows}<http:request config-ref="c0" path="/"/>\n</flow>')
    config(project, '<flow name="b"><http:request config-ref="c0" path="/"/><logger message="${k0}"/></flow>', "b.xml")
    refs, names = keys(project, "config-ref"), keys(project, "property")
    assert len(refs) == 14  # every reference, also the second one in a file
    assert names == sorted(("", f"k{n}") for n in range(12))  # one per name, without the file of its first use
    config(project, '<import file="from-a-missing-library.xml"/>', "imports.xml")
    assert len(findings(project, "config-ref")) == len(findings(project, "property")) == 1
    assert (keys(project, "config-ref"), keys(project, "property")) == (refs, names)


@pytest.mark.parametrize(
    ("entry", "inside"),
    [
        ("common/lib.yaml", True),
        ("/etc/lib.yaml", False),
        ("../lib.yaml", False),
        ("common/../../lib.yaml", False),
        ("common\\..\\lib.yaml", False),
        ("META-INF/lib.yaml", False),
        ("common/", False),
    ],
)
def test_a_jar_entry_never_leaves_the_library_folder(tmp_path, entry, inside):
    target = mule_config._library_target(tmp_path, entry)
    assert (target is not None) is inside
    if target is not None:
        assert target.is_relative_to(tmp_path.resolve())


def test_a_missing_property_file_of_a_library_file_keeps_the_check_complete(project, tmp_path, monkeypatch):
    library_xml = f'<mule {NAMESPACES}><configuration-properties file="absent/lib.yaml"/></mule>'
    _library_jar(project, tmp_path, monkeypatch, {"common-config.xml": library_xml})
    config(project, '<import file="common-config.xml"/>\n<flow name="a"><logger message="${lib.host}"/></flow>')
    result = mule_lint.lint(project)
    assert result["complete"] is True
    [props] = [f for f in result["findings"] if f["rule"] == "property"]
    assert props["message"].startswith("1 property is not defined")
    assert "absent/lib.yaml (named in common-lib-1.0.0-mule-plugin.jar!/common-config.xml)" in props["message"]
    assert "mule-lint-" not in props["message"]


def test_the_projects_own_dependencies_come_before_the_parents(project, tmp_path, monkeypatch):
    import zipfile

    repository = tmp_path / "repo"
    for artifact in ("from-parent", "from-project"):
        folder = repository / "com" / "example" / artifact / "1.0.0"
        folder.mkdir(parents=True)
        with zipfile.ZipFile(folder / f"{artifact}-1.0.0.jar", "w") as jar:
            jar.writestr("x.txt", "x")
    parent = repository / "com" / "example" / "parent" / "1.0.0"
    parent.mkdir(parents=True)
    (parent / "parent-1.0.0.pom").write_text(
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><groupId>com.example</groupId><artifactId>parent</artifactId>'
        "<version>1.0.0</version><dependencies><dependency><groupId>com.example</groupId>"
        "<artifactId>from-parent</artifactId><version>1.0.0</version></dependency></dependencies></project>",
        encoding="utf-8",
    )
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={repository}")
    write(
        project,
        "pom.xml",
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><groupId>com.example</groupId>'
        "<artifactId>parent</artifactId><version>1.0.0</version><relativePath/></parent><artifactId>app</artifactId>"
        "<dependencies><dependency><groupId>com.example</groupId><artifactId>from-project</artifactId>"
        "<version>1.0.0</version></dependency></dependencies></project>",
    )
    assert [jar.name for jar in project_files.dependency_jars(project)] == [
        "from-project-1.0.0.jar",
        "from-parent-1.0.0.jar",
    ]


def test_the_jars_of_a_scope_can_be_left_out(project, tmp_path, monkeypatch):
    repository = tmp_path / "repository"
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={repository}")
    entry = "<dependency><groupId>com.example</groupId><artifactId>{}</artifactId>{}</dependency>"
    for name in ("own", "managed", "kept"):
        write(repository, f"com/example/{name}/1.0.0/{name}-1.0.0.jar", "")
    version = "<version>1.0.0</version>"
    write(
        project,
        "pom.xml",
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><dependencyManagement><dependencies>'
        + entry.format("managed", version + "<scope>test</scope>")
        + entry.format("kept", version + "<scope>test</scope>")
        + "</dependencies></dependencyManagement><dependencies>"
        + entry.format("own", version + "<scope>test</scope>")
        + entry.format("managed", "")
        + entry.format("kept", "<scope>compile</scope>")
        + "</dependencies></project>",
    )
    assert len(project_files.dependency_jars(project)) == 3
    assert [jar.name for jar in project_files.dependency_jars(project, without=("test",))] == ["kept-1.0.0.jar"]


def test_an_import_missing_twice_is_listed_once(project):
    config(project, '<import file="gone.xml"/>\n<flow name="a"><http:request config-ref="one" path="/"/></flow>')
    config(project, '<import file="gone.xml"/>', "b.xml")
    [refs] = findings(project, "config-ref")
    assert "from 1 imported file that could be read neither" in refs["message"]
    assert "(gone.xml)" in refs["message"]


def test_config_refs_follow_nested_imports_and_ignore_files_outside_the_project(project):
    config(project, '<import file="first.xml"/>\n<import file="../../../outside.xml"/>')
    write(project, "src/main/resources/first.xml", f'<mule {NAMESPACES}><import file="second.xml"/></mule>')
    write(project, "src/main/resources/second.xml", f'<mule {NAMESPACES}><http:request-config name="deep"/></mule>')
    write(project.parent, "outside.xml", f'<mule {NAMESPACES}><http:request-config name="outside"/></mule>')
    config(
        project, '<flow name="a"><http:request config-ref="deep"/><http:request config-ref="outside"/></flow>', "b.xml"
    )
    [finding] = findings(project, "config-ref")
    assert ": outside." in finding["message"]
    assert "from 1 imported file that could be read neither" in finding["message"]


def test_property_file_names_with_adjacent_placeholders_match_only_property_files(project):
    write(project, "src/main/resources/app-dev-eu.yaml", "region: eu\n")
    write(project, "src/main/resources/app-api.raml", "#%RAML 1.0\ntitle: x\n")
    config(
        project,
        '<configuration-properties file="app-${env}${zone}.yaml"/>\n<configuration-properties file="${file}"/>\n'
        '<global-property name="env" value="dev"/><global-property name="zone" value="-eu"/>'
        '<global-property name="file" value="config.yaml"/>\n<flow name="a"><logger message="${region}"/></flow>',
    )
    result = mule_lint.lint(project)
    assert result["complete"] is True
    assert [f for f in result["findings"] if f["rule"] == "property"] == []


def test_properties_from_every_matching_file_count(project):
    write(project, "src/main/resources/config.yaml", 'http:\n  port: "8081"\n')
    write(project, "src/main/resources/env/dev.yaml", "db:\n  host: localhost\n")
    write(project, "src/main/resources/env/prod.yaml", "db:\n  user: app\n")
    write(project, "src/main/resources/secure/dev.yaml", "db:\n  password: x\n")
    write(project, "src/main/resources/extra.properties", "# comment\nqueue.name = orders\nlong.key=a\\\n  b\n")
    config(
        project,
        '<configuration-properties file="env/${mule.env}.yaml"/>\n'
        '<configuration-properties file="extra.properties"/>\n'
        '<secure-properties:config name="secure" file="secure/${mule.env}.yaml" key="${secure.key}"/>\n'
        '<global-property name="mule.env" value="dev"/>\n<global-property name="secure.key" value="k"/>\n'
        '<flow name="a">\n'
        '<logger message="${db.host} ${db.user} ${secure::db.password} ${queue.name} ${long.key}"/>\n'
        '<logger message="${app.name} ${file::query.sql} \\${not.a.placeholder}"/>\n'
        "</flow>",
    )
    assert findings(project, "property") == []


def test_a_backslash_in_a_property_file_path_is_a_folder_separator(project):
    write(project, "src/main/resources/config/dev.yaml", 'greeting: "hello"\n')
    config(
        project,
        '<configuration-properties file="config\\dev.yaml"/>\n<flow name="a"><logger message="${greeting}"/></flow>',
    )
    assert findings(project, "property") == []


def test_an_undefined_property_is_one_warning_per_key(project):
    config(
        project,
        '<flow name="a">\n<logger message="${missing.key}"/>\n<logger message="${missing.key} ${secure::absent}"/>\n'
        "<ee:transform><ee:message><ee:set-payload>\n<![CDATA[%dw 2.0\noutput json\n---\n'${in.script}']]>"
        "</ee:set-payload></ee:message></ee:transform>\n</flow>",
    )
    result = findings(project, "property")
    assert [(f["line"], f["message"].split(" is not")[0]) for f in result] == [
        (3, "Property 'missing.key' (used 2 times)"),
        (4, "Property 'secure::absent'"),
        (9, "Property 'in.script'"),
    ]
    assert all(f["severity"] == "warning" for f in result)


@pytest.mark.parametrize(
    ("files", "text", "reason"),
    [
        pytest.param({}, "absent.yaml", "matches no file", id="missing file"),
        pytest.param({"bad.yaml": "key: |\n  multi\n"}, "bad.yaml", "could not be read", id="outside the subset"),
    ],
)
def test_an_unreadable_property_file_stops_the_property_check(project, files, text, reason):
    for name, content in files.items():
        write(project, f"src/main/resources/{name}", content)
    config(project, f'<configuration-properties file="{text}"/>\n<flow name="a"><logger message="${{x}}"/></flow>')
    result = mule_lint.lint(project)
    assert result["complete"] is False
    [finding] = [f for f in result["findings"] if f["rule"] == "property"]
    assert reason in finding["message"]
    assert "property keys were not checked" in finding["message"]


def test_dataweave_imports_are_checked_against_the_standard_library_and_local_modules(project):
    write(project, "src/main/resources/modules/Common.dwl", "%dw 2.0\nimport dw::core::Strngs\nfun f() = 1\n")
    write(
        project,
        "src/main/resources/dw/main.dwl",
        "%dw 2.0\n// import dw::Commented\n/* import dw::Hidden */\nimport * from dw::core::Strings\n"
        "import camelize, capitalize as cap from dw::core::Strings\nimport modules::Common\n"
        "import valueOf from java!java::lang::String\nimport dw::util::Valuez as V\noutput json\n---\n"
        "import\n",
    )
    config(
        project,
        '<flow name="a">\n<ee:transform><ee:message><ee:set-payload><![CDATA[%dw 2.0\nimport dw::Missing\n---\n'
        "payload]]></ee:set-payload></ee:message></ee:transform>\n"
        "<db:select xmlns:db='http://www.mulesoft.org/schema/mule/db'><db:sql>import x from y</db:sql></db:select>\n"
        "</flow>",
    )
    result = findings(project, "dw-module")
    assert [(f["file"], f["line"], f["message"].split("'")[1]) for f in result] == [
        ("src/main/mule/extra.xml", 4, "dw::Missing"),
        ("src/main/resources/dw/main.dwl", 8, "dw::util::Valuez"),
        ("src/main/resources/modules/Common.dwl", 2, "dw::core::Strngs"),
    ]


def test_property_keys_are_decoded_like_java_properties(project):
    write(project, "src/main/resources/extra.properties", "http.\\u0070ath=/\nqueue\\ name: a\nbroken\\\n  .key=b\n")
    config(
        project,
        '<configuration-properties file="extra.properties"/>\n'
        '<flow name="a"><logger message="${http.path} ${queue name} ${broken.key}"/></flow>',
    )
    assert findings(project, "property") == []


def test_a_malformed_unicode_escape_makes_the_property_file_unreadable(project):
    write(project, "src/main/resources/extra.properties", "bad\\u00zz=1\n")
    config(project, '<configuration-properties file="extra.properties"/>')
    result = mule_lint.lint(project)
    assert result["complete"] is False
    assert "could not be read" in findings(project, "property")[0]["message"]


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        pytest.param('%dw 2.0\nvar s = "a\nimport dw::Missing\nb"\noutput json\n---\ns', [], id="string"),
        pytest.param(
            "%dw 2.0\n/*\nimport dw::Hidden\n---\n*/\nimport dw::Missing\noutput json\n---\n{}",
            [("dw::Missing", 6)],
            id="separator in a comment",
        ),
        pytest.param("%dw 2.0\nimport * from\n  dw::Missing\noutput json\n---\n{}", [("dw::Missing", 2)], id="wrapped"),
        pytest.param("%dw 2.0 import dw::Missing output json --- {}", [("dw::Missing", 1)], id="one line"),
        pytest.param("%dw 2.0\noutput json\n---\nimport dw::Missing", [], id="body"),
        pytest.param("%dw 2.0\nvar x = payload.import default 0\nvar y = p.@import as String\n---\nx", [], id="field"),
        pytest.param(
            '%dw 2.0\nvar q = /"/\nimport dw::Missing\n---\n{}', [("dw::Missing", 3)], id="regex with a quote"
        ),
        pytest.param("%dw 2.0\nvar s = /---/\nimport dw::Missing\n---\n{}", [("dw::Missing", 3)], id="regex separator"),
        pytest.param("%dw 2.0\nvar h = (10) / 2 / 5\nimport dw::Missing\n---\n{}", [("dw::Missing", 3)], id="division"),
        pytest.param(
            '%dw 2.0\nfun f(s) = s replace /"/ with ""\nfun g(s) = s splitBy /---/\nimport dw::Missing\n---\n1',
            [("dw::Missing", 4)],
            id="regex after a function",
        ),
        pytest.param(
            "%dw 2.0\nvar v = do { var x = 1 --- x }\nimport dw::Missing\n---\n{}", [("dw::Missing", 3)], id="do block"
        ),
    ],
)
def test_imports_are_read_outside_strings_and_comments(project, script, expected):
    write(project, "src/main/resources/dw/main.dwl", script)
    result = findings(project, "dw-module")
    assert [(f["message"].split("'")[1], f["line"]) for f in result] == expected


def test_logger_message_templates_are_read_as_dataweave(project):
    template = (
        "#[payload] then #[import dw::Missing output json --- [1][0]] and "
        "\\#[import dw::Literal --- 1] \\\\#[import dw::Other --- 1]"
    )
    config(
        project,
        f'<flow name="a">\n<logger message="{template}"/>\n'
        '<set-variable value="x #[import dw::Other --- 1]"/>\n</flow>',
    )
    assert [f["message"].split("'")[1] for f in findings(project, "dw-module")] == ["dw::Missing"]


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"http.port=8081\nunused=\\u00zz\n", id="malformed value"),
        pytest.param(b"http.port=8081\nbad\\u00\\", id="continuation at the end"),
    ],
)
def test_java_rejects_the_whole_properties_file(project, content):
    (project / "src/main/resources/extra.properties").write_bytes(content)
    config(project, '<configuration-properties file="extra.properties"/>')
    assert mule_lint.lint(project)["complete"] is False
    assert "could not be read" in findings(project, "property")[0]["message"]


def test_a_comment_after_an_empty_continuation_is_still_a_comment(project):
    (project / "src/main/resources/extra.properties").write_bytes(b"\\\n# \\u00zz\nqueue.name=a\n")
    config(
        project,
        '<configuration-properties file="extra.properties"/>\n<flow name="a"><logger message="${queue.name}"/></flow>',
    )
    assert mule_lint.lint(project)["complete"] is True
    assert findings(project, "property") == []


def test_a_hyphen_in_an_imported_module_name_is_an_error(project):
    write(project, "src/main/resources/dw/my-helpers.dwl", "%dw 2.0\nfun twice(n) = n * 2\n")
    write(project, "src/main/resources/dw/mapping.dwl", "%dw 2.0\nimport * from dw::my-helpers\noutput json\n---\n1")
    config(project, '<flow name="a">\n<logger message="#[import dw::my-helpers --- 1]"/>\n</flow>')
    result = mule_lint.lint(project)
    assert result["status"] == "errors"
    [finding] = findings(project, "dw-module")
    assert (finding["severity"], finding["file"], finding["line"]) == ("error", "src/main/mule/extra.xml", 3)
    assert finding["message"].startswith("DataWeave module name 'dw::my-helpers' contains a hyphen")


def test_an_unknown_module_is_one_warning_at_its_first_import(project):
    expression = "#[import modules::LoggerModule output json --- {}]"
    config(project, f'<flow name="a">\n<logger message="{expression}"/>\n<logger message="{expression}"/>\n</flow>')
    [finding] = findings(project, "dw-module")
    assert finding["line"] == 3
    assert "'modules::LoggerModule' (imported 2 times)" in finding["message"]


def test_a_module_in_a_dependency_jar_of_the_local_repository_is_known(project, tmp_path, monkeypatch):
    import zipfile

    repository = tmp_path / "repo"
    folder = repository / "com" / "example" / "dw-lib" / "1.2.0"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / "dw-lib-1.2.0-mule-plugin.jar", "w") as jar:
        jar.writestr("modules/Common.dwl", "fun f() = 1\n")
        jar.writestr("META-INF/mule-artifact/x.dwl", "fun g() = 1\n")
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={repository}")
    write(
        project,
        "pom.xml",
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><properties><lib.version>1.2.0</lib.version>'
        "</properties><dependencies><dependency><groupId>com.example</groupId><artifactId>dw-lib</artifactId>"
        "<version>${lib.version}</version><classifier>mule-plugin</classifier></dependency></dependencies></project>",
    )
    supplied = "#[import modules::Common output json --- {}]"
    missing = "#[import modules::Other output json --- {}]"
    config(project, f'<flow name="a">\n<logger message="{supplied}"/>\n<logger message="{missing}"/>\n</flow>')
    assert [f["message"].split("'")[1] for f in findings(project, "dw-module")] == ["modules::Other"]


def _jar(repository: Path, group: str, artifact: str, version: str, module: str) -> None:
    import zipfile

    folder = repository.joinpath(*group.split("."), artifact, version)
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(folder / f"{artifact}-{version}-mule-plugin.jar", "w") as jar:
        jar.writestr(module, "fun f() = 1\n")


def test_a_module_from_a_dependency_of_the_parent_pom_is_known(project, tmp_path, monkeypatch):
    repository = tmp_path / "repo"
    _jar(repository, "com.example", "dw-lib", "2.0.0", "lib/Shared.dwl")
    parent = repository / "com" / "example" / "parent" / "1.0.0"
    parent.mkdir(parents=True)
    (parent / "parent-1.0.0.pom").write_text(
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><groupId>com.example</groupId>'
        "<artifactId>parent</artifactId><version>1.0.0</version><properties><lib.version>2.0.0</lib.version>"
        "</properties><dependencies><dependency><groupId>${project.groupId}</groupId><artifactId>dw-lib</artifactId>"
        "<version>${lib.version}</version><classifier>mule-plugin</classifier></dependency></dependencies></project>",
        encoding="utf-8",
    )
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={repository}")
    write(
        project,
        "pom.xml",
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><groupId>com.example</groupId>'
        "<artifactId>parent</artifactId><version>1.0.0</version><relativePath/></parent>"
        "<artifactId>app</artifactId></project>",
    )
    config(project, '<flow name="a"><logger message="#[import lib::Shared output json --- {}]"/></flow>')
    assert findings(project, "dw-module") == []


def test_a_dependency_version_from_a_missing_parent_reads_every_local_version(project, tmp_path, monkeypatch):
    repository = tmp_path / "repo"
    _jar(repository, "com.example", "dw-lib", "3.1.0", "lib/Shared.dwl")
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={repository}")
    write(
        project,
        "pom.xml",
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><groupId>com.example</groupId>'
        "<artifactId>gone</artifactId><version>9</version></parent><artifactId>app</artifactId><dependencies>"
        "<dependency><groupId>com.example</groupId><artifactId>dw-lib</artifactId><version>${lib.version}</version>"
        "<classifier>mule-plugin</classifier></dependency></dependencies></project>",
    )
    config(project, '<flow name="a"><logger message="#[import lib::Shared output json --- {}]"/></flow>')
    assert findings(project, "dw-module") == []


POM = '<project xmlns="http://maven.apache.org/POM/4.0.0">{}</project>'
IMPORT_SHARED = '<flow name="a"><logger message="#[import lib::Shared output json --- {}]"/></flow>'


def test_managed_versions_resolve_project_properties_and_keep_the_parent_version(project, tmp_path, monkeypatch):
    repository = tmp_path / "repo"
    _jar(repository, "com.example", "dw-lib", "4.0.0", "lib/Shared.dwl")
    _jar(repository, "com.example", "dw-lib", "9.0.0", "lib/OnlyInNine.dwl")  # read only if 4.0.0 is not resolved
    parent = repository / "com" / "example" / "parent" / "1.0.0"
    parent.mkdir(parents=True)
    (parent / "parent-1.0.0.pom").write_text(
        POM.format(
            "<groupId>com.example</groupId><artifactId>parent</artifactId><version>1.0.0</version>"
            "<dependencyManagement><dependencies><dependency><groupId>${project.groupId}</groupId>"
            "<artifactId>dw-lib</artifactId><version>4.0.0</version></dependency></dependencies>"
            "</dependencyManagement>"
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={repository}")
    write(
        project,
        "pom.xml",
        POM.format(
            "<parent><groupId>com.example</groupId><artifactId>parent</artifactId><version>1.0.0</version>"
            "<relativePath/></parent><artifactId>app</artifactId><dependencyManagement><dependencies><dependency>"
            "<groupId>com.example</groupId><artifactId>dw-lib</artifactId><scope>compile</scope></dependency>"
            "</dependencies></dependencyManagement><dependencies><dependency><groupId>com.example</groupId>"
            "<artifactId>dw-lib</artifactId><classifier>mule-plugin</classifier></dependency></dependencies>"
        ),
    )
    nine = '<flow name="b"><logger message="#[import lib::OnlyInNine output json --- {}]"/></flow>'
    config(project, IMPORT_SHARED + "\n" + nine)
    assert [f["message"].split("'")[1] for f in findings(project, "dw-module")] == ["lib::OnlyInNine"]


def test_an_empty_relative_path_skips_the_parent_folder_and_a_cycle_stops(project, tmp_path, monkeypatch):
    repository = tmp_path / "repo"
    _jar(repository, "com.example", "dw-lib", "5.0.0", "lib/Shared.dwl")
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={repository}")
    # A POM in the parent folder with the parent's artifactId would supply the module, but <relativePath/> is
    # empty, so Maven, and the check, read only the repository, where this parent is missing.
    (project.parent / "pom.xml").write_text(
        POM.format(
            "<groupId>com.example</groupId><artifactId>parent</artifactId><version>1.0.0</version><dependencies>"
            "<dependency><groupId>com.example</groupId><artifactId>dw-lib</artifactId><version>5.0.0</version>"
            "<classifier>mule-plugin</classifier></dependency></dependencies>"
        ),
        encoding="utf-8",
    )
    write(
        project,
        "pom.xml",
        POM.format(
            "<parent><groupId>com.example</groupId><artifactId>parent</artifactId><version>1.0.0</version>"
            "<relativePath/></parent><artifactId>app</artifactId>"
        ),
    )
    config(project, IMPORT_SHARED)
    assert [f["message"].split("'")[1] for f in findings(project, "dw-module")] == ["lib::Shared"]
    write(
        project,
        "pom.xml",
        POM.format(
            "<parent><groupId>com.example</groupId><artifactId>app</artifactId><version>1</version>"
            "<relativePath>.</relativePath></parent><artifactId>app</artifactId>"
        ),
    )
    assert project_files.dependency_modules(project) == set()


def test_only_dataweave_element_text_is_read_as_dataweave(project):
    config(
        project,
        "<flow name='a'>\n<db:select xmlns:db='http://www.mulesoft.org/schema/mule/db'>"
        "<db:sql>SELECT '\nimport dw::Missing\n---\n' AS x</db:sql></db:select>\n"
        "<db:select xmlns:db='http://www.mulesoft.org/schema/mule/db'><db:sql>#[%dw 2.0\nimport dw::Absent\n---\n"
        "'SELECT 1']</db:sql></db:select>\n</flow>",
    )
    result = findings(project, "dw-module")
    assert [(f["message"].split("'")[1], f["line"]) for f in result] == [("dw::Absent", 8)]


def test_an_unreadable_dataweave_file_makes_the_result_incomplete(project):
    (project / "src/main/resources/dw/Broken.dwl").write_bytes(b"%dw 2.0\n\xff\n")
    result = mule_lint.lint(project)
    assert result["complete"] is False
    [finding] = findings(project, "dw-module")
    assert finding["file"] == "src/main/resources/dw/Broken.dwl"
    assert finding["message"].startswith("File not analysed")


def test_cli_exit_codes(project, capsys):
    assert mule_lint.main(["--project", str(project)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "clean"
    config(project, "<flow name='a'>")
    assert mule_lint.main(["--project", str(project)]) == 1
    capsys.readouterr()
    with pytest.raises(SystemExit) as info:
        mule_lint.main(["--project", str(project / "src")])
    assert info.value.code == 2
    assert "no src/main/mule" in capsys.readouterr().err


def test_a_property_file_in_test_resources_is_read(project):
    write(project, "src/test/resources/test-only.yaml", 'probe:\n  key: "x"\n')
    config(
        project,
        '<configuration-properties file="test-only.yaml"/>\n<flow name="a"><logger message="${probe.key}"/></flow>',
    )
    result = mule_lint.lint(project)
    assert result["complete"] is True
    assert [f for f in result["findings"] if f["rule"] == "property"] == []


def handlers_flow(handlers: str) -> str:
    return f'<flow name="orders"><raise-error type="APP:X"/><error-handler>\n{handlers}\n</error-handler></flow>'


@pytest.mark.parametrize(
    ("handlers", "lines"),
    [
        pytest.param('<on-error-continue type="ANY"/>\n<on-error-continue type="APP:X"/>', [4], id="ANY before a type"),
        pytest.param('<on-error-propagate type="MULE:ANY"/>\n<on-error-continue type="APP:X"/>', [4], id="MULE:ANY"),
        pytest.param('<on-error-continue/>\n<on-error-propagate type="APP:X"/>', [4], id="no type before a type"),
        pytest.param(
            '<on-error-continue type="APP:X"/>\n<on-error-continue type="APP:X"/>', [4], id="the same type twice"
        ),
        pytest.param(
            '<on-error-continue type="APP:X, APP:Y"/>\n<on-error-continue type="APP:Y,APP:X"/>',
            [4],
            id="every type taken by a list",
        ),
        pytest.param(
            '<on-error-continue type="ANY"/>\n<on-error-continue type="APP:X"/>\n<on-error-propagate/>',
            [4, 5],
            id="everything after ANY",
        ),
        pytest.param('<on-error-continue type="APP:X"/>\n<on-error-continue type="ANY"/>', [], id="ANY last"),
        pytest.param(
            '<on-error-continue type="ANY" when="#[vars.retry]"/>\n<on-error-continue type="APP:X"/>',
            [],
            id="a when condition on the earlier handler",
        ),
        pytest.param(
            '<on-error-continue type="APP:X"/>\n<on-error-continue type="APP:X, APP:Y"/>', [], id="a type still free"
        ),
        pytest.param(
            '<on-error-continue type="MULE:CONNECTIVITY"/>\n<on-error-continue type="HTTP:CONNECTIVITY"/>',
            [4],
            id="a measured parent first",
        ),
        pytest.param(
            '<on-error-continue type="CONNECTIVITY"/>\n<on-error-continue type="HTTP:CONNECTIVITY"/>',
            [4],
            id="a parent without a namespace",
        ),
        pytest.param(
            '<on-error-continue type="SECURITY"/>\n<on-error-continue type="HTTP:FORBIDDEN, HTTP:UNAUTHORIZED"/>',
            [4],
            id="a grandparent takes every type of the list",
        ),
        pytest.param(
            '<on-error-continue type="CONNECTIVITY"/>\n<on-error-continue type="MULE:CONNECTIVITY"/>',
            [4],
            id="the same type with and without a namespace",
        ),
        pytest.param(
            '<on-error-continue type="HTTP:CLIENT_SECURITY"/>\n<on-error-continue type="HTTP:UNAUTHORIZED, APP:X"/>',
            [],
            id="a type of the list still free",
        ),
        *(
            pytest.param(
                f'<on-error-continue type="{parent}"/>\n<on-error-propagate type="{child}"/>',
                lines,
                id=f"{child} {lines}",
            )
            for parent, child, lines in (
                ("CONNECTIVITY", "MULE:RETRY_EXHAUSTED", [4]),
                ("HTTP:CONNECTIVITY", "MULE:RETRY_EXHAUSTED", []),
                ("MULE:ROUTING", "COMPOSITE_ROUTING", [4]),
                ("MULE:VALIDATION", "MULE:DUPLICATE_MESSAGE", [4]),
                ("VALIDATION:NOT_NULL", "MULE:DUPLICATE_MESSAGE", []),
            )
        ),
        pytest.param(
            '<on-error-continue type="MULE:CONNECTIVITY"/>\n<on-error-continue type="HTTP:TIMEOUT"/>',
            [],
            id="not a measured parent",
        ),
        pytest.param(
            '<on-error-continue type="HTTP:UNAUTHORIZED"/>\n<on-error-continue type="HTTP:CLIENT_SECURITY"/>',
            [],
            id="the child first",
        ),
        pytest.param('<on-error-continue type="APP:*"/>\n<on-error-continue type="APP:X"/>', [], id="a wildcard"),
        pytest.param(
            '<on-error-continue type="${handled.type}"/>\n<on-error-continue type="APP:X"/>', [], id="a placeholder"
        ),
        pytest.param('<on-error ref="shared-handler"/>\n<on-error-continue type="APP:X"/>', [], id="a shared handler"),
    ],
)
def test_a_handler_after_one_that_takes_its_errors_never_runs(project, handlers, lines):
    config(project, handlers_flow(handlers))
    found = findings(project, "unreachable-handler")
    assert [f["line"] for f in found] == lines
    assert all(f["severity"] == "error" and f["file"] == "src/main/mule/extra.xml" for f in found)


def test_a_handler_taken_through_a_parent_names_that_parent(project):
    handlers = '<on-error-continue type="MULE:CLIENT_SECURITY"/>\n<on-error-continue type="HTTP:UNAUTHORIZED"/>'
    config(project, handlers_flow(handlers))
    [finding] = findings(project, "unreachable-handler")
    assert "HTTP:UNAUTHORIZED (through its parent MULE:CLIENT_SECURITY)" in finding["message"]


def test_handlers_of_a_try_and_of_a_global_error_handler_are_checked(project):
    body = (
        '<error-handler name="global">\n<on-error-propagate type="ANY"/>\n<on-error-propagate type="APP:X"/>\n'
        "</error-handler>\n"
        '<flow name="orders"><try><raise-error type="APP:X"/><error-handler>\n'
        '<on-error-continue type="APP:X"/>\n<on-error-continue type="APP:X"/>\n</error-handler></try></flow>'
    )
    config(project, body)
    assert [f["line"] for f in findings(project, "unreachable-handler")] == [4, 8]


def test_handlers_in_separate_error_handlers_do_not_shadow_each_other(project):
    body = (
        '<flow name="a"><raise-error type="APP:X"/><error-handler><on-error-continue type="ANY"/></error-handler>'
        "</flow>\n"
        '<flow name="b"><raise-error type="APP:X"/><error-handler><on-error-continue type="APP:X"/></error-handler>'
        "</flow>"
    )
    config(project, body)
    assert findings(project, "unreachable-handler") == []


@pytest.mark.parametrize(
    ("expression", "reported"),
    [
        pytest.param("attributes.statusCode == '401'", True, id="single quotes"),
        pytest.param('attributes.statusCode != "200"', True, id="double quotes, not equal"),
        pytest.param("'404' == attributes.statusCode", True, id="string first"),
        pytest.param("message.attributes.statusCode == '401'", True, id="through message"),
        pytest.param("error.errorMessage.attributes.statusCode == '503'", True, id="error message"),
        pytest.param("error.errorMessage.attributes?.statusCode == '503'", True, id="null-safe"),
        pytest.param("(error.errorMessage.attributes.statusCode default 0) == '412'", True, id="with default"),
        pytest.param("attributes['statusCode'] == '401'", True, id="brackets"),
        pytest.param("attributes.'statusCode' == '401'", True, id="quoted field"),
        pytest.param('attributes."statusCode" != "401"', True, id="field in double quotes"),
        pytest.param("message['attributes'][ 'statusCode' ] == '401'", True, id="brackets through message"),
        pytest.param("error['errorMessage'].attributes?.'statusCode' == '401'", True, id="brackets, error message"),
        pytest.param("'401' == attributes['statusCode']", True, id="string first, brackets"),
        pytest.param("attributes.statusCode == '401' as Number", False, id="the string as Number"),
        pytest.param("(attributes.statusCode default 0) != '401' as Number", False, id="default, the string as Number"),
        pytest.param("attributes['statusCode'] == 401", False, id="brackets, a number"),
        pytest.param("attributes['statusCode'] as String == '401'", False, id="brackets, as String"),
        pytest.param("payload['attributes']['statusCode'] == '401'", False, id="brackets inside the payload"),
        pytest.param("payload.'status' == attributes.statusCode", False, id="a quoted field compared with it"),
        pytest.param("attributes.statusCode == 401", False, id="a number"),
        pytest.param("attributes.statusCode ~= '401'", False, id="coercing comparison"),
        pytest.param("(attributes.statusCode as String) == '401'", False, id="as String in parentheses"),
        pytest.param("attributes.statusCode as String == '401'", False, id="as String"),
        pytest.param("'401' == attributes.statusCode as String", False, id="string first, as String"),
        pytest.param("payload.statusCode == '00'", False, id="a payload field"),
        pytest.param("payload.attributes.statusCode == '00'", False, id="attributes inside the payload"),
        pytest.param("vars.reply.statusCode == '200'", False, id="a variable"),
        pytest.param("'attributes.statusCode == \"401\"'", False, id="inside a string"),
        pytest.param("'404' == (error.errorMessage.attributes.statusCode default 0)", True, id="string first, default"),
        pytest.param("'401' == attributes.statusCodeText", False, id="a longer name"),
        pytest.param("'401' == (attributes.statusCode) as String", False, id="string first, parentheses, as String"),
        pytest.param(
            "'401' == (attributes.statusCode default 0) as String", False, id="string first, default, as String"
        ),
        pytest.param("'NONE' == (attributes.statusCode default 'NONE')", False, id="string default in parentheses"),
        pytest.param("'NONE' == attributes.statusCode default 'NONE'", False, id="string default"),
        pytest.param("'401' == attributes.statusCode.toString", False, id="a selector after it"),
    ],
)
def test_a_status_code_compared_with_a_string_is_an_error(project, expression, reported):
    config(project, f'<flow name="f"><logger message="#[{expression.replace(chr(34), "&quot;")}]"/></flow>')
    found = findings(project, "status-code-text")
    assert len(found) == (1 if reported else 0)
    if reported:
        assert found[0]["severity"] == "error"
        assert found[0]["line"] == 2
        assert ("always false" if "==" in expression else "always true") in found[0]["message"]


def test_the_code_in_an_interpolation_is_read(project):
    config(
        project,
        "<flow name=\"f\">\n<logger message=\"#['Got $(if (attributes.statusCode == '200') 'ok' else 'x')']\"/>\n"
        "<logger message=\"#[`Got $(if (attributes.statusCode == '200') 'ok' else 'x')`]\"/>\n"
        "<logger message=\"#['Got $(vars.a) attributes.statusCode == 1']\"/>\n</flow>",
    )
    assert [f["line"] for f in findings(project, "status-code-text")] == [3, 4]


def test_status_code_comparisons_are_read_in_attributes_and_dwl_files(project):
    config(
        project,
        '<http:request-config name="c"><http:request-connection host="h"/></http:request-config>\n'
        '<flow name="f"><choice><when expression="#[attributes.statusCode == \'201\']"><logger/></when>'
        "</choice></flow>",
    )
    write(
        project,
        "src/main/resources/dw/check.dwl",
        "%dw 2.0\n// attributes.statusCode == '1'\n---\nattributes.statusCode != '204'\n",
    )
    found = findings(project, "status-code-text")
    assert [(f["file"], f["line"]) for f in found] == [
        ("src/main/mule/extra.xml", 3),
        ("src/main/resources/dw/check.dwl", 4),
    ]


@pytest.mark.parametrize(
    ("element", "rule"),
    [
        ("""<choice><when expression="attributes.statusCode == '401'"><logger/></when></choice>""", "status-code-text"),
        ("""<choice><when expression="error.muleMessage != null"><logger/></when></choice>""", "error-field"),
        (
            """<choice><when expression="vars.l contains 'a' and vars.ok"><logger/></when></choice>""",
            "infix-precedence",
        ),
        (
            """<choice><when expression="'a' ++ vars.b default 'c' == 'ac'"><logger/></when></choice>""",
            "concat-default",
        ),
        ('<foreach collection="error.errors"><logger/></foreach>', "error-field"),
        ('<parallel-foreach collection="error.errors" maxConcurrency="2"><logger/></parallel-foreach>', "error-field"),
        (
            '<foreach collection="import x from my::Absent --- x(payload)"><logger/></foreach>',
            "dw-module",
        ),
    ],
)
def test_an_attribute_that_is_an_expression_without_brackets_is_read_as_dataweave(project, element, rule):
    config(project, f'<flow name="f">\n{element}\n</flow>')
    [finding] = findings(project, rule)
    assert finding["line"] == 3
    config(project, f'<flow name="f">\n{element.replace("foreach", "x").replace("when ", "x ")}\n</flow>')
    assert findings(project, rule) == []  # the same attribute of another element is plain text


def test_an_expression_attribute_with_brackets_is_read_once(project):
    config(
        project,
        """<flow name="f"><choice><when expression=" #[attributes.statusCode == '1']"><logger/></when>"""
        """<when expression="#[attributes.statusCode == '1']"><logger/></when>"""
        """<when expression="${rule}"><logger/></when></choice></flow>""",
    )
    assert len(findings(project, "status-code-text")) == 1


@pytest.mark.parametrize(
    ("expression", "reported"),
    [
        pytest.param("payload.tags contains 'a' and vars.ok", True, id="contains and"),
        pytest.param("vars.name startsWith 'x' or vars.name startsWith 'y'", True, id="startsWith or"),
        pytest.param("vars.name endsWith 'x' or true", True, id="endsWith"),
        pytest.param("vars.code matches /[0-9]+/ and vars.ok", True, id="matches a regex"),
        pytest.param("payload.tags contains trim(vars.t) and vars.ok", True, id="a call as the operand"),
        pytest.param("vars.flags contains vars.flag or true", True, id="a Boolean operand"),
        pytest.param("if (payload contains 'a' and vars.ok) 1 else 2", True, id="inside a condition"),
        pytest.param("'abc' contains 'a' and true", True, id="a string on the left"),
        pytest.param("(payload.tags contains 'a') and vars.ok", False, id="in parentheses"),
        pytest.param("payload.tags contains ('a' and vars.ok)", False, id="the operator inside the operand"),
        pytest.param("contains(payload.tags, 'a') and vars.ok", False, id="a prefix call"),
        pytest.param("payload.contains and vars.ok", False, id="a field named contains"),
        pytest.param("{ contains: vars.a and vars.b }", False, id="a key named contains"),
        pytest.param("{ a: payload contains 'x', b: vars.c and vars.d }", False, id="ends at a comma"),
        pytest.param("if (payload contains 'x') vars.a and vars.b else false", False, id="ends at a parenthesis"),
        pytest.param("payload contains 'x' and_more", False, id="a longer name"),
        pytest.param("'payload contains a and b'", False, id="inside a string"),
        pytest.param("vars.flag default false and vars.ok", True, id="default"),
        pytest.param("payload map ($ contains 'a') and true", False, id="mapped in parentheses"),
        pytest.param("payload.items filter ($ contains 'a' and vars.ok)", True, id="dollar on the left"),
        pytest.param("payload mapObject (v, k) -> ($$ contains 'a' and v)", True, id="double dollar on the left"),
        pytest.param("vars.flags contains !vars.flag and vars.ok", True, id="a negated operand"),
        pytest.param("payload contains 'x' == true and vars.ok", True, id="a comparison inside the operand"),
        pytest.param("vars.a matches != null and vars.ok", False, id="not equal after the name"),
        pytest.param("payload.ns0#contains and vars.ok", False, id="a namespaced field"),
        pytest.param("payload.@contains and vars.ok", False, id="an attribute selector"),
        pytest.param("if (matches and vars.ok) 1 else 2", False, id="a variable named matches"),
        pytest.param("vars.a matches > 0 and vars.ok", False, id="a comparison after the name"),
        pytest.param("{ contains : vars.a and vars.b }", False, id="a key with a space"),
        pytest.param("payload.text contains payload.@and", False, id="an attribute named and"),
        pytest.param("payload matches /^[0-9]+$/ and vars.ok", True, id="a regex with anchors"),
    ],
)
def test_an_infix_call_that_takes_and_or_or_is_an_error(project, expression, reported):
    config(project, f'<flow name="f"><logger message="#[{expression.replace(chr(34), "&quot;")}]"/></flow>')
    found = findings(project, "infix-precedence")
    assert len(found) == (1 if reported else 0)
    if reported:
        assert found[0]["severity"] == "error"
        assert found[0]["line"] == 2
        assert found[0]["message"].endswith("See references/language.md of the mule-dataweave skill.")


@pytest.mark.parametrize(
    "script",
    [
        pytest.param('var hasX = payload contains "x"\nvar ok = vars.a and vars.b\n---\nhasX', id="header lines"),
        pytest.param('fun f(a) = a contains "x"\ntype T = String\n---\nvars.a or vars.b', id="a fun and a type"),
        pytest.param(
            'payload match {\n  case "a" -> payload contains "x"\n  case y if y.ok and y.ready -> true\n}',
            id="match cases",
        ),
    ],
)
def test_an_infix_call_ends_at_the_next_declaration_or_case(project, script):
    write(project, "src/main/resources/dw/check.dwl", f"%dw 2.0\n{script}\n")
    assert findings(project, "infix-precedence") == []


@pytest.mark.parametrize(
    ("expression", "reported"),
    [
        pytest.param('"Failed: " ++ error.description default ""', True, id="literal prefix"),
        pytest.param("vars.a ++ vars.b default ''", True, id="variable prefix"),
        pytest.param('{id: "ORD-" ++ payload.id default "none"}', True, id="inside an object"),
        pytest.param('"Failed: " ++ (error.description default "")', False, id="parentheses around the operand"),
        pytest.param('("Failed: " ++ error.description) default ""', False, id="parentheses around the chain"),
        pytest.param('vars.a default "n/a" ++ "!"', False, id="default before the plus"),
        pytest.param('"a" ++ "b" default "c"', False, id="a literal operand"),
        pytest.param('f("a" ++ vars.x, vars.y default 1)', False, id="another argument"),
        pytest.param("payload.default ++ vars.x", False, id="a field named default"),
        pytest.param("var orders = 1 --- vars.a ++ orders default 0", True, id="a name that starts with or"),
        pytest.param('vars.a ++ vars.case_id default ""', True, id="a name that starts with a keyword and _"),
        pytest.param('"a" ++ dw::core::Strings::capitalize(vars.x) default ""', True, id="a module path"),
        pytest.param('"a" ++ "b" default vars.c default "d"', False, id="chained default after a literal"),
        pytest.param("vars.a ++ {k: 1} default {}", False, id="an object literal"),
    ],
)
def test_a_concatenation_before_default_is_a_warning(project, expression, reported):
    config(project, f'<flow name="f"><logger message="#[{expression.replace(chr(34), "&quot;")}]"/></flow>')
    found = findings(project, "concat-default")
    assert len(found) == (1 if reported else 0)
    if reported:
        assert found[0]["severity"] == "warning"
        assert found[0]["line"] == 2
        assert "group from left to right" in found[0]["message"]


def test_a_chained_default_is_reported_once(project):
    config(
        project,
        '<flow name="f"><logger message="#[&quot;a&quot; ++ vars.b default vars.c default &quot;&quot;]"/></flow>',
    )
    assert len(findings(project, "concat-default")) == 1


def test_a_concatenation_before_default_in_a_dwl_file_ignores_comments(project):
    write(
        project,
        "src/main/resources/dw/name.dwl",
        '%dw 2.0\n// "x" ++ vars.a default ""\n---\n"file-" ++ vars.name default "unknown"\n',
    )
    found = findings(project, "concat-default")
    assert [(f["file"], f["line"]) for f in found] == [("src/main/resources/dw/name.dwl", 4)]
    assert mule_lint.lint(project)["status"] == "clean"


def test_the_short_mule_module_name_is_known(project):
    write(project, "src/main/resources/dw/env.dwl", "%dw 2.0\nimport p, causedBy from Mule\n---\np('mule.env')\n")
    assert findings(project, "dw-module") == []


@pytest.mark.parametrize(
    ("element", "name", "reported"),
    [
        pytest.param("set-variable", "Set forceLogin", True, id="core, inner space"),
        pytest.param("ee:set-variable", "Set other", True, id="ee, inner space"),
        pytest.param("set-variable", "isTextFile ", False, id="trailing space"),
        pytest.param("set-variable", "flag", False, id="no space"),
        pytest.param("set-variable", "#['item ' ++ vars.i]", False, id="an expression"),
    ],
)
def test_a_space_inside_a_variable_name_is_a_warning(project, element, name, reported):
    if element == "set-variable":
        body = f'<flow name="f"><set-variable variableName="{name}" value="#[true]"/></flow>'
    else:
        body = (
            '<flow name="f" xmlns:ee="http://www.mulesoft.org/schema/mule/ee/core"><ee:transform><ee:variables>'
            f'<ee:set-variable variableName="{name}">true</ee:set-variable></ee:variables></ee:transform></flow>'
        )
    config(project, body)
    found = findings(project, "variable-name-space")
    assert len(found) == (1 if reported else 0)
    if reported:
        assert found[0]["severity"] == "warning"
        assert f"vars.{name.split()[-1]} stays null" in found[0]["message"]


@pytest.mark.parametrize(
    ("handler", "reported"),
    [
        pytest.param("<on-error-continue/>", True, id="no type"),
        pytest.param('<on-error-continue type="ANY"/>', True, id="ANY"),
        pytest.param('<on-error-continue type="MULE:ANY"/>', True, id="MULE:ANY"),
        pytest.param('<on-error-continue type="HTTP:BAD_REQUEST"/>', False, id="a type"),
        pytest.param('<on-error-continue when="#[vars.done]"/>', False, id="a when condition"),
        pytest.param('<on-error-continue when="#[ true ]"/>', True, id="a when condition that is always true"),
        pytest.param('<on-error-continue><flow-ref name="again"/></on-error-continue>', False, id="a flow raises"),
        pytest.param(
            '<on-error-continue type="HTTP:BAD_REQUEST"/>\n<on-error-continue/>', True, id="a catch-all at the end"
        ),
        pytest.param(
            '<on-error-continue><raise-error type="APP:AGAIN"/></on-error-continue>', False, id="raises again"
        ),
        pytest.param("<on-error-propagate/>", False, id="propagate"),
        pytest.param('<on-error-continue type="HTTP:BAD_REQUEST, any"/>', True, id="a list with any"),
        pytest.param(
            '<on-error-propagate type="HTTP:CONNECTIVITY"/>\n<on-error-continue/>', False, id="a propagate first"
        ),
    ],
)
def test_a_catch_all_handler_inside_until_successful_is_a_warning(project, handler, reported):
    body = (
        '<flow name="f">\n<until-successful maxRetries="2" millisBetweenRetries="100">\n<try>\n'
        '<raise-error type="APP:FAILED"/>\n'
        f"<error-handler>\n{handler}\n</error-handler>\n</try>\n</until-successful>\n</flow>"
        '<flow name="again"><raise-error type="APP:AGAIN"/></flow>'
    )
    config(project, body)
    found = findings(project, "retry-catch-all")
    line = 7 + handler.count("\n")
    assert [(f["line"], f["severity"]) for f in found] == ([(line, "warning")] if reported else [])
    if reported:
        assert "until-successful on line 3" in found[0]["message"]


@pytest.mark.parametrize(("handler", "reported"), [("on-error-continue", True), ("on-error-propagate", False)])
def test_a_shared_catch_all_handler_inside_until_successful_is_a_warning(project, handler, reported):
    config(
        project,
        f'<error-handler name="g"><{handler}><logger/></{handler}></error-handler>\n<flow name="f">'
        '<until-successful maxRetries="2"><try><logger/>\n<error-handler ref="g"/></try></until-successful></flow>',
    )
    found = findings(project, "retry-catch-all")
    assert [f["line"] for f in found] == ([4] if reported else [])
    if reported:
        assert "The on-error-continue of the error-handler 'g'" in found[0]["message"]


@pytest.mark.parametrize("wrapper", ["async", "error-handler"])
def test_a_catch_all_handler_of_a_try_in_async_or_a_handler_is_not_judged(project, wrapper):
    inner = "<try><logger/><error-handler><on-error-continue/></error-handler></try>"
    if wrapper == "async":
        body = f"<async>{inner}</async><raise-error type='APP:FAILED'/>"
    else:
        body = (
            "<try><raise-error type='APP:FAILED'/><error-handler>"
            f"<on-error-propagate>{inner}</on-error-propagate></error-handler></try>"
        )
    config(project, f'<flow name="f"><until-successful maxRetries="2">{body}</until-successful></flow>')
    assert findings(project, "retry-catch-all") == []


def test_a_catch_all_handler_outside_until_successful_is_not_judged(project):
    config(
        project,
        '<flow name="f"><try><raise-error type="APP:X"/>'
        "<error-handler><on-error-continue/></error-handler></try></flow>",
    )
    assert findings(project, "retry-catch-all") == []


@pytest.mark.parametrize(
    ("element", "reported"),
    [
        pytest.param(
            '<http:request config-ref="c" method="GET" path="/a" correlationId="vars.trackingId"/>',
            True,
            id="correlationId",
        ),
        pytest.param('<set-variable variableName="copy" value="payload.id"/>', True, id="set-variable value"),
        pytest.param(
            '<http:request config-ref="c" method="GET" path="/a" correlationId="#[vars.trackingId]"/>',
            False,
            id="with brackets",
        ),
        pytest.param('<foreach collection="payload.items"><logger/></foreach>', False, id="foreach collection"),
        pytest.param('<choice><when expression="vars.ok"><logger/></when></choice>', False, id="when expression"),
        pytest.param(
            f'<set-variable {XMLNS_DOC} variableName="payload.id" value="x" doc:name="vars.x"/>',
            False,
            id="names",
        ),
        pytest.param('<set-variable variableName="note" value="see vars.x"/>', False, id="text around it"),
        pytest.param('<set-variable variableName="file" value="payload.json"/>', False, id="a file name"),
        pytest.param('<logger category="error.handler"/>', False, id="a logger category"),
        pytest.param('<set-variable variableName="a" value="payload[0].id"/>', True, id="an index"),
        pytest.param('<set-variable variableName="a" value="vars[\'id\']"/>', True, id="a key in brackets"),
        pytest.param('<set-variable variableName="a" value="vars.a default 1"/>', True, id="a default"),
        pytest.param('<set-variable variableName="a" value="payload.id as String"/>', True, id="a type"),
        pytest.param('<logger message="payload is empty"/>', False, id="a sentence"),
        pytest.param('<logger message="payload[] is empty"/>', False, id="a sentence with brackets"),
        pytest.param('<x queueName="error.orders"/>', False, id="a queue name"),
        pytest.param('<x destination="message.outbound.v1"/>', False, id="a destination"),
        pytest.param('<x queueName="vars.queue"/>', True, id="a queue from a variable"),
        pytest.param("<http:body>vars.a</http:body>", True, id="a body"),
        pytest.param("<http:body>#[vars.a]</http:body>", False, id="a body with brackets"),
    ],
)
def test_an_expression_without_brackets_is_a_warning(project, element, reported):
    request_config = '<http:request-config name="c"><http:request-connection host="h"/></http:request-config>\n'
    config(project, f'{request_config}<flow name="f">\n{element}\n</flow>')
    found = findings(project, "expression-brackets")
    assert [(f["line"], f["severity"]) for f in found] == ([(4, "warning")] if reported else [])
    if reported:
        assert "has no #[ ]" in found[0]["message"]


@pytest.mark.parametrize(
    ("rule", "reported"),
    [
        pytest.param("#[true]", "always true", id="always"),
        pytest.param("#[payload.response.status == 'unauthorized']", "reads the body", id="body"),
        pytest.param("#[attributes.statusCode == 403]", "not true for a 401", id="another status"),
        pytest.param("#[attributes.statusCode == '401']", "not true for a 401", id="a string"),
        pytest.param("#[attributes.statusCode == ' 401 ']", "not true for a 401", id="a string with spaces"),
        pytest.param("#[attributes.statusCode == 401]", None, id="401"),
        pytest.param("#[attributes['statusCode'] == 401]", None, id="401, brackets"),
        pytest.param("#[attributes.'statusCode' == 401]", None, id="401, quoted field"),
        pytest.param("#['attributes.statusCode' == 401]", "not true for a 401", id="only a text"),
        pytest.param("#[[401, 403] contains attributes.statusCode]", None, id="a list with 401"),
        pytest.param("${oauth.refresh}", None, id="a property"),
    ],
)
def test_a_refresh_rule_that_breaks_requests_is_a_warning(project, rule, reported):
    body = (
        '<http:request-config name="c" xmlns:oauth="http://www.mulesoft.org/schema/mule/oauth">\n'
        '<http:request-connection host="h"><http:authentication>\n'
        '<oauth:client-credentials-grant-type clientId="a" clientSecret="b" tokenUrl="http://h/t"\n'
        f' refreshTokenWhen="{rule}"/>\n'
        "</http:authentication></http:request-connection>\n</http:request-config>"
    )
    config(project, body)
    found = findings(project, "oauth-refresh-condition")
    assert [f["line"] for f in found] == ([4] if reported else [])
    if reported:
        assert reported in found[0]["message"]


@pytest.mark.parametrize(
    ("sql", "reported"),
    [
        pytest.param("#['INSERT INTO t (c) VALUES (\\'$(vars.c)\\')']", "inside quotes", id="single-quoted string"),
        pytest.param(
            """#["SELECT * FROM t WHERE name = '$(payload.name)'"]""", "inside quotes", id="double-quoted string"
        ),
        pytest.param("#['SELECT * FROM t WHERE id = ' ++ vars.id]", "built with ++", id="concatenation"),
        pytest.param("#[payload]", "only a value", id="the whole statement"),
        pytest.param("SELECT * FROM t WHERE name = #[payload]", "expression inside the SQL text", id="template"),
        pytest.param("""#["SELECT * FROM $(vars.table) WHERE name = :name"]""", None, id="a table name"),
        pytest.param(
            """#["SELECT 'a' FROM $(vars.table) WHERE status = 'ACTIVE'"]""", None, id="literals around a table"
        ),
        pytest.param("SELECT * FROM t WHERE id = :id", None, id="input parameters"),
        *(
            pytest.param(f'#["{text}"]', "into the SQL text with", id=f"value: {text}")
            for text in (
                "SELECT * FROM t WHERE id = $(attributes.queryParams.id)",
                "SELECT * FROM t WHERE id=$(vars.id) AND ok = :ok",
                "SELECT * FROM t WHERE n > $(vars.n)",
                "SELECT * FROM t WHERE n <> $(vars.n)",
                "SELECT * FROM t WHERE name like $(vars.pattern)",
                "SELECT * FROM t WHERE n BETWEEN $(vars.a) AND 5",
                "SELECT * FROM t WHERE id IN ($(payload.ids joinBy ','))",
                "SELECT * FROM t WHERE id IN (1, $(vars.id))",
                "SELECT * FROM t WHERE id IN (SELECT id FROM u WHERE n = $(vars.n))",
                "INSERT INTO $(vars.table) (id) VALUES ($(payload.id))",
                "INSERT INTO t (a, b) VALUES (NOW(), $(payload.b))",
                "UPDATE t SET a = $(payload.a) WHERE id = :id",
                "SELECT * FROM t\nWHERE id =\n$(vars.id)",
            )
        ),
        pytest.param("#['SELECT * FROM t WHERE id = $(vars.id)']", "into the SQL text with", id="single quotes"),
        *(
            pytest.param(f'#["{text}"]', None, id=f"no value: {text}")
            for text in (
                "SELECT $(vars.columns) FROM $(vars.schema).t WHERE id = :id",
                "SELECT * FROM a JOIN $(vars.b) ON a.id = $(vars.b).id",
                "UPDATE $(vars.table) SET a = :a",
                "INSERT INTO $(vars.table) (id) VALUES (:id)",
                "SELECT * FROM t ORDER BY $(vars.sort) $(vars.direction)",
                "SELECT * FROM t WHERE $(vars.column) = :value",
                "SELECT * FROM t WHERE id IN ($((vars.ids map ':p$($$)') joinBy ','))",
                "SELECT * FROM t WHERE id IN ($(vars.placeholders))",
                "SELECT * FROM t WHERE id IN (SELECT id FROM $(vars.table) WHERE ok = :ok)",
                "SELECT * FROM t WHERE id IN ( select $(vars.column) FROM u)",
                "SELECT * FROM t WHERE n = $(vars.n as Number)",
                "SELECT * FROM t WHERE n = $(vars.n as Number default 0)",
                "SELECT * FROM t WHERE n = $(vars.n as Number {format: '#'})",
                "SELECT * FROM t WHERE region = $(p('db.region'))",
                "SELECT * FROM t WHERE a IN (:a) $(vars.more)",
            )
        ),
    ],
)
def test_sql_text_with_values_is_a_warning(project, sql, reported):
    body = (
        '<flow name="f" xmlns:db="http://www.mulesoft.org/schema/mule/db">\n'
        f'<db:select config-ref="db">\n<db:sql><![CDATA[{sql}]]></db:sql>\n</db:select>\n</flow>'
    )
    config(project, body)
    found = findings(project, "sql-from-values")
    assert [f["line"] for f in found] == ([4] if reported else [])
    if reported:
        assert reported in found[0]["message"]


@pytest.mark.parametrize(
    ("zone", "reported"),
    [
        pytest.param("EST", "without daylight saving", id="EST"),
        pytest.param("IST", "India", id="IST"),
        pytest.param("CEST", "not a time zone that Java knows", id="CEST"),
        pytest.param("est", "not a time zone that Java knows", id="lower case"),
        pytest.param("CET", None, id="CET"),
        pytest.param("Europe/Amsterdam", None, id="a region"),
        pytest.param("UTC", None, id="UTC"),
        pytest.param("Japan", None, id="a mixed-case Java ID"),
        pytest.param("${tz}", "without daylight saving", id="from a property file"),
    ],
)
def test_a_cron_time_zone_that_misleads_is_a_warning(project, zone, reported):
    write(project, "src/main/resources/config.yaml", "tz: EST\n")
    body = (
        '<configuration-properties file="config.yaml"/>\n<flow name="f">\n<scheduler><scheduling-strategy>\n'
        f'<cron expression="0 0 2 * * ?" timeZone="{zone}"/>\n</scheduling-strategy></scheduler>\n<logger/>\n</flow>'
    )
    config(project, body)
    found = findings(project, "cron-time-zone")
    assert [f["line"] for f in found] == ([5] if reported else [])
    if reported:
        assert reported in found[0]["message"]


@pytest.mark.parametrize(
    ("element", "value", "reported"),
    [
        pytest.param("json", "schemas/order.json", None, id="json found"),
        pytest.param("json", "/schemas/order.json", None, id="json leading slash"),
        pytest.param("json", "schemas/missing.json", "JSON:SCHEMA_NOT_FOUND when it runs", id="json missing"),
        pytest.param("json", "classpath://schemas/order.json", "starts with classpath:", id="json classpath"),
        pytest.param("json", "${schema.ok}", None, id="json property found"),
        pytest.param("json", "${schema.missing}", "(schemas/gone.json) is not in", id="json property missing"),
        pytest.param("json", "${schema.unknown}", None, id="json unknown property"),
        pytest.param("json", "#[vars.schema]", None, id="json expression"),
        pytest.param("json", "https://example.com/order.json", None, id="json url"),
        pytest.param("json", "schemas\\order.json", None, id="json windows separator"),
        pytest.param("json", "CLASSPATH:schemas/order.json", "starts with classpath:", id="json classpath upper case"),
        pytest.param("xml", "schemas/order.xsd, schemas/gone.xsd", "file schemas/gone.xsd", id="xml list"),
        pytest.param("xml", "schemas/order.xsd", None, id="xml found"),
    ],
)
def test_a_schema_file_the_application_does_not_hold_is_a_warning(project, element, value, reported):
    write(project, "src/main/resources/schemas/order.json", "{}\n")
    write(project, "src/main/resources/schemas/order.xsd", "<xs:schema/>\n")
    properties = "schema:\n  ok: schemas/order.json\n  missing: schemas/gone.json\n"
    write(project, "src/main/resources/config.yaml", properties)
    operation = (
        f'<json:validate-schema xmlns:json="http://www.mulesoft.org/schema/mule/json" schema="{value}"/>'
        if element == "json"
        else '<xml-module:validate-schema xmlns:xml-module="http://www.mulesoft.org/schema/mule/xml-module" '
        f'schemas="{value}"/>'
    )
    config(project, f'<configuration-properties file="config.yaml"/>\n<flow name="f">\n{operation}\n</flow>')
    found = findings(project, "schema-file")
    assert [f["line"] for f in found] == ([4] if reported else [])
    if reported:
        assert reported in found[0]["message"]


@pytest.mark.parametrize(
    ("dependency", "reported"),
    [
        pytest.param("<classifier>raml</classifier><type>zip</type>", False, id="raml archive"),
        pytest.param("<classifier>wsdl</classifier><type>zip</type>", False, id="wsdl archive"),
        pytest.param("<!-- <classifier>raml</classifier> -->", True, id="commented out"),
    ],
)
def test_a_schema_file_is_not_judged_with_a_specification_archive(project, dependency, reported):
    pom = (project / "pom.xml").read_text(encoding="utf-8")
    write(
        project,
        "pom.xml",
        pom.replace(
            "</dependencies>",
            "<dependency><groupId>com.example</groupId><artifactId>orders-api</artifactId>"
            f"<version>1.0.0</version>{dependency}</dependency></dependencies>",
        ),
    )
    operation = (
        '<json:validate-schema xmlns:json="http://www.mulesoft.org/schema/mule/json" schema="schemas/missing.json"/>'
    )
    config(project, f'<flow name="f">\n{operation}\n</flow>')
    assert len(findings(project, "schema-file")) == (1 if reported else 0)


def test_a_parent_pom_is_read_from_the_local_repository_that_the_project_names(project, tmp_path):
    """The parent, which holds the specification archive, is only in the repository of .mvn/maven.config."""
    pom = (project / "pom.xml").read_text(encoding="utf-8")
    parent = "<groupId>com.example</groupId><artifactId>parent</artifactId><version>1.0.0</version>"
    start = pom.index(">", pom.index("<project")) + 1
    write(project, "pom.xml", f"{pom[:start]}<parent>{parent}<relativePath/></parent>{pom[start:]}")
    write(project, ".mvn/maven.config", f"-Dmaven.repo.local={tmp_path / 'own-repository'}\n")
    folder = tmp_path / "own-repository/com/example/parent/1.0.0"
    folder.mkdir(parents=True)
    (folder / "parent-1.0.0.pom").write_text(
        f"<project>{parent}<dependencies><dependency><groupId>com.example</groupId><artifactId>orders-api</artifactId>"
        "<version>1.0.0</version><classifier>raml</classifier><type>zip</type></dependency></dependencies></project>",
        encoding="utf-8",
    )
    operation = (
        '<json:validate-schema xmlns:json="http://www.mulesoft.org/schema/mule/json" schema="schemas/missing.json"/>'
    )
    config(project, f'<flow name="f">\n{operation}\n</flow>')
    assert findings(project, "schema-file") == []


def test_a_schema_file_is_not_judged_with_an_api_specification_dependency(project):
    pom = (project / "pom.xml").read_text(encoding="utf-8")
    write(
        project,
        "pom.xml",
        pom.replace(
            "</dependencies>",
            "<dependency><groupId>com.example</groupId><artifactId>orders-api</artifactId><version>1.0.0</version>"
            "<classifier>raml</classifier><type>zip</type></dependency></dependencies>",
        ),
    )
    operation = (
        '<json:validate-schema xmlns:json="http://www.mulesoft.org/schema/mule/json" schema="schemas/missing.json"/>'
    )
    config(project, f'<flow name="f">\n{operation}\n</flow>')
    assert findings(project, "schema-file") == []


@pytest.mark.parametrize(
    ("logger", "rule"),
    [
        pytest.param("<logger message=\"#[p('secure::db.password')]\"/>", "logger-secret", id="secure property"),
        pytest.param(
            '<logger level="DEBUG" message="#[p(\'secure::db.password\')]"/>', "logger-secret", id="secure at debug"
        ),
        pytest.param("<logger/>", "logger-attributes", id="no message"),
        pytest.param('<logger level="WARN"/>', "logger-attributes", id="no message at warn"),
        pytest.param('<logger message="#[attributes]"/>', "logger-attributes", id="attributes"),
        pytest.param('<logger message=" #[ attributes.headers ] "/>', "logger-attributes", id="headers"),
        pytest.param('<logger message="#[message]"/>', "logger-attributes", id="message"),
        pytest.param('<logger level="DEBUG" message="#[attributes]"/>', None, id="attributes at debug"),
        pytest.param('<logger level="DEBUG"/>', None, id="no message at debug"),
        pytest.param('<logger message="#[attributes.method]"/>', None, id="one field"),
        pytest.param(
            "<logger message=\"#['h ' ++ write(attributes.headers, 'application/json')]\"/>",
            "logger-attributes",
            id="headers written",
        ),
        pytest.param("<logger message=\"#[attributes.headers.'x-request-id']\"/>", None, id="one header"),
        pytest.param('<logger message="#[sizeOf(attributes.headers)]"/>', None, id="size of headers"),
        pytest.param('<logger message="#[attributes.queryParams != null]"/>', None, id="null check"),
        pytest.param('<logger message="missing attributes.headers"/>', None, id="plain text"),
        pytest.param('<logger message="key ${secure::api.key}"/>', "logger-secret", id="secure placeholder"),
        pytest.param('<logger message="Missing secure::api.key"/>', None, id="key named in text"),
        pytest.param("<logger message=\"#['set: ' ++ (p('secure::api.key') != null)]\"/>", None, id="presence check"),
        pytest.param("<logger message=\"#[isEmpty(Mule::p('secure::api.key'))]\"/>", None, id="isEmpty check"),
        pytest.param('<logger message="order #[vars.orderId] received"/>', None, id="plain message"),
    ],
)
def test_loggers_that_write_secrets_or_whole_attributes_are_warnings(project, logger, rule):
    config(project, f'<flow name="f">\n{logger}\n</flow>')
    found = findings(project, "logger-secret") + findings(project, "logger-attributes")
    assert [(f["rule"], f["line"]) for f in found] == ([(rule, 3)] if rule else [])


@pytest.mark.parametrize(("invalidated", "reported"), [("other", True), ("tokens", False), ("${strategy}", False)])
def test_invalidating_a_strategy_no_cache_uses_is_a_warning(project, invalidated, reported):
    body = (
        '<flow name="f" xmlns:ee="http://www.mulesoft.org/schema/mule/ee/core">\n'
        '<ee:cache cachingStrategy-ref="tokens"><logger/></ee:cache>\n'
        f'<ee:invalidate-cache cachingStrategy-ref="{invalidated}"/>\n</flow>'
    )
    config(project, body)
    found = findings(project, "cache-invalidate-strategy")
    assert [f["line"] for f in found] == ([4] if reported else [])


def test_infix_calls_are_read_in_attributes_and_dwl_files(project):
    config(
        project,
        '<flow name="f"><choice><when expression="#[attributes.headers.x contains \'a\' or false]"><logger/></when>'
        "</choice></flow>",
    )
    write(
        project,
        "src/main/resources/dw/check.dwl",
        "%dw 2.0\n// payload contains 'a' and true\n---\n{\n  ok: payload.tags contains 'a' and payload.ok\n}\n",
    )
    found = findings(project, "infix-precedence")
    assert [(f["file"], f["line"]) for f in found] == [
        ("src/main/mule/extra.xml", 2),
        ("src/main/resources/dw/check.dwl", 5),
    ]


def test_an_error_mapping_without_source_type_is_a_warning(project):
    body = (
        '<http:request-config name="c"><http:request-connection host="h"/></http:request-config>\n'
        '<flow name="f">\n<http:request config-ref="c" method="GET" path="/a">\n'
        '<error-mapping targetType="APP:MAPPED"/>\n'
        '<error-mapping sourceType=" " targetType="APP:BLANK"/>\n'
        '<error-mapping sourceType="HTTP:NOT_FOUND" targetType="APP:NOT_FOUND"/>\n'
        '<error-mapping sourceType="ANY" targetType="APP:ALL"/>\n'
        '<error-mapping sourceType="${source.type}" targetType="APP:CONFIGURED"/>\n'
        "</http:request>\n</flow>"
    )
    config(project, body)
    found = findings(project, "error-mapping-any")
    assert [(f["line"], f["severity"]) for f in found] == [(5, "warning"), (6, "warning")]
    assert "becomes APP:MAPPED" in found[0]["message"]
    assert 'sourceType="ANY"' in found[0]["message"]
    assert mule_lint.lint(project)["status"] == "clean"


ERROR_TYPES = (
    '<http:request-config name="c"><http:request-connection host="h"/></http:request-config>\n'
    '<flow name="f">\n<try>\n'
    '<raise-error type="APP:MISSING"/>\n'
    '<raise-error type="orders:LOST"/>\n'
    '<raise-error type="MULE:CONNECTIVITY"/>\n'
    '<raise-error type="${error.type}"/>\n'
    '<http:request config-ref="c" method="GET" path="/a">\n'
    '<error-mapping sourceType="HTTP:NOT_FOUND" targetType="Billing:GONE"/>\n'
    "</http:request>\n"
    '<error-handler><on-error-continue type="APP:MISSING, ORDERS:LOST"/></error-handler>\n'
    "</try>\n</flow>"
)


def test_custom_error_namespaces_are_not_judged_without_the_team_setting(project):
    config(project, ERROR_TYPES)
    assert findings(project, "error-namespace") == []
    write(project, "mule-conventions.yaml", "version: 1\nerrors:\n  strategy: handle-locally\n")
    assert findings(project, "error-namespace") == []


@pytest.mark.parametrize(
    ("setting", "reported"),
    [
        pytest.param("APP", [(6, "ORDERS:LOST"), (10, "BILLING:GONE")], id="one namespace"),
        pytest.param("\n    - app\n    - Orders", [(10, "BILLING:GONE")], id="a list in any case"),
    ],
)
def test_a_custom_error_type_outside_the_team_namespaces_is_a_warning(project, setting, reported):
    write(project, "mule-conventions.yaml", f"version: 1\nerrors:\n  custom-namespace: {setting}\n")
    config(project, ERROR_TYPES)
    found = findings(project, "error-namespace")
    assert [(f["line"], f["severity"]) for f in found] == [(line, "warning") for line, _ in reported]
    for finding, (_, error_type) in zip(found, reported):
        assert f"defines the error type {error_type}" in finding["message"]
        assert "errors.custom-namespace" in finding["message"]


def test_an_error_identifier_in_lower_case_is_reported(project):
    body = (
        '<flow name="f">\n<try>\n'
        '<raise-error type="APP:not_found"/>\n'
        '<raise-error type="app:FOUND"/>\n'
        "<error-handler>\n"
        '<on-error-continue type="APP:FOUND, app:Other"/>\n'
        '<on-error-propagate type="#[vars.type]"/>\n'
        "<on-error-propagate type=\"#[Java::isCausedBy(error.cause, 'a.b')]\"/>\n"
        "</error-handler>\n</try>\n</flow>"
    )
    config(project, body)
    found = findings(project, "error-type-case")
    assert [(f["line"], f["severity"]) for f in found] == [(4, "error"), (7, "warning")]
    assert "Could not find error 'APP:not_found'" in found[0]["message"]
    assert "Write APP:NOT_FOUND" in found[0]["message"]
    assert "names app:Other, which never matches" in found[1]["message"]
    assert "Write APP:OTHER" in found[1]["message"]


def test_error_types_that_need_no_report_are_quiet(project):
    write(project, "mule-conventions.yaml", "version: 1\nerrors:\n  custom-namespace: APP\n")
    body = (
        '<flow name="f" xmlns:validation="http://www.mulesoft.org/schema/mule/validation">\n<try>\n'
        '<raise-error type="missing"/>\n'
        '<validation:is-true expression="#[true]">\n'
        '<error-mappings><error-mapping targetType="checks:invalid"/></error-mappings>\n'
        "</validation:is-true>\n"
        '<error-handler><on-error-continue type="APP:*, app:ORDER_*"/></error-handler>\n'
        "</try>\n</flow>"
    )
    config(project, body)
    case = findings(project, "error-type-case")
    assert [(f["line"], f["severity"]) for f in case] == [(4, "error")]
    assert "Write MISSING," in case[0]["message"]
    namespace = findings(project, "error-namespace")
    assert [f["line"] for f in namespace] == [6]
    assert "defines the error type CHECKS:INVALID" in namespace[0]["message"]


def test_an_error_mapping_outside_the_core_namespace_is_not_read(project):
    config(project, '<flow name="f"><x:error-mapping xmlns:x="urn:other" targetType="APP:X"/></flow>')
    assert findings(project, "error-mapping-any") == []


def test_an_error_mapping_on_a_validation_operation_is_not_reported(project):
    body = (
        '<flow name="f" xmlns:validation="http://www.mulesoft.org/schema/mule/validation">\n'
        '<validation:is-true expression="#[true]">\n'
        '<error-mappings><error-mapping targetType="APP:INVALID"/></error-mappings>\n'
        "</validation:is-true>\n</flow>"
    )
    config(project, body)
    assert findings(project, "error-mapping-any") == []


def test_a_request_with_credentials_that_follows_redirects_is_a_warning(project):
    body = (
        '<http:request-config name="plain"><http:request-connection host="h"/></http:request-config>\n'
        '<http:request-config name="basic"><http:request-connection host="h">'
        '<http:authentication><http:basic-authentication username="u" password="${p}"/></http:authentication>'
        "</http:request-connection></http:request-config>\n"
        '<http:request-config name="safe" followRedirects="false"><http:request-connection host="h">'
        '<http:authentication><http:basic-authentication username="u" password="${p}"/></http:authentication>'
        "</http:request-connection></http:request-config>\n"
        '<http:request-config name="keyed"><http:request-connection host="h"/>'
        '<http:default-headers><http:default-header key="x-gateway" value="Bearer ${k}"/></http:default-headers>'
        "</http:request-config>\n"
        '<flow name="f">\n'
        '<http:request config-ref="plain" method="GET" path="/a">\n'
        "<http:headers>#[{ 'Authorization': 'Bearer ' ++ p('token') }]</http:headers>\n"
        "</http:request>\n"
        '<http:request config-ref="basic" method="GET" path="/b"/>\n'
        '<http:request config-ref="keyed" method="GET" path="/c"/>\n'
        '<http:request config-ref="safe" method="GET" path="/d"/>\n'
        '<http:request config-ref="safe" method="GET" path="/e" followRedirects="true"/>\n'
        '<http:request config-ref="basic" method="GET" path="/f" followRedirects="false"/>\n'
        '<http:request config-ref="basic" method="GET" path="/g" followRedirects="${follow}"/>\n'
        "</flow>"
    )
    config(project, body)
    found = findings(project, "credentials-redirect")
    assert [(f["line"], f["severity"]) for f in found] == [(line, "warning") for line in (7, 10, 11, 13)]
    assert "from its headers" in found[0]["message"]
    assert "from its configuration basic" in found[1]["message"]
    assert "(the default)" in found[0]["message"]
    assert "(the default)" not in found[3]["message"]
    assert 'followRedirects="false"' in found[0]["message"]
    assert mule_lint.lint(project)["status"] == "clean"


def test_requests_with_credentials_from_one_configuration_share_a_finding(project):
    auth = '<http:authentication><http:basic-authentication username="u" password="${p}"/></http:authentication>'
    config(
        project,
        "".join(
            f'<http:request-config name="{name}"><http:request-connection host="h">{auth}'
            "</http:request-connection></http:request-config>\n"
            for name in ("one", "two")
        )
        + '<flow name="f">\n'
        + '<http:request config-ref="one" method="GET" path="/a"/>\n' * 8
        + '<http:request config-ref="two" method="GET" path="/b"/>\n'
        + '<http:request config-ref="one" method="GET" path="/c" followRedirects="true"/>\n'
        + '<http:request config-ref="one" method="GET" path="/d">'
        + "<http:headers>#[{ 'Authorization': p('token') }]</http:headers></http:request>\n"
        + "</flow>",
    )
    found = findings(project, "credentials-redirect")
    first = found[0]["line"]
    assert [f["line"] - first for f in found] == [0, 8, 9, 10]
    assert "7 more http:request element(s) with config-ref one" in found[0]["message"]
    lines = ", ".join(str(first + n) for n in range(1, 8))
    assert f"({found[0]['file']}:{lines})" in found[0]["message"]
    assert all("more http:request" not in f["message"] for f in found[1:])


def test_a_shared_finding_names_requests_in_other_files_and_every_configuration(project):
    auth = '<http:authentication><http:basic-authentication username="u" password="${p}"/></http:authentication>'
    config(
        project,
        '<configuration-properties file="${env}.yaml"/>\n<global-property name="env" value="dev"/>\n'
        + "".join(
            f'<http:request-config name="{name}"><http:request-connection host="h">{auth}'
            "</http:request-connection></http:request-config>\n"
            for name in ("one", "two")
        )
        + '<flow name="a"><http:request config-ref="${target}" method="GET" path="/a"/></flow>',
        name="a.xml",
    )
    config(project, '<flow name="z"><http:request config-ref="${target}" method="GET" path="/z"/></flow>', name="z.xml")
    write(project, "src/main/resources/dev.yaml", 'target: "one"\np: "x"\n')
    write(project, "src/main/resources/prod.yaml", 'target: "two"\np: "x"\n')
    [finding] = findings(project, "credentials-redirect")
    assert finding["file"].endswith("a.xml")
    assert "src/main/mule/z.xml:" in finding["message"]
    assert "every configuration it can name" in finding["message"]
    assert [subject for _, subject in keys(project, "credentials-redirect")] == ["${target}", "${target}"]


def test_a_request_without_credentials_or_with_paging_tokens_is_not_reported(project):
    body = (
        '<http:request-config name="plain"><http:request-connection host="h"/></http:request-config>\n'
        '<flow name="f">\n'
        '<http:request config-ref="plain" method="GET" path="/a">\n'
        "<http:headers>#[{ 'x-page-token': vars.next, 'Accept': 'application/json' }]</http:headers>\n"
        "</http:request>\n"
        '<http:request config-ref="plain" method="GET" path="/b">\n'
        "<http:headers>#[{\n// 'Authorization' is set by the gateway\n'Accept': 'application/json' }]</http:headers>\n"
        "</http:request>\n"
        "</flow>"
    )
    config(project, body)
    assert findings(project, "credentials-redirect") == []


def test_a_request_config_in_another_file_counts(project):
    config(
        project,
        '<http:request-config name="oauth"><http:request-connection host="h"><http:authentication>'
        '<x:client-credentials-grant-type xmlns:x="urn:oauth" clientId="c" clientSecret="${s}" tokenUrl="u"/>'
        "</http:authentication></http:request-connection></http:request-config>",
        name="global.xml",
    )
    config(project, '<flow name="f"><http:request config-ref="oauth" method="GET" path="/a"/></flow>')
    [finding] = findings(project, "credentials-redirect")
    assert finding["file"] == "src/main/mule/extra.xml"


def test_headers_taken_from_a_credential_variable_count(project):
    body = (
        '<http:request-config name="plain"><http:request-connection host="h"/></http:request-config>\n'
        '<flow name="f">\n'
        '<ee:transform><ee:variables><ee:set-variable variableName="pspHeaders">'
        "%dw 2.0 output application/java --- { 'Authorization': 'Bearer ' ++ p('key') }"
        "</ee:set-variable></ee:variables></ee:transform>\n"
        '<ee:transform><ee:variables><ee:set-variable variableName="plainHeaders">'
        "%dw 2.0 output application/java --- { 'Accept': 'application/json' }"
        "</ee:set-variable></ee:variables></ee:transform>\n"
        '<http:request config-ref="plain" method="GET" path="/a">'
        "<http:headers>#[vars.pspHeaders]</http:headers></http:request>\n"
        '<http:request config-ref="plain" method="GET" path="/b">'
        "<http:headers>#[vars.plainHeaders]</http:headers></http:request>\n"
        "</flow>"
    )
    config(project, body)
    [finding] = findings(project, "credentials-redirect")
    assert finding["line"] == 6
    assert "the variable pspHeaders in its headers" in finding["message"]


def test_a_core_set_variable_counts_only_outside_comments(project):
    body = (
        '<http:request-config name="plain"><http:request-connection host="h"/></http:request-config>\n'
        '<flow name="f">\n'
        "<set-variable variableName=\"auth\" value=\"#[{ 'Authorization': p('key') }]\"/>\n"
        "<set-variable variableName=\"other\" value=\"#[{ 'Accept': 'x' } // no Authorization here]\"/>\n"
        '<http:request config-ref="plain" method="GET" path="/a">'
        "<http:headers>#[vars.auth]</http:headers></http:request>\n"
        '<http:request config-ref="plain" method="GET" path="/b">'
        "<http:headers>#[vars.other]</http:headers></http:request>\n"
        "</flow>"
    )
    config(project, body)
    [finding] = findings(project, "credentials-redirect")
    assert finding["line"] == 6


def test_a_config_ref_placeholder_counts_as_every_configuration_it_can_name(project):
    auth = '<http:authentication><http:basic-authentication username="u" password="${p}"/></http:authentication>'
    body = (
        '<configuration-properties file="${env}.yaml"/>\n'
        '<configuration-properties file="api.properties"/>\n'
        '<global-property name="env" value="dev"/><global-property name="p" value="x"/>\n'
        f'<http:request-config name="basic"><http:request-connection host="h">{auth}'
        "</http:request-connection></http:request-config>\n"
        f'<http:request-config name="safe" followRedirects="false"><http:request-connection host="h">{auth}'
        "</http:request-connection></http:request-config>\n"
        '<http:request-config name="plain"><http:request-connection host="h"/></http:request-config>\n'
        '<flow name="f">\n'
        '<http:request config-ref="${target}" method="GET" path="/a"/>\n'
        '<http:request config-ref="${other.target}" method="GET" path="/b"/>\n'
        '<http:request config-ref="${quiet}" method="GET" path="/c"/>\n'
        "</flow>"
    )
    config(project, body)
    write(project, "src/main/resources/dev.yaml", 'target: "basic"\nquiet: "plain"\n')
    write(project, "src/main/resources/prod.yaml", 'target: "safe"\nquiet: "safe"\n')
    write(project, "src/main/resources/api.properties", "other.target = basic\n")
    found = findings(project, "credentials-redirect")
    assert [f["line"] for f in found] == [9, 10]
    assert "its configuration ${target}, which the property files set to basic" in found[0]["message"]
    assert "(the default)" in found[0]["message"]
    assert "which the property files set to basic" in found[1]["message"]


def test_property_values_follow_java_rules():
    assert project_files._property_entry("a.b\\ c = x\\ty ") == ("a.b c", "x\ty ")
    assert project_files._property_entry("key:value") == ("key", "value")
    assert project_files._property_entry("key value") == ("key", "value")
    assert project_files._property_entry("k\\u0041 = \\u0042\\\\") == ("kA", "B\\")
    assert project_files._property_entry("empty") == ("empty", "")


def test_an_unknown_name_in_a_config_ref_placeholder_is_not_hidden_by_a_safe_one(project):
    body = (
        '<configuration-properties file="${env}.yaml"/>\n'
        '<global-property name="env" value="dev"/>\n'
        '<http:request-config name="safe" followRedirects="false"><http:request-connection host="h"/>'
        "</http:request-config>\n"
        '<flow name="f">\n'
        '<http:request config-ref="${target}" method="GET" path="/a">\n'
        "<http:headers>#[{ 'Authorization': p('token') }]</http:headers>\n"
        "</http:request>\n"
        "</flow>"
    )
    config(project, body)
    write(project, "src/main/resources/dev.yaml", 'target: "safe"\ntoken: "t"\n')
    write(project, "src/main/resources/prod.yaml", 'target: "fromLibrary"\ntoken: "t"\n')
    [finding] = findings(project, "credentials-redirect")
    assert "from its headers" in finding["message"]


KAFKA_NAMESPACE = 'xmlns:kafka="http://www.mulesoft.org/schema/mule/kafka"'


def test_kafka_attributes_read_as_element_names_are_errors(project):
    body = (
        f'<kafka:consumer-config name="in" {KAFKA_NAMESPACE}>\n'
        '<kafka:consumer-sasl-plain-connection bootstrapServers="${kafka.servers}" topicPatterns="orders"'
        ' groupId="g"/>\n'
        "</kafka:consumer-config>\n"
        f'<kafka:producer-config name="out" {KAFKA_NAMESPACE}>\n'
        "<kafka:producer-plaintext-connection><kafka:bootstrap-servers>"
        '<kafka:bootstrap-server value="${kafka.servers}"/></kafka:bootstrap-servers>'
        "</kafka:producer-plaintext-connection>\n"
        "</kafka:producer-config>"
    )
    config(project, body)
    result = mule_lint.lint(project)
    found = [finding for finding in result["findings"] if finding["rule"] == "kafka-attribute"]
    assert result["status"] == "errors"
    assert [(finding["line"], finding["message"].split(" ")[0]) for finding in found] == [
        (3, "bootstrapServers"),
        (3, "topicPatterns"),
    ]
    assert found[0]["message"].endswith("See references/kafka.md of the mule-flows skill.")


def test_kafka_attribute_with_an_expression_is_an_error_too(project):
    body = (
        f'<kafka:consumer-config name="in" {KAFKA_NAMESPACE}>\n'
        '<kafka:consumer-plaintext-connection bootstrapServers="#[[\'localhost:1\']]" groupId="g"/>\n'
        "</kafka:consumer-config>"
    )
    config(project, body)
    [finding] = findings(project, "kafka-attribute")
    assert finding["severity"] == "error"
    assert "#[...]" in finding["message"]


def test_a_serializer_of_the_kafka_client_is_an_error(project):
    client = "org.apache.kafka.common.serialization."
    properties = {
        "key.deserializer": client + "ByteArrayDeserializer",
        "value.deserializer": client + "ByteArrayDeserializer",  # no harm (measured)
        "key.serializer": client + "StringSerializer",
        "value.serializer": "com.example.OwnSerializer",  # not known
        "allow.auto.create.topics": "false",
    }
    lines = "".join(f'<kafka:additional-property key="{key}" value="{value}"/>\n' for key, value in properties.items())
    config(
        project,
        f'<kafka:consumer-config name="in" {KAFKA_NAMESPACE}>\n<kafka:consumer-plaintext-connection groupId="g">\n'
        f"<kafka:additional-properties>\n{lines}</kafka:additional-properties>\n"
        "</kafka:consumer-plaintext-connection>\n</kafka:consumer-config>",
    )
    first, second = findings(project, "kafka-serializer")
    assert (first["severity"], first["line"], second["line"]) == ("error", 5, 7)
    assert "key.deserializer is set to ByteArrayDeserializer" in first["message"]
    assert "a listener receives no record" in first["message"]
    assert "Can't convert" in second["message"]


TEXT_HEADERS = "#[{'x-error': vars.code as String}]"
BINARY_HEADERS = "#[vars.h ++ {'x-error': vars.code as Binary {encoding: 'UTF-8'}}]"


def retried_publish(setter: str, *, key: str = "k", headers: str = "#[vars.h]", inside: str = "") -> str:
    return (
        f'<flow name="f" {KAFKA_NAMESPACE} xmlns:ee="http://www.mulesoft.org/schema/mule/ee/core">\n{setter}\n'
        f'<until-successful maxRetries="3">\n{inside}'
        f'<kafka:publish config-ref="out" topic="t" key="{key}">\n<kafka:message>#[payload]</kafka:message>\n'
        f"<kafka:headers><![CDATA[{headers}]]></kafka:headers>\n</kafka:publish>\n</until-successful>\n</flow>"
    )


def variable(value: str, name: str = "h") -> str:
    return f'<set-variable variableName="{name}" value="{value}"/>'


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(retried_publish(variable(BINARY_HEADERS)), id="set-variable"),
        pytest.param(
            retried_publish(variable(BINARY_HEADERS), headers="#[output application/java --- vars.h]"), id="with output"
        ),
        pytest.param(
            retried_publish(variable(BINARY_HEADERS), headers="#[if (vars.h != null) vars.h else {}]"), id="read twice"
        ),
        pytest.param(
            retried_publish(variable("#[var code = vars.code as Binary\n---\n{'x-error': code}]")), id="by a variable"
        ),
        pytest.param(
            retried_publish(variable(BINARY_HEADERS, "e") + variable("#[vars.source ++ vars.e]")), id="merged later"
        ),
        pytest.param(
            retried_publish(
                "<ee:transform><ee:variables><ee:set-variable variableName='h'><![CDATA[%dw 2.0\n"
                "output application/java\nfun header(v) = v as Binary\n---\n{'x-error': header(vars.code)}]]>"
                "</ee:set-variable></ee:variables></ee:transform>"
            ),
            id="transform with a function",
        ),
    ],
)
def test_binary_headers_that_a_retry_sends_empty_are_a_warning(project, body):
    config(project, body)
    [finding] = findings(project, "kafka-value-once")
    assert finding["severity"] == "warning"
    assert 'header values made with "as Binary"' in finding["message"]


@pytest.mark.parametrize(
    ("setter", "key"),
    [
        (variable("#[attributes.key]", "k"), "#[vars.k]"),
        (variable("#[{key: attributes.key, topic: attributes.topic}]", "source"), "#[vars.source.key]"),
    ],
)
def test_a_listener_key_that_a_retry_sends_empty_is_a_warning(project, setter, key):
    config(project, retried_publish(setter, key=key, headers="#[{}]"))
    [finding] = findings(project, "kafka-value-once")
    assert "attributes.key as Binary" in finding["message"]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(retried_publish(variable(TEXT_HEADERS)), id="text values"),
        pytest.param(retried_publish(variable("#[attributes.headers]")), id="headers of the listener"),
        pytest.param(
            retried_publish(variable("#[attributes.headers]"), headers=BINARY_HEADERS), id="map built in the publish"
        ),
        pytest.param(retried_publish("", inside=variable(BINARY_HEADERS) + "\n"), id="set again by each attempt"),
        pytest.param(retried_publish(variable(BINARY_HEADERS) + variable(TEXT_HEADERS)), id="replaced"),
        pytest.param(
            retried_publish(
                variable("#[{value: payload as Binary, headers: attributes.headers}]"), headers="#[vars.h.x]"
            ),
            id="another field",
        ),
        pytest.param(
            retried_publish(
                variable("#[if (attributes.key == null) null else attributes.key as Binary]", "k"),
                key="#[vars.k]",
                headers="#[{}]",
            ),
            id="key as Binary",
        ),
        pytest.param(
            retried_publish(variable("#[{'x-sig': toBase64(vars.sig as Binary)}]")), id="text made of a binary operand"
        ),
        pytest.param(
            retried_publish(variable("#[var raw = payload as Binary\n---\n{'x-size': sizeOf(raw) as String}]")),
            id="binary variable that no value uses",
        ),
        pytest.param(
            retried_publish(variable("#[/* not vars.x as Binary */ {'x-note': 'sent as Binary'}]")),
            id="comment and text",
        ),
        *[
            pytest.param(
                retried_publish(variable(f"#[if ({guard}) null else attributes.key as Binary]", "k"), key="#[vars.k]"),
                id=guard,
            )
            for guard in ("isEmpty(attributes.key)", "attributes.key is Null")
        ],
        pytest.param(
            retried_publish(variable("#[{topic: attributes.topic, key: attributes.key}]", "s"), key="#[vars.s.topic]"),
            id="another field than the key",
        ),
        pytest.param(
            retried_publish(variable(BINARY_HEADERS))
            .replace('<until-successful maxRetries="3">', "<try>")
            .replace("</until-successful>", "</try>"),
            id="no retry",
        ),
    ],
)
def test_values_that_a_retry_can_send_again_are_not_reported(project, body):
    config(project, body)
    assert not findings(project, "kafka-value-once")


@pytest.mark.parametrize("last", ['sourceType="ANY" ', 'sourceType="any" ', ""])
def test_a_last_mapping_for_every_error_of_a_request_is_an_error(project, last):
    config(
        project,
        '<flow name="f">\n<http:request config-ref="c" method="GET" path="/a">\n'
        '<error-mapping sourceType="HTTP:NOT_FOUND" targetType="APP:ONE"/>\n'
        '<error-mapping sourceType="HTTP:TIMEOUT" targetType="APP:TWO"/>\n'
        f'<error-mapping {last}targetType="APP:OTHER"/>\n</http:request>\n</flow>',
    )
    [finding] = findings(project, "error-mapping-lost")
    assert (finding["severity"], finding["line"]) == ("error", 6)
    assert "also HTTP:NOT_FOUND and HTTP:TIMEOUT: they arrive as APP:OTHER" in finding["message"]
    assert not findings(project, "error-mapping-any")


@pytest.mark.parametrize(
    "body",
    [
        '<http:request path="/a"><error-mapping sourceType="ANY" targetType="APP:ALL"/></http:request>',
        '<http:request path="/a"><error-mapping sourceType="HTTP:NOT_FOUND" targetType="APP:ONE"/>'
        '<error-mapping sourceType="HTTP:CONNECTIVITY" targetType="APP:TWO"/></http:request>',
        '<os:retrieve key="k"><error-mapping sourceType="OS:KEY_NOT_FOUND" targetType="APP:ONE"/>'
        '<error-mapping sourceType="ANY" targetType="APP:ALL"/></os:retrieve>',
        '<http:request path="/a"><error-mapping sourceType="HTTP:NOT_FOUND" targetType="APP:ONE"/></http:request>'
        '<http:request path="/b"><error-mapping sourceType="ANY" targetType="APP:ALL"/></http:request>',
    ],
)
def test_mappings_that_work_are_not_reported_as_lost(project, body):
    config(project, f'<flow name="f">{body}</flow>')
    assert not findings(project, "error-mapping-lost")


MODULES = " ".join(f'xmlns:{name}="http://www.mulesoft.org/schema/mule/{name}"' for name in ("file", "kafka", "vm"))
JSON_TEXT = "#[write(payload, 'application/json')]"


@pytest.mark.parametrize("element", ["http:body", "kafka:message", "file:content", "vm:content"])
def test_a_json_text_that_is_written_once_more_is_an_error(project, element):
    config(project, f'<flow name="f" {MODULES}>\n<{element}><![CDATA[{JSON_TEXT}]]></{element}>\n</flow>')
    [finding] = findings(project, "json-text")
    assert (finding["severity"], finding["line"]) == ("error", 3)
    assert finding["message"].startswith(f"{element} holds only write(")


def test_a_payload_that_is_only_a_json_text_is_a_warning(project):
    config(project, f'<flow name="f">\n<set-payload value="{JSON_TEXT}"/>\n</flow>')
    [finding] = findings(project, "json-text")
    assert (finding["severity"], finding["line"]) == ("warning", 3)


@pytest.mark.parametrize(
    "expression",
    [
        "#[%dw 2.0\n---\nwrite({id: vars.id, name: 'a)'}, \"application/json\", {indent: false})]",
        "#[ write(vars.order, 'application/json') ]",
        "#[write(read(vars.s, 'application/csv'), 'application/json')]",
        "#[output application/json --- write(payload, 'application/json')]",
        "#[%dw 2.0\noutput application/json indent=false\n---\nwrite(payload, 'application/json')]",
        "#[output json --- write(payload, 'application/json')]",
    ],
)
def test_a_json_text_with_a_header_or_options_is_reported(project, expression):
    config(project, f'<flow name="f"><http:body><![CDATA[{expression}]]></http:body></flow>')
    assert findings(project, "json-text")


@pytest.mark.parametrize(
    "expression",
    [
        "#[output application/json --- payload]",
        "#[output text/plain --- write(payload, 'application/json')]",
        "#[output text --- write(payload, 'application/json')]",
        "#[output application/json --- {text: write(payload, 'application/json')}]",
        "#[%dw 2.0\noutput application/java\n---\nwrite(payload, 'application/json')]",
        "#[write(payload, 'application/json') as Binary]",
        "#[write(payload, 'application/json') ++ write(vars.a, 'application/json')]",
        "#[{text: write(payload, 'application/json')}]",
        "#[write(payload, 'application/csv')]",
        "#[write(read(vars.s, 'application/json'), 'application/xml')]",
        "#[write(['x', 'application/json'], 'text/csv')]",
        "#[write(payload)]",
        "#[payload]",
        "write(payload, 'application/json')",
    ],
)
def test_other_values_are_not_reported_as_a_json_text(project, expression):
    config(project, f'<flow name="f"><http:body><![CDATA[{expression}]]></http:body></flow>')
    assert not findings(project, "json-text")


@pytest.mark.parametrize(
    ("script", "reported"),
    [
        ("output application/json\n---\nwrite(payload, 'application/json')", True),
        ("%dw 2.0\noutput application/json\n---\nwrite(payload, 'application/json')", True),
        ("write(payload, 'application/json')", False),  # the payload is a String, not JSON
        ("output application/java\n---\nwrite(payload, 'application/json')", False),
        ("output application/json\n---\n{text: write(payload, 'application/json')}", False),
    ],
)
def test_a_transform_to_json_of_a_json_text_is_a_warning(project, script, reported):
    config(
        project,
        '<flow name="f"><ee:transform><ee:message>\n'
        f"<ee:set-payload><![CDATA[{script}]]></ee:set-payload></ee:message></ee:transform></flow>",
    )
    found = findings(project, "json-text")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if reported else [])
    assert all("'output application/json'" in f["message"] for f in found)


@pytest.mark.parametrize("element", ["request", "listener"])
@pytest.mark.parametrize(
    ("value", "fix"),
    [
        ("http", "Write HTTP "),
        ("Https", "Write HTTPS "),
        ("tcp", "Use HTTP or HTTPS "),
        ("HTTP", None),
        ("HTTPS", None),
    ],
)
def test_a_protocol_property_that_the_http_connector_refuses_is_an_error(project, element, value, fix):
    write(project, "src/main/resources/config.yaml", f'api:\n  protocol: "{value}"\n')
    config(
        project,
        f'<configuration-properties file="config.yaml"/>\n<http:{element}-config name="c">\n'
        f'<http:{element}-connection protocol="${{api.protocol}}" host="h" port="1"/>\n</http:{element}-config>',
    )
    found = findings(project, "http-protocol")
    assert [(f["severity"], f["line"]) for f in found] == ([("error", 4)] if fix else [])
    if fix:
        assert f"the project sets to '{value}'" in found[0]["message"]
        assert fix in found[0]["message"]


@pytest.mark.parametrize(
    ("address", "reported"),
    [
        ("HTTP://erp.example.com/orders", "HTTP"),
        ("${erp.protocol}://${erp.host}/orders", "HTTPS"),
        ("${erp.url}", "Http"),
        ("http://erp.example.com/HTTP://", None),
        ("${erp.scheme}://${erp.host}", None),
        ("${erp.unknown}://h", None),
    ],
)
def test_a_soap_address_with_a_scheme_in_capital_letters_is_an_error(project, address, reported):
    values = (
        'erp:\n  protocol: "HTTPS"\n  scheme: "https"\n  url: "Http://erp.example.com"\n  host: "erp.example.com"\n'
    )
    write(project, "src/main/resources/config.yaml", values)
    config(
        project,
        '<configuration-properties file="config.yaml"/>\n'
        '<wsc:config name="erp" xmlns:wsc="http://www.mulesoft.org/schema/mule/wsc">\n'
        f'<wsc:connection wsdlLocation="erp.wsdl" service="S" port="P" address="{address}"/>\n</wsc:config>',
    )
    found = findings(project, "wsc-address")
    assert [(f["severity"], f["line"]) for f in found] == ([("error", 4)] if reported else [])
    if reported:
        assert f"starts with {reported}://" in found[0]["message"]
        assert f"Write {reported.lower()}://" in found[0]["message"]


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("vars.ok and vars.t matches /a.*/", "'and ... matches'"),
        ("vars.t is String and vars.t matches /a.*/", "'and ... matches'"),
        ("vars.n > 3 or vars.l contains 'a'", "'or ... contains'"),
        ("not vars.t startsWith 'z'", "not (a startsWith b)"),
        ("if (vars.n == 7 and vars.t contains 'b') 1 else 2", "'and ... contains'"),
        ("vars.l contains('a') and vars.ok", "(a contains b) and c"),
        ("vars.l contains ('a') or vars.ok", "(a contains b) or c"),
        ("vars.ok and vars.t startsWith('a,b')", "a and (b startsWith c)"),
        ("if (vars.t matches(/a,b/) and vars.ok) 1 else 2", "(a matches b) and c"),
        ("vars.n mod(2) == 0", "(a mod b) == c"),
        ("'R: $(vars.l contains 'a' and vars.ok)'", "(a contains b) and c"),
        ("'R: $(vars.n default 0 > 1) x'", "(a default 0) > b"),
        ("vars.n mod(2) + 1", "(a mod b) + c"),
        ("vars.n mod 2 == 0", "(a mod b) == c"),
        ("vars.n mod 4 + 1", "(a mod b) + c"),
        ("1 + vars.n mod 4", "a + (b mod c)"),
        ("9 > vars.n mod 4", "a > (b mod c)"),
        ("(vars.a) - vars.n mod 4", "a - (b mod c)"),
        ("9-vars.n mod 4", "a - (b mod c)"),
        ("vars.n mod 4 * 2", "(a mod b) * c"),
        ("vars.ok and vars.n mod 2 == 1", "(a mod b) == c"),
        ("vars.l contains 'a' == true", "(a contains b) == c"),
        ("vars.l contains 'a' == true and vars.ok", "(a contains b) == c"),
        ("vars.ok and vars.l contains 'a' == true", "(a contains b) == c"),
        ("vars.t startsWith trim(vars.p) != false", "(a startsWith b) != c"),
        ("vars.t matches /a.*/ == true", "(a matches b) == c"),
        ("vars.l joinBy ',' == 'a,b'", "(a joinBy b) == c"),
        ("vars.l joinBy(',') == 'a,b'", "(a joinBy b) == c"),
        ("vars.t splitBy ',' == ['a', 'b']", "(a splitBy b) == c"),
        ("vars.t scan /a/ == []", "(a scan b) == c"),
        ("vars.l find 'a' != []", "(a find b) != c"),
        ("vars.t replace '-' with '+' == 'a+b'", "(a replace b with c) == d"),
        ("vars.t replace /-/ with '+' ~= 'a+b'", "(a replace b with c) ~= d"),
        ("vars.l contains 'a' as String == 'true'", "(a contains b) == c"),
        ("vars.l map ($.t contains 'a' == true)", "(a contains b) == c"),
        ("vars.n default 0 > 1", "(a default 0) > b"),
        ("vars.n default 0 == 5", "(a default 0) == b"),
        ("vars.n default -1 != 5", "(a default -1) != b"),
        ("vars.n default 0 >= vars.m", "(a default 0) >= b"),
        ("vars.n default 0 + vars.m", "(a default 0) + b"),
        ("vars.n default 1 + 1", "(a default 1) + b"),
        ("vars.n default 1 * vars.m", "(a default 1) * b"),
        ("vars.n default 0 / 2", "(a default 0) / b"),
        ("vars.ok default false and vars.b", "(a default false) and b"),
        ("vars.ok default false or vars.b", "(a default false) or b"),
        ("vars.t default '' == 'a'", "(a default '') == b"),
        ("vars.l default [] == []", "(a default []) == b"),
        ("vars.n default '0' as Number > 5", "(a default '0' as Number) > b"),
        ("payload filter ($.n default 0 > 3)", "(a default 0) > b"),
        ("vars.l contains 'a' default false == vars.b", "(a default false) == b"),
        ("not vars.a default false and vars.b", "(a default false) and b"),
        ("vars.t default '' contains 'a' == true", "(a contains b) == c"),
        ("not isEmpty(vars.l) and vars.ok", "Write !(a) and b"),
        ("not vars.a or vars.b", "Write !(a) or b"),
        ("not (vars.a) and vars.b", "'not ... and'"),
        ("not(vars.a) and vars.b", "'not ... and'"),
        ("vars.a and not vars.b == 1 or vars.c", "'not ... or'"),
        ("not vars.a and not vars.b", "'not ... and'"),
        ("not vars.a as Boolean and vars.b", "'not ... and'"),
        ("if (not vars.a and vars.b) 1 else 2", "'not ... and'"),
        ("not vars.t contains 'z' and vars.ok", "'contains ... and'"),
        ("not vars.a and vars.t contains 'z'", "'and ... contains'"),
        ("vars.t match { case s if not s.ok and vars.ok -> 1 else -> 0 }", "'not ... and'"),
    ],
)
def test_an_operator_beside_an_infix_call_is_an_error(project, expression, expected):
    escaped = expression.replace(">", "&gt;")
    config(project, f'<flow name="f">\n<set-variable variableName="x" value="#[{escaped}]"/>\n</flow>')
    [finding] = findings(project, "infix-precedence")
    assert (finding["severity"], finding["line"]) == ("error", 3)
    assert expected in finding["message"]


@pytest.mark.parametrize(
    ("expression", "advice"),
    [
        ("vars.t match { case s if s contains 'a' and vars.ok -> 1 else -> 0 }", "((a contains b) and c), here"),
        ("vars.n match { case is Number if $ mod 2 == 1 -> 1 else -> 0 }", "((a mod b) == c), here"),
        ("vars.t match { case s if vars.ok and s contains '->' -> 1 else -> 0 }", ": a and (b contains c)."),
        ("vars.t match { case s if not s contains 'a' -> 1 else -> 0 }", ": not (a contains b)."),
        ("vars.t match { case s if (vars.ok) and s contains 'a' -> 1 else -> 0 }", "(a and (b contains c)), here"),
        ("vars.t match { case s if f(s contains 'a' and vars.ok) -> 1 else -> 0 }", ": (a contains b) and c."),
        ("{case: 'open', v: if (vars.t contains 'a' and vars.ok) 1 else 0}", ": (a contains b) and c."),
        ("vars.t match { case s -> s contains 'a' and vars.ok else -> 0 }", ": (a contains b) and c."),
        ("vars.t match { case s if vars.ok -> if (s contains 'a' and vars.ok) 1 else 2 else -> 0 }", ") and c."),
    ],
)
def test_the_guard_of_a_case_needs_parentheses_around_the_whole_condition(project, expression, advice):
    config(project, f'<flow name="f">\n<set-payload value="#[{expression.replace(">", "&gt;")}]"/>\n</flow>')
    [finding] = findings(project, "infix-precedence")
    assert advice in finding["message"]
    assert ("guard of a case" in finding["message"]) == ("here" in advice)


def test_many_infix_calls_do_not_make_the_lint_slow(project):
    calls = ",\n".join(f"  f{i}: (vars.a{i} contains 'x') and (vars.n mod 2 == {i} - 1)" for i in range(2000))
    config(project, f'<flow name="f">\n<set-payload value="#[{{\n{calls}\n}}]"/>\n</flow>')
    start = time.process_time()
    assert len(findings(project, "infix-precedence")) == 2000
    assert time.process_time() - start < 12  # about 1 second; 30 seconds when each call read the text from its start


@pytest.mark.parametrize(
    "expression",
    [
        "vars.ok and (vars.t matches /a.*/)",
        "vars.ok and contains(vars.t, 'b')",
        "(vars.n mod 2) == 0",
        "(vars.n mod(2)) == 0",
        "'R: $(vars.t default 'the order contains errors or warnings')'",
        "'R: $(vars.t default 'x') contains a or b'",
        "'R: $(vars.t contains 'a') and $((vars.b) and vars.c)'",
        "(vars.l contains('a')) and vars.ok",
        "contains(vars.l, 'a') and vars.ok",
        "vars.ok and contains(vars.l, 'a')",
        "if (vars.ok) contains(vars.l, 'a') and vars.b else false",
        "if (vars.ok) mod(vars.n, 2) == 0 else false",
        "if (vars.ok) joinBy(vars.l, ',') == 'a,b' else false",
        "vars.l contains(vars.a and vars.b)",
        "vars.n * 10 mod 4",
        "vars.a default 'ab' contains 'b'",
        "'x' ++ vars.t contains 'xa'",
        "if (vars.a and vars.b) vars.t contains 'b' else false",
        "if (vars.a) vars.b and vars.c else vars.t contains 'b'",
        "{a: vars.a and vars.b, c: vars.t contains 'b'}",
        "vars.list filter (item) -> item.t contains 'b'",
        "%dw 2.0\nvar a = vars.a and vars.b\nvar c = vars.t contains 'b'\n---\nc",
        "%dw 2.0\nvar a = vars.a and vars.b\n---\nvars.t contains 'b'",
        "%dw 2.0\nfun f(n) = n - 1\n---\nf(vars.n) mod 2",
        "vars.mod == 2 and vars.b",
        "{mod: 1 + 2, and: vars.t contains 'b'}",
        "mod(vars.n, 2) == 0",
        "{r: -vars.n mod 4}",
        "if (vars.ok) -vars.n mod 4 else 0",
        "%dw 2.0\n---\n-vars.n mod 4",
        "1e-5 mod 2",
        "vars.n mod payload.and",
        "vars.n mod payload.or",
        "vars.n mod payload.*item[0]",
        "vars.a ++ vars.b mod 2",
        "vars.n mod vars.x ++ 'a'",
        "{a: vars.n mod 2, b: -1}",
        "(vars.n default 0) > 1",
        "vars.n default 0",
        "vars.n default (0 + 1)",
        "vars.ttl default 60 * 1000",
        "vars.ttl default 1 * 60 * 1000",
        "vars.n default 1 + sizeOf(vars.l)",
        "vars.n default vars.m == 1",
        "vars.l default [] map $.n + 1",
        "vars.l default [] filter $.n == 1",
        "vars.t default 'a' ++ 'b'",
        "vars.t default '0' as Number",
        "vars.t default {} -> 1",
        "{a: vars.n default 0, b: vars.m > 1}",
        "{default: 0 + 1}",
        "vars.d default '2024-01-01' as Date >> 'UTC'",
        "'vars.n default 0 > 1'",
        "%dw 2.0\nvar a = vars.n default 0\n---\n-1",
        "(vars.l contains 'a') == true",
        "vars.l contains ('a' == 'b')",
        "sizeOf(vars.t splitBy ',') == 2",
        "contains(vars.l, 'a') == true",
        "splitBy(vars.t, ',') == ['a']",
        "vars.t splitBy ',' filter $ == 'a'",
        "vars.t splitBy ',' map (p) -> p == 'a'",
        "{a: vars.t splitBy ',', b: vars.n == 1}",
        "if (vars.l contains 'a') vars.b == 1 else vars.c",
        "vars.t splitBy ',' as Array<String>",
        "vars.t replace 'a' with 'b' ++ 'c'",
        "payload.find == 1 and vars.b",
        "vars.x default find == 1",
        "%dw 2.0\nvar a = vars.t splitBy ','\nvar b = vars.n == 1\n---\nb",
        "vars.l joinBy ',' match { case s if s == 'a' -> 1 else -> 0 }",
        "!vars.a and vars.b",
        "(not vars.a) and vars.b",
        "not (vars.a and vars.b)",
        "vars.a and not vars.b",
        "if (not vars.a) vars.b and vars.c else vars.d or vars.e",
        "{a: not vars.a, b: vars.b and vars.c}",
        "{not: vars.a and vars.b}",
        "payload.not and vars.b",
        "not vars.a default vars.c and vars.b",
        "vars.l contains 'a' default vars.c == vars.b",
        "vars.not_and and vars.b",
        "'not a and b'",
        "not payload.and",
        "%dw 2.0\nvar a = not vars.a\nvar b = vars.b and vars.c\n---\nb",
        "payload match { case s if not s.ok -> vars.a and vars.b else -> 0 }",
        "payload.l filter (not $.a) map ($.b and $.c)",
        "payload.l filter not $.a map ($.b and $.c)",
    ],
)
def test_infix_calls_that_stand_alone_are_not_reported(project, expression):
    config(
        project,
        f'<flow name="f">\n<ee:transform><ee:message><ee:set-payload><![CDATA[{expression}]]></ee:set-payload>'
        "</ee:message></ee:transform>\n</flow>",
    )
    assert not findings(project, "infix-precedence")


@pytest.mark.parametrize(
    ("default", "reported"),
    [
        ("#[null]", True),
        ("<![CDATA[#[output application/java --- null]]]>", True),
        ("#['']", False),
        ("#[vars.first default null]", False),
        ("null", False),
    ],
)
def test_a_null_default_of_the_object_store_is_a_warning(project, default, reported):
    config(
        project,
        '<flow name="f" xmlns:os="http://www.mulesoft.org/schema/mule/os">\n<os:retrieve key="k" target="v">\n'
        f"<os:default-value>{default}</os:default-value>\n</os:retrieve>\n</flow>",
    )
    found = findings(project, "store-default-null")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 4)] if reported else [])


def test_the_first_finding_of_a_rule_names_its_reference(project):
    body = (
        '<flow name="f">\n<http:request config-ref="c" method="GET" path="/a">\n'
        '<error-mapping targetType="APP:ONE"/>\n</http:request>\n<http:request config-ref="c" method="GET" path="/b">\n'
        '<error-mapping targetType="APP:TWO"/>\n</http:request>\n</flow>'
    )
    config(project, body)
    first, second = findings(project, "error-mapping-any")
    assert first["message"].endswith("See references/error-handling.md of the mule-flows skill.")
    assert "See references/" not in second["message"]


def transform(variables: str, payload: str = "") -> str:
    message = f"<ee:message><ee:set-payload>{payload}</ee:set-payload></ee:message>" if payload else ""
    return f'<flow name="f">\n<ee:transform>{message}<ee:variables>{variables}</ee:variables></ee:transform>\n</flow>'


def set_variable(name: str, script: str) -> str:
    return f'<ee:set-variable variableName="{name}">{script}</ee:set-variable>'


@pytest.mark.parametrize(
    ("body", "reported"),
    [
        pytest.param(transform(set_variable("a", '"A"') + set_variable("b", "vars.a")), ["a"], id="sibling before"),
        pytest.param(transform(set_variable("b", "vars.a") + set_variable("a", '"A"')), ["a"], id="sibling after"),
        pytest.param(transform(set_variable("a", '"A"') + set_variable("b", 'vars["a"]')), ["a"], id="brackets"),
        pytest.param(transform(set_variable("a", '"A"') + set_variable("b", "vars.'a'")), ["a"], id="quoted name"),
        pytest.param(transform(set_variable("a", '"A"') + set_variable("b", "vars . a")), ["a"], id="spaces"),
        pytest.param(transform(set_variable("a", '"A"'), payload="{seen: vars.a}"), ["a"], id="the payload script"),
        pytest.param(
            transform(set_variable("a", "vars.b") + set_variable("b", "vars.a")), ["b", "a"], id="a swap, both"
        ),
        pytest.param(
            transform(set_variable("a", '"A"') + set_variable("b", "vars.a ++ vars.a as String")),
            ["a"],
            id="one finding per variable and script",
        ),
        pytest.param(transform(set_variable("n", "vars.n + 1")), [], id="its own variable"),
        pytest.param(transform(set_variable("a", "null") + set_variable("b", "vars.a")), [], id="read, then clear"),
        pytest.param(
            transform(
                set_variable("a", "%dw 2.0\noutput application/java\n---\n// clear it\nnull")
                + set_variable("b", "vars.a")
            ),
            [],
            id="read, then clear, with a header",
        ),
        pytest.param(
            transform(set_variable("a", "vars.a default 0") + set_variable("b", "(vars.a default 0) + 1")),
            [],
            id="the same default either way",
        ),
        pytest.param(
            transform(set_variable("a", "vars.a default 0") + set_variable("b", "vars.a default 0 + 1")),
            ["a"],
            id="default binds less tightly than plus",
        ),
        pytest.param(
            transform(set_variable("a", "vars.a default 0") + set_variable("b", "1 + vars.a default 0")),
            ["a"],
            id="an operator before the read",
        ),
        pytest.param(
            transform(set_variable("a", "vars.a default 0") + set_variable("b", "0 == vars.a default 0")),
            ["a"],
            id="a comparison before the read",
        ),
        pytest.param(
            transform(set_variable("a", "vars.a default 0") + set_variable("b", "vars.a default 1")),
            ["a"],
            id="another default",
        ),
        pytest.param(
            transform(set_variable("a", "vars.a default 0") + set_variable("b", "vars.a")), ["a"], id="no default"
        ),
        pytest.param(
            transform(set_variable("a", "null ++ vars.c") + set_variable("b", "vars.a")), ["a"], id="not only null"
        ),
        pytest.param(transform(set_variable("a", '"A"') + set_variable("b", "vars.ab")), [], id="a longer name"),
        pytest.param(transform(set_variable("a", '"A"') + set_variable("b", "payload.vars.a")), [], id="a field"),
        pytest.param(transform(set_variable("a", '"A"') + set_variable("b", '"vars.a"')), [], id="inside a string"),
        pytest.param(
            transform(set_variable("a", '"A"') + set_variable("b", "// vars.a\n1")), [], id="inside a comment"
        ),
        pytest.param(
            transform(set_variable("a", '"A"')) + transform(set_variable("b", "vars.a")).replace('"f"', '"g"'),
            [],
            id="a later transform",
        ),
    ],
)
def test_a_variable_read_in_the_transform_that_sets_it_is_a_warning(project, body, reported):
    config(project, body)
    found = findings(project, "transform-variable")
    assert [f["message"].split("vars.")[1].split(",")[0] for f in found] == reported
    assert all(f["severity"] == "warning" and f["line"] == 3 for f in found)
    if found:
        assert found[0]["message"].endswith("See references/flows-and-properties.md of the mule-flows skill.")
    errors = {f["rule"] for f in mule_lint.lint(project)["findings"] if f["severity"] == "error"}
    assert errors <= {"infix-precedence"}  # vars.a default 0 + 1


def test_a_transform_script_loaded_from_a_resource_is_read(project):
    write(project, "src/main/resources/dw/b.dwl", "%dw 2.0\noutput application/java\n---\nvars.a as Date\n")
    resource = '<ee:set-variable variableName="b" resource="dw/b.dwl"/>'
    config(project, transform(set_variable("a", '"2026-12-15"') + resource))
    found = findings(project, "transform-variable")
    assert [(f["file"], f["line"]) for f in found] == [("src/main/resources/dw/b.dwl", 4)]


def test_a_variable_set_only_by_a_resource_script_counts(project):
    write(project, "src/main/resources/dw/a.dwl", '%dw 2.0\n---\n"A"\n')
    config(project, transform('<ee:set-variable variableName="a" resource="dw/a.dwl"/>' + set_variable("b", "vars.a")))
    assert [f["line"] for f in findings(project, "transform-variable")] == [3]


MISSING_PARENT_POM = (
    '<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><groupId>com.example</groupId>'
    "<artifactId>gone</artifactId><version>9</version><relativePath/></parent><artifactId>app</artifactId></project>"
)


def test_modules_unknown_because_the_parent_pom_is_missing_give_one_finding(project, tmp_path, monkeypatch):
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={tmp_path / 'repo'}")
    write(project, "pom.xml", MISSING_PARENT_POM)
    first = "#[import lib::One output json --- {}]"
    second = "#[import lib::Two output json --- {}]"
    config(project, f'<flow name="a">\n<logger message="{first}"/>\n<logger message="{second}"/>\n</flow>')
    [finding] = findings(project, "dw-module")
    assert "'lib::One', 'lib::Two'" in finding["message"]
    assert "parent POM com.example:gone:9 is not in the local repository" in finding["message"]
    assert finding["line"] == 3


def test_a_property_file_that_matches_nothing_names_where_it_was_looked_for(project, tmp_path, monkeypatch):
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={tmp_path / 'repo'}")
    write(project, "pom.xml", MISSING_PARENT_POM)
    config(project, '<configuration-properties file="absent.yaml"/>\n<flow name="a"><logger message="${x}"/></flow>')
    [finding] = [f for f in mule_lint.lint(project)["findings"] if f["rule"] == "property"]
    assert "a dependency jar in the local Maven repository" in finding["message"]
    assert "the parent POM com.example:gone:9 is not there" in finding["message"]
    assert "the application does not start" in finding["message"]


@pytest.mark.parametrize(
    "parent",
    [
        pytest.param("<groupId>com.example</groupId><artifactId>gone</artifactId>", id="no version"),
        pytest.param(
            "<groupId>com.example</groupId><artifactId>app</artifactId><version>1</version>"
            "<relativePath>pom.xml</relativePath>",
            id="itself",
        ),
    ],
)
def test_a_parent_that_was_not_looked_for_is_not_missing(project, tmp_path, monkeypatch, parent):
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={tmp_path / 'repo'}")
    write(
        project,
        "pom.xml",
        f'<project xmlns="http://maven.apache.org/POM/4.0.0"><parent>{parent}</parent>'
        "<groupId>com.example</groupId><artifactId>app</artifactId><version>1</version></project>",
    )
    assert project_files.missing_parent(project) is None


def test_one_module_unknown_because_the_parent_is_missing_is_named_in_the_singular(project, tmp_path, monkeypatch):
    monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={tmp_path / 'repo'}")
    write(project, "pom.xml", MISSING_PARENT_POM)
    config(project, '<flow name="a"><logger message="#[import lib::One output json --- {}]"/></flow>')
    [finding] = findings(project, "dw-module")
    assert finding["message"].startswith("DataWeave module 'lib::One' is not")


def test_a_module_from_a_schema_loader_is_not_judged(project):
    config(
        project,
        '<flow name="a">\n<logger message="#[import * from jsonschema!schemas::Order output json --- {}]"/>\n'
        '<logger message="#[import Order from avroschema!schemas::my-order output json --- {}]"/>\n'
        '<logger message="#[import * from xmlschema!schemas::Order import x from schemas::Order --- x]"/>\n</flow>',
    )
    [finding] = findings(project, "dw-module")
    assert "'schemas::Order'" in finding["message"]
    assert finding["line"] == 5


def test_the_temporary_folder_of_munit_is_a_known_property(project):
    config(project, '<flow name="a"><logger message="${munit.temporary.directory} ${munit.other}"/></flow>')
    messages = [f["message"] for f in findings(project, "property")]
    assert not any("munit.temporary.directory" in message for message in messages)
    assert any("munit.other" in message for message in messages)


def test_a_property_file_with_an_unsafe_path_does_not_claim_a_failed_start(project):
    config(project, '<configuration-properties file="../shared.yaml"/>\n<flow name="a"><logger message="${x}"/></flow>')
    [finding] = [f for f in mule_lint.lint(project)["findings"] if f["rule"] == "property"]
    assert "cannot be matched" in finding["message"]
    assert "does not start" not in finding["message"]


def test_a_parallel_foreach_that_calls_out_without_max_concurrency_is_a_warning(project):
    body = (
        '<http:request-config name="api"><http:request-connection host="h"/></http:request-config>\n'
        '<flow name="f">\n'
        '<parallel-foreach collection="#[payload]">\n<http:request config-ref="api" method="GET" path="/a"/>\n'
        "</parallel-foreach>\n"
        '<parallel-foreach collection="#[payload]" maxConcurrency="4">\n<flow-ref name="g"/>\n</parallel-foreach>\n'
        '<parallel-foreach collection="#[payload]">\n<set-payload value="#[payload * 2]"/>\n</parallel-foreach>\n'
        '<parallel-foreach collection="#[payload]">\n<flow-ref name="g"/>\n</parallel-foreach>\n'
        '</flow>\n<flow name="g"><logger/></flow>'
    )
    config(project, body)
    found = findings(project, "parallel-unbounded")
    assert [(f["line"], f["severity"]) for f in found] == [(4, "warning"), (13, "warning")]
    assert "maxConcurrency" in found[0]["message"]


def test_a_scheduler_without_disallow_concurrent_execution_is_a_warning(project):
    strategy = "<scheduling-strategy><fixed-frequency frequency='1000'/></scheduling-strategy>"
    body = (
        f'<flow name="a"><scheduler>{strategy}</scheduler><logger/></flow>\n'
        f'<flow name="b"><scheduler disallowConcurrentExecution="true">{strategy}</scheduler><logger/></flow>\n'
        f'<flow name="c"><scheduler disallowConcurrentExecution="false">{strategy}</scheduler><logger/></flow>\n'
        f'<flow name="d"><scheduler disallowConcurrentExecution="${{overlap}}">{strategy}</scheduler><logger/></flow>'
    )
    config(project, body)
    write(project, "src/main/resources/config.yaml", 'overlap: "true"\n')
    found = findings(project, "scheduler-overlap")
    assert [f["line"] for f in found] == [2, 4]


def test_parallel_and_scheduler_edges(project):
    body = (
        '<flow name="f" xmlns:validation="http://www.mulesoft.org/schema/mule/validation">\n'
        '<parallel-foreach collection="#[payload]">\n'
        '<parallel-foreach collection="#[payload]" maxConcurrency="2">\n<flow-ref name="g"/>\n</parallel-foreach>\n'
        "</parallel-foreach>\n"
        '<parallel-foreach collection="#[payload]">\n<validation:is-true config-ref="v" expression="#[true]"/>\n'
        "</parallel-foreach>\n"
        '<parallel-foreach collection="#[payload]" xmlns:crypto="http://www.mulesoft.org/schema/mule/crypto">\n'
        '<crypto:pgp-encrypt config-ref="c"/>\n</parallel-foreach>\n'
        '<parallel-foreach collection="#[payload]">\n<logger/>\n</parallel-foreach>\n<flow-ref name="g"/>\n'
        '</flow>\n<flow name="g"><logger/></flow>\n'
        '<flow name="h" xmlns:other="urn:other"><other:scheduler/><logger/></flow>'
    )
    config(project, body)
    assert [f["line"] for f in findings(project, "parallel-unbounded")] == [3]  # the outer loop only
    assert findings(project, "scheduler-overlap") == []


def test_a_flow_ref_must_name_a_flow(project):
    config(
        project,
        '<flow name="main">\n<flow-ref name="store-ordr"/>\n<flow-ref name="Store-order"/>\n'
        '<try><flow-ref name="gone"/></try>\n</flow>\n'
        '<error-handler name="shared">\n<on-error-continue><flow-ref name="gone"/></on-error-continue>\n'
        "</error-handler>",
    )
    config(project, '<sub-flow name="store-order"><logger/></sub-flow>', "orders.xml")
    result = findings(project, "flow-ref")
    assert [(finding["severity"], finding["line"]) for finding in result] == [("error", line) for line in (3, 4, 5, 8)]
    assert "flow-ref 'store-ordr' names no flow or sub-flow" in result[0]["message"]
    assert "Similar names: 'store-order'." in result[0]["message"]
    assert "Similar" not in result[2]["message"]


def test_a_flow_ref_to_a_known_or_a_dynamic_name_is_accepted(project):
    write(project, "src/main/resources/shared.xml", f'<mule {NAMESPACES}><flow name="imported"/></mule>')
    config(project, '<sub-flow name="other-file"/>', "orders.xml")
    names = ["main", "other-file", "imported", "${target}", "#[vars.flow]"]
    config(
        project,
        '<import file="shared.xml"/>\n<error-handler name="handler"/>\n<global-property name="target" value="main"/>\n'
        f'<flow name="main">{"".join(f"""<flow-ref name="{name}"/>""" for name in names)}</flow>',
    )
    assert findings(project, "flow-ref") == []


def test_a_flow_ref_to_another_element_or_with_text_before_an_expression_is_reported(project):
    config(
        project,
        '<error-handler name="handler"/>\n<flow name="main">\n<flow-ref name="handler"/>\n'
        '<flow-ref name="to-#[vars.flow]"/>\n</flow>',
    )
    result = findings(project, "flow-ref")
    assert [(finding["severity"], finding["line"]) for finding in result] == [("error", 4), ("error", 5)]
    assert "is not a flow or sub-flow" in result[0]["message"]
    assert "the build stops" in result[1]["message"]


def test_a_flow_ref_is_not_judged_when_a_file_cannot_be_read(project):
    config(project, '<import file="gone.xml"/>\n<flow name="main"><flow-ref name="from-gone"/></flow>')
    assert findings(project, "flow-ref") == []


COPIES = """<build><plugins><plugin><artifactId>maven-dependency-plugin</artifactId><configuration>
<artifactItems><artifactItem>{}</artifactItem></artifactItems></configuration></plugin></plugins></build></project>"""


@pytest.mark.parametrize(
    ("written", "severity"),
    [
        ("<outputDirectory>src/main/mule/</outputDirectory>", "warning"),
        ("<outputDirectory>${project.basedir}/src/main/mule/common</outputDirectory>", "warning"),
        ("<unzip src='a.zip' dest='src/main/mule'/>", "warning"),
        ("<outputDirectory>src/main/resources</outputDirectory>", "error"),
        ("<directory>src/main/mule</directory>", "error"),
    ],
)
def test_a_flow_can_come_from_a_file_that_the_build_writes(project, written, severity):
    pom = project / "pom.xml"
    pom.write_text(re.sub(r"</project>\s*$", COPIES.format(written), pom.read_text()), encoding="utf-8")
    config(
        project,
        '<flow name="main">\n<flow-ref name="audit"/><flow-ref name="notify"/>\n<flow-ref name="audit"/></flow>',
    )
    found = findings(project, "flow-ref")
    assert [f["severity"] for f in found] == ([severity] if severity == "warning" else [severity] * 3)
    if severity == "warning":
        assert "2 flow-ref targets name no flow" in found[0]["message"]
        assert "audit, notify" in found[0]["message"]


def test_a_flow_can_come_from_a_parent_that_is_not_local(project, monkeypatch):
    monkeypatch.setattr(mule_lint, "missing_parent", lambda project: "com.example:parent:1.0.0")
    config(project, '<flow name="main"><flow-ref name="audit"/></flow>')
    [finding] = findings(project, "flow-ref")
    assert finding["severity"] == "warning"
    assert "parent POM com.example:parent:1.0.0 is not in the local Maven repository" in finding["message"]


API_FLOW = '<flow name="api-main">\n<http:listener config-ref="listener" path="/api/*"/>\n<logger/>\n</flow>'


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(API_FLOW, None, id="flow with a listener"),
        pytest.param(
            '<flow name="api-main">\n<logger/>\n</flow>', "a flow without an http:listener source", id="no listener"
        ),
        pytest.param('<sub-flow name="api-main">\n<logger/>\n</sub-flow>', "a sub-flow", id="sub-flow"),
        pytest.param('<flow name="other">\n<logger/>\n</flow>', "no flow", id="missing flow"),
    ],
)
def test_autodiscovery_must_name_the_flow_with_the_listener(project, body, expected):
    config(project, f'<api-gateway:autodiscovery apiId="1" flowRef="api-main"/>\n{body}')
    result = findings(project, "autodiscovery-flow")
    if expected is None:
        assert result == []
    else:
        [finding] = result
        assert (finding["severity"], finding["line"]) == ("error", 2)
        assert f"flowRef 'api-main' names {expected}" in finding["message"]


def test_autodiscovery_with_an_unreadable_import_skips_only_a_missing_flow(project):
    config(
        project,
        '<import file="gone.xml"/>\n<api-gateway:autodiscovery apiId="1" flowRef="from-gone"/>\n'
        '<api-gateway:autodiscovery apiId="2" flowRef="helper"/>\n<sub-flow name="helper">\n<logger/>\n</sub-flow>',
    )
    [finding] = findings(project, "autodiscovery-flow")
    assert finding["line"] == 4
    assert "flowRef 'helper' names a sub-flow" in finding["message"]


@pytest.mark.parametrize("target", ["${api.flow}", "#[vars.flow]"])
def test_autodiscovery_with_an_expression_or_placeholder_is_not_checked(project, target):
    config(
        project,
        f'<api-gateway:autodiscovery apiId="1" flowRef="{target}"/>\n<global-property name="api.flow" value="x"/>',
    )
    assert findings(project, "autodiscovery-flow") == []


def test_a_property_set_by_the_deployment_in_the_pom_is_one_warning_that_names_it(project):
    pom = project / "pom.xml"
    text = pom.read_text(encoding="utf-8").replace(
        "<extensions>true</extensions>",
        "<extensions>true</extensions><configuration><runtimeFabricDeployment><properties><apiID>${MULE_API_ID}"
        "</apiID></properties><secureProperties><anypoint.platform.client_secret>${S}</anypoint.platform.client_secret>"
        "</secureProperties></runtimeFabricDeployment></configuration>",
        1,
    )
    pom.write_text(text, encoding="utf-8")
    config(
        project,
        '<flow name="a">\n<logger message="${apiID} ${anypoint.platform.client_secret} ${other.key}"/>\n</flow>',
    )
    result = findings(project, "property")
    assert len(result) == 2
    assert result[0]["message"].startswith(
        "2 properties are not defined in a property file, a global-property or a built-in property, but set by "
        "the deployment in pom.xml (runtimeFabricDeployment): anypoint.platform.client_secret, apiID."
    )
    assert result[1]["message"].startswith("Property 'other.key' is not defined")


@pytest.mark.parametrize(
    ("attributes", "reported"),
    [
        pytest.param("", True, id="missing"),
        pytest.param(' producerAck="NONE"', True, id="none"),
        pytest.param(' producerAck="ALL"', False, id="all"),
        pytest.param(' producerAck="LEADER_ONLY"', True, id="leader"),
        pytest.param(' producerAck="${kafka.ack}"', False, id="placeholder"),
    ],
)
def test_a_kafka_producer_without_ack_all_is_a_warning(project, attributes, reported):
    kafka_producer(project, attributes)
    result = findings(project, "kafka-producer-ack")
    assert [(f["line"], f["severity"]) for f in result] == ([(3, "warning")] if reported else [])


def test_the_message_names_the_loss_of_the_value_in_use(project):
    kafka_producer(project, ' producerAck="LEADER_ONLY"')
    [finding] = findings(project, "kafka-producer-ack")
    assert "With LEADER_ONLY, a record is lost when the leader fails" in finding["message"]
    assert "With NONE" not in finding["message"]


@pytest.mark.parametrize(
    ("required", "attributes", "reported"),
    [
        pytest.param("LEADER_ONLY", ' producerAck="LEADER_ONLY"', False, id="leader allowed"),
        pytest.param("LEADER_ONLY", "", True, id="missing under leader"),
        pytest.param("NONE", "", False, id="check off"),
    ],
)
def test_the_team_conventions_set_the_required_producer_ack(project, required, attributes, reported):
    write(project, "mule-conventions.yaml", f"version: 1\nmessaging:\n  kafka-producer-ack: {required}\n")
    kafka_producer(project, attributes)
    result = findings(project, "kafka-producer-ack")
    assert len(result) == (1 if reported else 0)
    if reported:
        assert f'require producerAck="{required}"' in result[0]["message"]


def kafka_producer(project: Path, attributes: str) -> None:
    config(
        project,
        f'<kafka:producer-config name="out" {KAFKA_NAMESPACE}>\n'
        f"<kafka:producer-plaintext-connection{attributes}>\n"
        '<kafka:bootstrap-servers><kafka:bootstrap-server value="localhost:9092"/></kafka:bootstrap-servers>\n'
        "</kafka:producer-plaintext-connection>\n</kafka:producer-config>\n"
        f'<kafka:consumer-config name="in" {KAFKA_NAMESPACE}>\n<kafka:consumer-plaintext-connection groupId="g">\n'
        '<kafka:bootstrap-servers><kafka:bootstrap-server value="localhost:9092"/></kafka:bootstrap-servers>\n'
        "</kafka:consumer-plaintext-connection>\n</kafka:consumer-config>",
    )


@pytest.mark.parametrize(
    ("expression", "field"),
    [
        ("error['muleMessage'].payload", "muleMessage"),
        ("error.'errors'", "errors"),
        ('error?."muleMessage"', "muleMessage"),
        ("error['childErrors'][0]['muleMessage']", "muleMessage"),
        ("error.childErrors.'errors'", "errors"),
        ("'Failed: $(error.muleMessage.payload.message)'", "muleMessage"),
        ("'Failed: $(vars.t default 'x') error.errors'", None),
        ("payload.failures map ((error) -> error.errors)", None),
        ("payload.failures map (error, i) -> {n: i, d: error.errors}", None),
        ("do { var error = payload --- error.errors }", None),
        ("do { fun f(error: Object) = error.errors --- f(payload) }", None),
        ("payload.l map ((item) -> error.errors)", "errors"),
        ("error['errorMessage']", None),
        ("error['errorsText']", None),
        ("vars.error['errors']", None),
        ("vars['error']['errors']", None),
        ("'error[errors]'", None),
    ],
)
def test_quoted_selectors_of_internal_error_fields_are_read(project, expression, field):
    config(project, f"<flow name=\"f\"><logger message='#[{expression.replace(chr(39), '&apos;')}]'/></flow>")
    found = findings(project, "error-field")
    assert [f["message"].split(" ")[0] for f in found] == ([f"error.{field}"] if field else [])


def test_internal_error_fields_are_errors(project):
    config(
        project,
        '<flow name="a">\n<set-payload value="#[error.muleMessage.attributes.statusCode]"/>\n'
        '<set-payload value="#[sizeOf(error.errors)]"/>\n'
        '<set-payload value="#[error.suppressedErrors[0].muleMessage.payload]"/>\n'
        '<set-payload value="#[error.errorMessage.attributes.statusCode ++ &quot;error.muleMessage&quot;]"/>\n'
        '<set-payload value="#[vars.error.errors default []]"/>\n</flow>',
    )
    result = findings(project, "error-field")
    assert [(f["line"], f["severity"], f["message"].split(" is an")[0]) for f in result] == [
        (3, "error", "error.muleMessage"),
        (4, "error", "error.errors"),
        (5, "error", "error.muleMessage"),
    ]
    assert "Write error.errorMessage." in result[0]["message"]
    assert "Write error.childErrors." in result[1]["message"]


@pytest.mark.parametrize(
    ("pattern", "problems"),
    [
        pytest.param("YYYY-MM-dd", ["week-based year"], id="week year"),
        pytest.param("YYYY-'W'ww", [], id="week year with week"),
        pytest.param("hh:mm:ss", ["1 to 12"], id="hour without am pm"),
        pytest.param("hh:mm a", [], id="hour with am pm"),
        pytest.param("yyyy-MM-DD", ["day of the year"], id="day of year"),
        pytest.param("yyyy-MM-ddTHH:mm:ss", ["Unknown pattern letter: T"], id="unquoted T"),
        pytest.param("yyyy-MM-dd'T'HH:mm:ss", [], id="quoted T"),
        pytest.param("YYYY-MM-dd'T'HH:mm:ss", ["week-based year"], id="week year with quoted T"),
        pytest.param("yyyy-MM-dd'T'hh:mm:ss", ["1 to 12"], id="hour of 12 with quoted T"),
        pytest.param("yyyy-mm-dd", ["m is the minute"], id="minute as month"),
        pytest.param("mm/dd/yyyy", ["m is the minute"], id="minute as month, first"),
        pytest.param("dd/mm/yyyy HH:mm", ["m is the minute"], id="minute as month and as minute"),
        pytest.param("yyyymmdd", ["m is the minute"], id="minute as month without separators"),
        pytest.param("yyyy-mm-dd'T'HH:mm:ss", ["m is the minute"], id="minute as month with quoted T"),
        pytest.param("HH:MM:ss", ["M is the month"], id="month as minute"),
        pytest.param("yyyy-MM-dd HH:MM", ["M is the month"], id="month as minute at the end"),
        pytest.param("yyyyMMddHHMMss", ["M is the month"], id="month as minute without separators"),
        pytest.param("yyyy-MM-dd HH:mm:ss.SSSXXX", [], id="month and minute"),
        pytest.param("yyyyMMddHHmmss", [], id="month and minute without separators"),
        pytest.param("dd/MM/yyyy HH:mm", [], id="day first"),
        pytest.param("HH:mm dd.MM.yyyy", [], id="time first"),
        pytest.param("HHmm", [], id="hour and minute"),
        pytest.param("mm:ss", [], id="minute and second"),
        pytest.param("dd HH:mm", [], id="day and time"),
        pytest.param("dd mm:ss", [], id="day, minute and second"),
        pytest.param("yyyy-MM", [], id="year and month"),
        pytest.param("HH 'h' MMM d", [], id="hour before the month"),
        pytest.param("d LLL yyyy HH:mm", [], id="month alone"),
        pytest.param("0.00 h", [], id="number with a unit"),
        pytest.param("#,##0.00", [], id="number format"),
    ],
)
def test_date_patterns_whose_letters_mislead_are_warnings(project, pattern, problems):
    config(
        project,
        f'<flow name="a">\n<set-payload value="#[now() as String {{format: &quot;{pattern}&quot;}}]"/>\n</flow>',
    )
    result = findings(project, "date-pattern")
    if not problems:
        assert result == []
        return
    [finding] = result
    assert (finding["line"], finding["severity"]) == (3, "warning")
    assert all(text in finding["message"] for text in problems)


def test_a_date_pattern_in_a_string_or_a_dwl_file_is_read_only_as_code(project):
    write(project, "src/main/resources/dates.dwl", '%dw 2.0\noutput json\n---\n{a: now() as String {format: "YYYY"}}\n')
    config(project, '<flow name="a">\n<set-payload value="#[&quot;format: \'YYYY\'&quot;]"/>\n</flow>')
    assert [(f["file"], f["line"]) for f in findings(project, "date-pattern")] == [("src/main/resources/dates.dwl", 4)]


@pytest.mark.parametrize(
    ("artifact", "severity"),
    [
        pytest.param('{"minMuleVersion": "4.9.0"}', "error", id="mule 4.9"),
        pytest.param('{"minMuleVersion": "4.5.0", "javaSpecificationVersions": ["17"]}', "error", id="java 17 only"),
        pytest.param('{"minMuleVersion": "4.6.0", "javaSpecificationVersions": ["1.8", "17"]}', "warning", id="java 8"),
        pytest.param('{"minMuleVersion": "4.5.0"}', "warning", id="no java version"),
    ],
)
def test_an_internal_error_field_is_an_error_only_when_the_application_needs_java_17(project, artifact, severity):
    write(project, "mule-artifact.json", artifact)
    config(project, '<flow name="a">\n<set-payload value="#[error.muleMessage.payload]"/>\n</flow>')
    assert [f["severity"] for f in findings(project, "error-field")] == [severity]


@pytest.mark.parametrize(
    "script",
    [
        pytest.param('{format: "HTML", report: "hourly"}', id="object key"),
        pytest.param('payload as Number {format: "#,##0.00 h"}', id="number"),
    ],
)
def test_a_format_that_is_no_date_coercion_is_not_reported(project, script):
    config(project, f'<flow name="a">\n<set-payload value="#[{script.replace(chr(34), "&quot;")}]"/>\n</flow>')
    assert findings(project, "date-pattern") == []


def test_a_date_pattern_in_single_quotes_and_after_other_properties_is_read(project):
    config(
        project,
        "<flow name=\"a\">\n<set-payload value=\"#[now() as String {locale: 'en', format: 'YYYY'}]\"/>\n</flow>",
    )
    assert len(findings(project, "date-pattern")) == 1


def test_an_internal_field_through_a_multi_value_selector_is_reported(project):
    config(project, '<flow name="a">\n<set-payload value="#[error.childErrors.muleMessage]"/>\n</flow>')
    assert len(findings(project, "error-field")) == 1


def test_supported_java_versions_count_as_java_versions(project):
    write(project, "mule-artifact.json", '{"minMuleVersion": "4.6.0", "supportedJavaVersions": ["17"]}')
    config(project, '<flow name="a">\n<set-payload value="#[error.muleMessage]"/>\n</flow>')
    assert [f["severity"] for f in findings(project, "error-field")] == ["error"]


KAFKA_FLOW = (
    f'<kafka:consumer-config name="in" {KAFKA_NAMESPACE}>\n'
    '<kafka:consumer-plaintext-connection groupId="g" maximumPollingInterval="${{poll.interval}}"{unit}>\n'
    '<kafka:bootstrap-servers><kafka:bootstrap-server value="localhost:9092"/></kafka:bootstrap-servers>\n'
    "</kafka:consumer-plaintext-connection>\n</kafka:consumer-config>\n"
    '<http:request-config name="slow" responseTimeout="{config_timeout}"/>\n'
    f'<flow name="consume">\n<kafka:message-listener config-ref="in" {KAFKA_NAMESPACE}/>\n'
    '<flow-ref name="call"/>\n</flow>\n'
    '<sub-flow name="call">\n<http:request config-ref="slow" method="GET" path="/"{request_timeout}/>\n</sub-flow>'
)


@pytest.mark.parametrize(
    ("unit", "config_timeout", "request_timeout", "reported"),
    [
        pytest.param("", "12000", "", True, id="config timeout over 5 seconds"),
        pytest.param("", "4000", "", False, id="config timeout under"),
        pytest.param("", "4000", ' responseTimeout="${call.timeout}"', True, id="request timeout from properties"),
        pytest.param(' maximumPollingIntervalTimeUnit="MINUTES"', "12000", "", False, id="interval in minutes"),
    ],
)
def test_a_request_timeout_longer_than_the_kafka_poll_interval_is_a_warning(
    project, unit, config_timeout, request_timeout, reported
):
    write(project, "src/main/resources/kafka.yaml", 'poll:\n  interval: "5"\ncall:\n  timeout: "9000"\n')
    body = KAFKA_FLOW.format(unit=unit, config_timeout=config_timeout, request_timeout=request_timeout)
    config(project, '<configuration-properties file="kafka.yaml"/>\n' + body)
    result = findings(project, "kafka-poll-timeout")
    assert len(result) == (1 if reported else 0)
    if reported:
        assert result[0]["severity"] == "warning"
        assert "maximumPollingInterval of 5 s" in result[0]["message"]


def test_a_request_with_the_default_timeout_is_not_judged(project):
    body = KAFKA_FLOW.format(unit="", config_timeout="", request_timeout="").replace(' responseTimeout=""', "")
    config(project, body.replace("${poll.interval}", "5"))
    assert findings(project, "kafka-poll-timeout") == []


@pytest.mark.parametrize(
    ("setting", "request_config", "attribute", "expected"),
    [
        pytest.param(None, '<http:request-config name="c"/>', "", "has no responseTimeout", id="missing"),
        pytest.param(None, '<http:request-config name="c" responseTimeout="${t}"/>', "", None, id="from property"),
        pytest.param(
            None, '<http:request-config name="c"/>', ' responseTimeout="5000"', "written in the", id="literal"
        ),
        pytest.param(
            "literal", '<http:request-config name="c"/>', ' responseTimeout="5000"', None, id="literal allowed"
        ),
        pytest.param("default", '<http:request-config name="c"/>', "", None, id="check off"),
        pytest.param(
            None,
            '<configuration defaultResponseTimeout="${t}"/>\n<http:request-config name="c"/>',
            "",
            None,
            id="global default",
        ),
        pytest.param(None, "", "", None, id="configuration from a library"),
    ],
)
def test_an_http_request_without_the_teams_timeout_is_a_warning(project, setting, request_config, attribute, expected):
    if setting:
        write(project, "mule-conventions.yaml", f"version: 1\nresilience:\n  http-timeout: {setting}\n")
    config(
        project,
        f'{request_config}\n<flow name="a">\n<http:request config-ref="c" method="GET" path="/"{attribute}/>\n</flow>',
    )
    result = findings(project, "http-timeout")
    if expected is None:
        assert result == []
    else:
        [finding] = result
        assert finding["severity"] == "warning"
        assert expected in finding["message"]
        whose = "the team's conventions" if setting else "the default conventions of this plugin"
        assert f"; {whose} ask for an explicit timeout" in finding["message"]


@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        pytest.param('<http:request config-ref="c" method="GET" path="/"/>', "every error", id="get"),
        pytest.param('<logger/><http:request config-ref="c" method="POST" path="/"/>', "lost its connect", id="post"),
        pytest.param(
            '<try><http:request config-ref="c" method="POST" path="/"/><error-handler>'
            '<on-error-continue type="HTTP:BAD_REQUEST"><logger/></on-error-continue></error-handler></try>',
            None,
            id="filtered",
        ),
        pytest.param('<try><http:request config-ref="c" path="/"/></try>', "every error", id="a try without a handler"),
        pytest.param(
            '<try><http:request config-ref="c" path="/"/><error-handler><on-error-propagate/></error-handler></try>',
            "every error",
            id="a try that only passes the error on",
        ),
        pytest.param(
            '<try><http:request config-ref="c" path="/"/><error-handler ref="shared"/></try>',
            None,
            id="a shared handler",
        ),
        pytest.param(
            '<http:request config-ref="c" method="GET" path="/"><http:response-validator>'
            '<http:success-status-code-validator values="200..499"/></http:response-validator></http:request>',
            None,
            id="own validator",
        ),
        pytest.param('<flow-ref name="call"/>', None, id="flow-ref"),
    ],
)
def test_a_retry_of_every_error_of_a_request_is_a_warning(project, scope, expected):
    config(
        project,
        '<http:request-config name="c"/>\n<flow name="a">\n'
        f'<until-successful maxRetries="2">{scope}</until-successful>\n</flow>\n'
        '<sub-flow name="call"><logger/></sub-flow>',
    )
    result = findings(project, "retry-unfiltered")
    if expected is None:
        assert result == []
    else:
        [finding] = result
        assert (finding["line"], finding["severity"]) == (4, "warning")
        assert expected in finding["message"]


def test_a_kafka_listener_with_a_consumer_from_elsewhere_or_an_async_call_is_not_judged(project):
    write(project, "src/main/resources/kafka.yaml", 'poll:\n  interval: "5"\ncall:\n  timeout: "9000"\n')
    body = KAFKA_FLOW.format(unit="", config_timeout="12000", request_timeout="")
    unknown = body.replace('<kafka:message-listener config-ref="in"', '<kafka:message-listener config-ref="other"')
    config(project, '<configuration-properties file="kafka.yaml"/>\n' + unknown)
    assert findings(project, "kafka-poll-timeout") == []
    in_async = body.replace('<flow-ref name="call"/>', '<async><flow-ref name="call"/></async>')
    config(project, '<configuration-properties file="kafka.yaml"/>\n' + in_async)
    assert findings(project, "kafka-poll-timeout") == []


def test_the_listener_interval_keeps_its_own_unit(project):
    write(project, "src/main/resources/kafka.yaml", 'poll:\n  interval: "5"\ncall:\n  timeout: "9000"\n')
    body = KAFKA_FLOW.format(
        unit=' maximumPollingIntervalTimeUnit="MINUTES"', config_timeout="12000", request_timeout=""
    )
    body = body.replace(
        '<kafka:message-listener config-ref="in"', '<kafka:message-listener config-ref="in" maximumPollingInterval="10"'
    )
    config(project, '<configuration-properties file="kafka.yaml"/>\n' + body)
    [finding] = findings(project, "kafka-poll-timeout")
    assert "maximumPollingInterval of 10 s" in finding["message"]


@pytest.mark.parametrize(
    ("body", "reported"),
    [
        pytest.param(
            '<http:request-config name="c" responseTimeout="${t}"/>\n<flow name="a">\n'
            '<http:request config-ref="${which}" method="GET" path="/"/>\n</flow>',
            False,
            id="config-ref from properties",
        ),
        pytest.param(
            '<flow name="a">\n<http:request url="https://example.com/next" method="GET"/>\n</flow>',
            True,
            id="url without configuration",
        ),
        pytest.param(
            '<http:request-config name="c" responseTimeout="#[p(\'t\')]"/>\n<flow name="a">\n'
            '<http:request config-ref="c" method="GET" path="/"/>\n</flow>',
            False,
            id="p() expression",
        ),
        pytest.param(
            '<http:request-config name="c"/>\n<error-handler name="shared">\n<on-error-continue>'
            '<http:request config-ref="c" method="POST" path="/alert"/></on-error-continue>\n</error-handler>',
            True,
            id="top-level error handler",
        ),
    ],
)
def test_http_timeouts_in_more_places(project, body, reported):
    write(project, "src/main/resources/c.yaml", 'which: "c"\nt: "5000"\n')
    config(project, '<configuration-properties file="c.yaml"/>\n' + body)
    assert len(findings(project, "http-timeout")) == (1 if reported else 0)


PROBES = Path(__file__).resolve().parent.parent / "probes"


@pytest.mark.parametrize(
    ("probe", "file"),
    [
        ("schema-mistakes", "src/main/mule/app.xml"),
        ("schema-mistakes-munit", "src/test/munit/schema-mistakes-suite.xml"),
        ("error-typeid-and-cause", "src/test/munit/typeid-and-cause-suite.xml"),
    ],
)
def test_every_mistake_that_mule_refused_in_the_probes_is_an_error(tmp_path, probe, file):
    app = tmp_path / "app"
    shutil.copytree(PROBES / probe, app)
    lines = (app / file).read_text(encoding="utf-8").splitlines()
    mistakes = [n for n, line in enumerate(lines, 1) if n > 2 and "munit:config" not in line and line != "</mule>"]
    result = findings(app, "schema")
    assert [(f["file"], f["line"], f["severity"]) for f in result] == [(file, n, "error") for n in mistakes]


@pytest.mark.parametrize("probe", ["schema-right-forms", "existing-behaviour", "mock-returns", "xml-schema"])
def test_files_that_mule_accepts_have_no_schema_finding(tmp_path, probe):
    app = tmp_path / "app"
    shutil.copytree(PROBES / probe, app)
    assert findings(app, "schema") == findings(app, "xml") == []


def test_schema_names_count_by_namespace_and_only_for_direct_children(project):
    write(
        project,
        "src/main/mule/extra.xml",
        '<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:web="http://www.mulesoft.org/schema/mule/http"\n'
        ' xmlns:d="http://www.mulesoft.org/schema/mule/documentation" xmlns:x="urn:other">\n'
        '<flow name="a"><web:request path="/" responseTimeoutUnit="SECONDS" d:mediaType="x"/></flow>\n'
        '<flow name="b"><x:request responseTimeoutUnit="SECONDS"/><x:consumer-connection/></flow>\n'
        '<flow name="c"><try><logger/><error-handler/></try><logger/><error-handler/></flow>\n'
        '<sub-flow name="d"><try><logger/><error-handler/></try></sub-flow>\n'
        "<flow name='e'><web:request path='/'><web:headers/><error-mapping/>"
        "<web:body/><web:body/></web:request></flow>\n"
        "</mule>\n",
    )
    result = findings(project, "schema")
    assert [(f["line"], f["message"].split(",")[0]) for f in result] == [
        (3, "http:request has no attribute responseTimeoutUnit"),
        (7, "http:body stands after http:headers"),
    ]


def test_a_null_cause_next_to_a_type_is_accepted(project):
    tools = 'xmlns:munit-tools="http://www.mulesoft.org/schema/mule/munit-tools"'
    causes = ('cause="#[null]"', 'cause="#[output application/java --- null]"', "")
    errors = "".join(f'<munit-tools:error typeId="HTTP:NOT_FOUND" {cause}/>' for cause in causes)
    write(project, "src/test/munit/a-suite.xml", f"<mule {NAMESPACES} {tools}>{errors}</mule>")
    assert findings(project, "schema") == []


@pytest.mark.parametrize("cause", ["null", "#[vars.is_null]", "#['null']", ""])
def test_another_cause_next_to_a_type_is_an_error(project, cause):
    tools = 'xmlns:munit-tools="http://www.mulesoft.org/schema/mule/munit-tools"'
    error = f'<munit-tools:error typeId="HTTP:NOT_FOUND" cause="{cause}"/>'
    write(project, "src/test/munit/a-suite.xml", f"<mule {NAMESPACES} {tools}>{error}</mule>")
    assert len(findings(project, "schema")) == 1


def test_a_broken_test_suite_does_not_stop_the_other_rules(project):
    write(project, "src/test/munit/broken-suite.xml", "<mule><flow></mule>")
    config(project, '<flow name="a"><http:request config-ref="none" path="/"/></flow>')
    result = mule_lint.lint(project)
    assert result["complete"] is True
    assert [f["file"] for f in findings(project, "xml")] == ["src/test/munit/broken-suite.xml"]
    assert len(findings(project, "config-ref")) == 1


def test_the_mocks_and_events_that_the_probe_measured(tmp_path):
    app = tmp_path / "app"
    shutil.copytree(PROBES / "event-and-target-mocks", app)
    lost = [f["message"].split("'")[1] for f in findings(app, "event-before-spy")]
    assert lost == [
        "event-before-spy-is-lost",
        "event-before-mock-and-spy-is-lost",
        "event-before-spy-in-execution-is-lost",
    ]
    mocks = [f["message"].split(" returns")[0] for f in findings(app, "mock-target")]
    assert mocks == [
        'The mock of http:request with doc:name="Get order"',
        'The mock of flow-ref with doc:name="Fetch order"',
    ]


MUNIT = (
    'xmlns:munit="http://www.mulesoft.org/schema/mule/munit" '
    'xmlns:munit-tools="http://www.mulesoft.org/schema/mule/munit-tools"'
)
SET_EVENT = "<munit:set-event><munit:payload value=\"#['x']\"/></munit:set-event>"
SPY = '<munit-tools:spy processor="http:request"/>'


@pytest.mark.parametrize(
    ("behavior", "execution", "lost"),
    [
        pytest.param(SET_EVENT + SPY, '<flow-ref name="f"/>', True, id="before the spy"),
        pytest.param(SET_EVENT, SPY + '<flow-ref name="f"/>', True, id="spy in the execution"),
        pytest.param(SPY + SET_EVENT, '<flow-ref name="f"/>', False, id="after the spy"),
        pytest.param(SET_EVENT + SPY, SET_EVENT + '<flow-ref name="f"/>', False, id="set again"),
        pytest.param(SET_EVENT + SPY, '<set-payload value="x"/><flow-ref name="f"/>', False, id="payload set again"),
        pytest.param("", SET_EVENT + '<flow-ref name="f"/>' + SPY, False, id="used before the spy"),
        pytest.param(
            '<munit:set-event><munit:variables><munit:variable key="a" value="#[1]"/></munit:variables>'
            "</munit:set-event>" + SPY,
            '<flow-ref name="f"/>',
            False,
            id="only variables",
        ),
        pytest.param(f"<try>{SET_EVENT}</try>" + SPY, '<flow-ref name="f"/>', False, id="inside another scope"),
    ],
)
def test_an_event_that_a_spy_clears(project, behavior, execution, lost):
    test = (
        f'<munit:test name="t"><munit:behavior>{behavior}</munit:behavior>'
        f"<munit:execution>{execution}</munit:execution></munit:test>"
    )
    write(project, "src/test/munit/a-suite.xml", f"<mule {NAMESPACES} {MUNIT}>{test}{test}</mule>")
    assert len(findings(project, "event-before-spy")) == (2 if lost else 0)


WITH_TARGET = (
    '<http:request xmlns:doc="http://www.mulesoft.org/schema/mule/documentation" '
    'doc:name="Get" config-ref="c" path="/" target="order"/>'
)
PAYLOAD = '<munit-tools:payload value="#[1]"/>'
VARIABLES = '<munit-tools:variables><munit-tools:variable key="order" value="#[1]"/></munit-tools:variables>'


@pytest.mark.parametrize(
    ("processors", "name", "returned", "reported"),
    [
        pytest.param(WITH_TARGET, "Get", PAYLOAD, True, id="payload only"),
        pytest.param(WITH_TARGET, "Get", PAYLOAD + VARIABLES, False, id="payload and variable"),
        pytest.param(WITH_TARGET, "Get", '<munit-tools:error typeId="HTTP:TIMEOUT"/>', False, id="error"),
        pytest.param(WITH_TARGET, "Get", "", False, id="returns nothing"),
        pytest.param(WITH_TARGET, "Other", PAYLOAD, False, id="matches nothing"),
        pytest.param(WITH_TARGET, "#['Get']", PAYLOAD, True, id="text in an expression"),
        pytest.param(WITH_TARGET, "#[ 'Other' ]", PAYLOAD, False, id="other text in an expression"),
        pytest.param(WITH_TARGET, "#['G' ++ 'et']", PAYLOAD, False, id="expression"),
        pytest.param(WITH_TARGET, "#['$(vars.name)']", PAYLOAD, False, id="interpolation"),
        pytest.param(WITH_TARGET.replace('"Get"', '"${name}"'), "Get", PAYLOAD, False, id="only a placeholder name"),
        pytest.param(
            WITH_TARGET.replace("http:request", 'w:request xmlns:w="urn:w"'),
            "Get",
            PAYLOAD,
            False,
            id="same name in another module",
        ),
        pytest.param(WITH_TARGET.replace(' target="order"', ""), "Get", PAYLOAD, False, id="no target"),
        pytest.param(
            WITH_TARGET + WITH_TARGET.replace(' target="order"', ""), "Get", PAYLOAD, False, id="one without target"
        ),
        pytest.param(
            WITH_TARGET + WITH_TARGET.replace('"Get"', '"${name}"').replace(' target="order"', ""),
            "Get",
            PAYLOAD,
            False,
            id="placeholder name",
        ),
    ],
)
def test_a_mock_that_leaves_the_target_variable_unset(project, processors, name, returned, reported):
    config(project, f'<flow name="f">{processors}</flow>')
    mock = (
        '<munit-tools:mock-when processor="http:request"><munit-tools:with-attributes>'
        f'<munit-tools:with-attribute attributeName="doc:name" whereValue="{name}"/></munit-tools:with-attributes>'
        f"<munit-tools:then-return>{returned}</munit-tools:then-return></munit-tools:mock-when>"
    )
    test = f'<munit:test name="t"><munit:behavior>{mock}</munit:behavior></munit:test>'
    write(project, "src/test/munit/a-suite.xml", f"<mule {NAMESPACES} {MUNIT}>\n{test}</mule>")
    found = findings(project, "mock-target")
    assert [f["line"] for f in found] == ([2] if reported else [])
    assert all('key="order"' in f["message"] for f in found)


def test_a_mock_that_can_be_for_a_flow_of_the_suite_is_not_judged(project):
    config(project, f'<flow name="f">{WITH_TARGET}</flow>')
    mock = (
        f'<munit-tools:mock-when processor="http:request"><munit-tools:then-return>{PAYLOAD}</munit-tools:then-return>'
    )
    helper = '<flow name="helper"><http:request config-ref="c" path="/"/></flow>'
    for body, count in ((mock + "</munit-tools:mock-when>", 1), (mock + "</munit-tools:mock-when>" + helper, 0)):
        write(project, "src/test/munit/a-suite.xml", f"<mule {NAMESPACES} {MUNIT}>{body}</mule>")
        assert len(findings(project, "mock-target")) == count


def test_a_mock_for_two_targets_names_both(project):
    config(project, f'<flow name="f">{WITH_TARGET}{WITH_TARGET.replace("order", "price")}</flow>')
    mock = (
        f'<munit-tools:mock-when processor="http:request"><munit-tools:then-return>{PAYLOAD}</munit-tools:then-return>'
    )
    write(project, "src/test/munit/a-suite.xml", f"<mule {NAMESPACES} {MUNIT}>{mock}</munit-tools:mock-when></mule>")
    [finding] = findings(project, "mock-target")
    assert 'the processor has target="order" or target="price"' in finding["message"]


@pytest.mark.parametrize(
    ("options", "path"),
    [
        (r"-Xmx1g -Dmaven.repo.local=C:\Users\me\m2", r"C:\Users\me\m2"),
        (r"-Dmaven.repo.local=C:\Users\O'Brien\m2 -Xmx1g", r"C:\Users\O'Brien\m2"),
        (r'"-Dmaven.repo.local=C:\my repo\m2"', r"C:\my repo\m2"),
        (r'-Dmaven.repo.local="\\server\my share\m2"', r"\\server\my share\m2"),
    ],
)
def test_a_repository_path_in_maven_opts_on_windows(options, path):
    assert f"-Dmaven.repo.local={path}" in project_files.split_options(options, windows=True)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        pytest.param("version: 1\nresilience:\n  http-timeout: never\n", "http-timeout", id="a wrong value"),
        pytest.param("a: [1\n", "line 1", id="no YAML"),
    ],
)
def test_an_invalid_team_file_is_one_warning(project, text, problem):
    write(project, "mule-conventions.yaml", text)
    [finding] = mule_lint.lint(project)["findings"]
    assert (finding["rule"], finding["severity"], finding["file"]) == (
        "conventions-invalid",
        "warning",
        "mule-conventions.yaml",
    )
    assert problem in finding["message"]
    assert str(project) not in finding["message"]
    write(project, "mule-conventions.yaml", "version: 1\n")
    assert mule_lint.lint(project)["findings"] == []


def test_an_invalid_team_file_in_the_parent_folder_is_a_warning_without_a_file(project):
    write(project.parent, "mule-conventions.yaml", "a: 1\n")
    [finding] = mule_lint.lint(project)["findings"]
    assert finding["file"] is None
    assert "The team's ../mule-conventions.yaml is not valid" in finding["message"]


SET_AND_READ = '<flow name="f"><set-variable variableName="{set}" value="1"/><set-payload value="#[{read}]"/></flow>'


@pytest.mark.parametrize(
    ("name", "read"),
    [
        pytest.param("customerId", "vars.custmerId", id="a letter left out"),
        pytest.param("customerId", "vars.cutsomerId default 0", id="two letters swapped, with a default"),
        pytest.param("customerId", '"ID $(vars.customerIdd)"', id="in an interpolation"),
        pytest.param("customerId", "vars['costumerID'].x", id="in brackets, with another case"),
        pytest.param("item", "vars.items", id="one more letter"),
    ],
)
def test_a_variable_that_nothing_sets_with_a_similar_name_is_a_warning(project, name, read):
    config(project, SET_AND_READ.format(set=name, read=read.replace('"', "&quot;")))
    [finding] = findings(project, "variable-unknown")
    assert (finding["severity"], finding["line"]) == ("warning", 2)
    assert f"The project sets {name}: write that name" in finding["message"]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(SET_AND_READ.format(set="CustomerId", read="vars.customerId"), id="another case"),
        pytest.param(SET_AND_READ.format(set="customerId", read="vars.orderNumber"), id="no similar name"),
        pytest.param(SET_AND_READ.format(set="address1", read="vars.address2"), id="another number"),
        pytest.param(SET_AND_READ.format(set="id", read="vars.ip"), id="a short name"),
        pytest.param(SET_AND_READ.format(set="#[payload.name]", read="vars.x"), id="a name from an expression"),
        pytest.param(SET_AND_READ.format(set="items", read="payload.vars.item"), id="a field with the name vars"),
        pytest.param(SET_AND_READ.format(set="items", read="'vars.item'"), id="in a text"),
        pytest.param(
            SET_AND_READ.format(set="items", read="do { fun f(vars) = vars.item --- f({item: 1}) }"),
            id="a parameter with the name vars",
        ),
        pytest.param(
            '<flow name="f"><http:request path="/" target="item"/><set-variable variableName="items" value="1"/>'
            '<set-payload value="#[vars.item]"/></flow>',
            id="a target",
        ),
        pytest.param(
            '<flow name="f"><foreach counterVariableName="count"><logger message="#[vars.count]"/></foreach>'
            '<set-variable variableName="counts" value="#[vars.counter]"/></flow>',
            id="a counter",
        ),
        pytest.param(
            '<flow name="get:\\orders\\(orderId):api-config"><set-variable variableName="orderIds" value="1"/>'
            '<set-payload value="#[vars.orderId]"/></flow>',
            id="a URI parameter of APIkit",
        ),
        pytest.param(
            '<flow name="f"><flow-ref name="in-a-library"/><set-variable variableName="items" value="1"/>'
            '<set-payload value="#[vars.item]"/></flow>',
            id="a flow that is not in the project",
        ),
        pytest.param(
            '<import file="library.xml"/>' + SET_AND_READ.format(set="items", read="vars.item"),
            id="an import that cannot be read",
        ),
    ],
)
def test_a_variable_that_may_be_set_is_not_reported(project, body):
    config(project, body)
    assert findings(project, "variable-unknown") == []


def test_an_unknown_variable_in_a_script_file_is_reported_once(project):
    config(project, SET_AND_READ.format(set="customerId", read="vars.custmerId"))
    write(project, "src/main/resources/map.dwl", "%dw 2.0\noutput application/json\n---\n{a: vars.custmerId}\n")
    [finding] = findings(project, "variable-unknown")
    assert finding["file"] == "src/main/mule/extra.xml"


CALL = '<http:request config-ref="c" path="/a"/>'
READ_ID = '<set-payload value="#[attributes.uriParams.id]"/>'


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param(CALL + READ_ID, id="right after it"),
        pytest.param(CALL + '<logger message="x"/><set-variable variableName="a" value="1"/>' + READ_ID, id="later"),
        pytest.param(f"<try>{CALL}</try>{READ_ID}", id="after a try"),
        pytest.param(f'<until-successful maxRetries="1">{CALL}</until-successful>{READ_ID}', id="after a retry"),
        pytest.param(f"{CALL}<async>{READ_ID}</async>", id="in an async"),
        pytest.param(f'{CALL}<choice><when expression="#[true]">{READ_ID}</when></choice>', id="in a branch"),
        pytest.param(
            f'<choice><when expression="#[true]">{CALL}</when><otherwise>{CALL}</otherwise></choice>{READ_ID}',
            id="after a request in every branch",
        ),
        pytest.param(f'<flow-ref name="call"/>{READ_ID}', id="after a flow with the request"),
        pytest.param(
            f"{CALL}<ee:transform><ee:message><ee:set-payload>%dw 2.0\n---\n{{id: attributes.uriParams.id}}"
            "</ee:set-payload></ee:message></ee:transform>",
            id="in a transform",
        ),
        pytest.param(
            f'{CALL}<http:request config-ref="c" path="/b"><http:query-params>#[attributes.uriParams]'
            "</http:query-params></http:request>",
            id="in the next request",
        ),
    ],
)
def test_attributes_of_the_listener_after_a_request_are_a_warning(project, steps):
    config(
        project,
        f'<sub-flow name="call">{CALL}</sub-flow><flow name="f"><http:listener path="/o/{{id}}"/>{steps}</flow>',
    )
    [finding] = findings(project, "attributes-lost")
    assert finding["severity"] == "warning"
    assert "attributes.uriParams is read after an http:request without a target (path" in finding["message"]


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param(READ_ID + CALL, id="before it"),
        pytest.param('<http:request config-ref="c" path="/a" target="r"/>' + READ_ID, id="with a target"),
        pytest.param(CALL + '<set-payload value="#[attributes.statusCode]"/>', id="a field of the response"),
        pytest.param(CALL + '<set-payload value="#[vars.attributes.uriParams.id]"/>', id="saved attributes"),
        pytest.param(f'<foreach collection="#[payload]">{CALL}</foreach>{READ_ID}', id="after a foreach"),
        pytest.param(f"<async>{CALL}</async>{READ_ID}", id="after an async"),
        pytest.param(f'<choice><when expression="#[true]">{CALL}</when></choice>{READ_ID}', id="one branch"),
        pytest.param(
            f'<choice><when expression="#[true]">{CALL}{READ_ID.replace("uriParams", "headers")}</when>'
            f"<otherwise>{READ_ID}</otherwise></choice>",
            id="in the other branch",
        ),
        pytest.param(
            f"{CALL}<ee:transform><ee:message><ee:set-attributes>vars.a</ee:set-attributes></ee:message></ee:transform>"
            f"{READ_ID}",
            id="attributes set again",
        ),
        pytest.param(f'{CALL}<flow-ref name="other"/>{READ_ID}', id="a flow that is not in the project"),
        pytest.param(f"{CALL}<http:other/>{READ_ID}", id="another operation"),
        pytest.param(
            f'<try>{CALL}<error-handler><on-error-continue><logger message="x"/></on-error-continue></error-handler>'
            f"</try>{READ_ID}",
            id="a try that may have failed before the response",
        ),
        pytest.param(
            f"{CALL}<error-handler><on-error-propagate>{READ_ID}</on-error-propagate></error-handler>",
            id="in the error handler",
        ),
    ],
)
def test_attributes_that_may_be_those_of_the_listener_are_not_reported(project, steps):
    config(project, f'<flow name="f"><http:listener path="/o/{{id}}"/>{steps}</flow>')
    assert findings(project, "attributes-lost") == []


def uri_request(path: str, params: Optional[str]) -> str:
    holder = "" if params is None else f"<http:uri-params>{params}</http:uri-params>"
    return f'<flow name="f"><http:request config-ref="c" path="{path}">{holder}</http:request></flow>'


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        pytest.param("#[{id: vars.id}]", "gives only id", id="another name"),
        pytest.param("#[{customerid: vars.id}]", "gives only customerid", id="another case"),
        pytest.param("#[output application/java --- {'a-b': 1, c: {customerId: 1}}]", "only a-b, c", id="nested"),
        pytest.param("#[{}]", "gives no value", id="an empty map"),
        pytest.param(None, "is missing", id="no uri-params"),
    ],
)
def test_a_uri_parameter_without_a_value_is_an_error(project, params, reason):
    config(project, uri_request("${base}/c/{customerId}", params))
    [finding] = findings(project, "uri-param")
    assert finding["severity"] == "error"
    assert "has {customerId}" in finding["message"]
    assert reason in finding["message"]


@pytest.mark.parametrize(
    ("path", "params"),
    [
        pytest.param("/c/{customerId}", "#[{customerId: vars.id, other: 1}]", id="given"),
        pytest.param("/c/{customer-id}", '#[{"customer-id": vars.id}]', id="given in quotes"),
        pytest.param("/c/{customerId}", "#[vars.params]", id="a variable"),
        pytest.param("/c/{customerId}", "#[{(vars.name): 1}]", id="a key from an expression"),
        pytest.param("/c/{customerId}", "#[{a: 1} ++ vars.params]", id="two maps"),
        pytest.param("/c/{customerId}", "#[{'$(vars.name)': 1}]", id="a key with an interpolation"),
        pytest.param("/c/${customerId}", None, id="a property"),
        pytest.param("#['/c/{customerId}']", None, id="an expression"),
    ],
)
def test_a_uri_parameter_that_may_have_a_value_is_not_reported(project, path, params):
    config(project, uri_request(path, params))
    assert findings(project, "uri-param") == []


@pytest.mark.parametrize(
    ("body", "place"),
    [
        pytest.param(
            '<http:request-config name="c">\n<http:request-connection><http:authentication><http:basic-authentication '
            'username="u" password="Welcome1"/></http:authentication></http:request-connection></http:request-config>',
            "http:basic-authentication has its password",
            id="an authentication",
        ),
        pytest.param(
            '<x:config name="c" xmlns:x="http://www.mulesoft.org/schema/mule/salesforce">\n'
            '<x:connection clientSecret="Welcome1"/></x:config>',
            "salesforce:connection has its clientSecret",
            id="a connection",
        ),
        pytest.param(
            '<tls:context name="c" xmlns:tls="http://www.mulesoft.org/schema/mule/tls">\n'
            '<tls:key-store path="k.jks" keyPassword="Welcome1" password="Welcome1"/></tls:context>',
            "tls:key-store has its keyPassword and password",
            id="a key store",
        ),
    ],
)
def test_a_secret_in_a_configuration_file_is_a_warning(project, body, place):
    config(project, body)
    [finding] = findings(project, "password-literal")
    assert (finding["severity"], finding["line"]) == ("warning", 3)
    assert place in finding["message"]
    assert "Welcome1" not in finding["message"]


@pytest.mark.parametrize(
    ("element", "attributes"),
    [
        pytest.param("connection", 'password="${secure::db.password}"', id="a property"),
        pytest.param("connection", 'password="#[vars.password]"', id="an expression"),
        pytest.param("connection", 'password=""', id="empty"),
        pytest.param("generic-connection", 'url="jdbc:h2:mem:test" password="sa"', id="a database in memory"),
        pytest.param("trust-store", 'path="t.jks" password="secret"', id="a trust store"),
        pytest.param("connection", 'passwordPolicy="strong"', id="another attribute"),
    ],
)
def test_an_attribute_that_holds_no_secret_is_not_reported(project, element, attributes):
    xmlns = 'xmlns:x="http://www.mulesoft.org/schema/mule/db"'
    config(project, f'<x:config name="c" {xmlns}><x:{element} {attributes}/></x:config>')
    assert findings(project, "password-literal") == []


def property_call(project: Path, expression: str) -> list[dict[str, Any]]:
    write(project, "src/main/resources/app.yaml", "orders:\n  maxRetries: '3'\n")
    config(
        project,
        f'<configuration-properties file="app.yaml"/>\n<flow name="f">\n<set-payload value="#[{expression}]"/></flow>',
    )
    return findings(project, "property")


@pytest.mark.parametrize(
    "expression",
    [
        "p('orders.maxRetires')",
        "Mule::p ('orders.maxRetires') as Number",
        "'$(p('orders.maxRetires'))'",
        "payload map (row) -&gt; row.n * p('orders.maxRetires')",
    ],
)
def test_a_property_that_only_dataweave_reads_is_checked(project, expression):
    [finding] = property_call(project, expression)
    assert (finding["file"], finding["line"], finding["severity"]) == ("src/main/mule/extra.xml", 4, "warning")
    assert "Property 'orders.maxRetires' is not defined" in finding["message"]
    assert "p('orders.maxRetires') is null, and the application starts" in finding["message"]


@pytest.mark.parametrize(
    "expression",
    [
        pytest.param("p('orders.maxRetries')", id="defined"),
        pytest.param("p('mule.home')", id="built in"),
        pytest.param("p('orders.x') default 3", id="a default"),
        pytest.param("(p('orders.x')) default 3", id="a default after a bracket"),
        pytest.param("p('orders.x') != null", id="a comparison with null"),
        pytest.param("if (isEmpty(p('orders.x'))) 1 else 2", id="a test for empty"),
        pytest.param("p('orders.$(vars.x)')", id="a key with an interpolation"),
        pytest.param("p('file::orders.txt')", id="another provider"),
        pytest.param("&quot;p('orders.x')&quot;", id="in a text"),
        pytest.param("payload.p('orders.x')", id="a field"),
        pytest.param("do { fun p(k) = k --- p('orders.x') }", id="a function of the script"),
    ],
)
def test_a_property_call_that_needs_no_definition_is_not_reported(project, expression):
    assert property_call(project, expression) == []


def test_a_system_property_of_java_needs_no_definition(project):
    config(project, '<flow name="f"><logger message="${java.io.tmpdir} ${user.home} #[p(\'line.separator\')]"/></flow>')
    assert findings(project, "property") == []
    config(project, '<flow name="f"><logger message="${java.io.tempdir}"/></flow>')
    assert "'java.io.tempdir' is not defined" in findings(project, "property")[0]["message"]


def test_a_placeholder_and_a_call_for_one_key_are_one_finding(project):
    config(project, '<flow name="f"><logger message="${a.b}"/><set-payload value="#[p(\'a.b\')]"/></flow>')
    [finding] = findings(project, "property")
    assert "(used 2 times)" in finding["message"]
    assert "is null" not in finding["message"]


def cron(expression: str) -> str:
    return (
        '<flow name="f"><scheduler disallowConcurrentExecution="true"><scheduling-strategy>\n'
        f'<cron expression="{expression}" timeZone="UTC"/></scheduling-strategy></scheduler>'
        '<logger message="x"/></flow>'
    )


@pytest.mark.parametrize(
    ("expression", "reason"),
    [
        pytest.param("30 5 * * *", "has 5 fields, and Mule needs six", id="the cron of Unix"),
        pytest.param("0 0 5", "has 3 fields", id="three fields"),
        pytest.param("0 30 5 * * *", "sets both the day of month and the day of week", id="no question mark"),
        pytest.param("0 30 5 1 * MON", "sets both the day of month and the day of week", id="two days"),
        pytest.param("0 30 5 ? * ?", "has ? for both", id="two question marks"),
        pytest.param("${sync.cron}", '"5 * * * *" (from ${sync.cron}) has 5 fields', id="from a property file"),
    ],
)
def test_a_cron_expression_that_the_scheduler_cannot_read_is_an_error(project, expression, reason):
    write(project, "src/main/resources/app.yaml", "sync:\n  cron: '5 * * * *'\n")
    config(project, '<configuration-properties file="app.yaml"/>' + cron(expression))
    [finding] = findings(project, "cron-fields")
    assert (finding["severity"], finding["line"]) == ("error", 3)
    assert reason in finding["message"]


@pytest.mark.parametrize(
    "expression",
    ["0 30 5 * * ?", "*/10 * * ? * *", "0 30 5 ? * MON-FRI", "0 30 5 L * ? 2030", "${cron.key}", "0 ${minute} 5 * *"],
)
def test_a_cron_expression_that_the_scheduler_reads_is_not_reported(project, expression):
    config(project, cron(expression))
    assert findings(project, "cron-fields") == []


def test_a_protocol_from_a_global_property_is_checked(project):
    listener = '<http:listener-connection host="h" port="1" protocol="${api.protocol}"/>'
    config(
        project,
        f'<global-property name="api.protocol" value="https"/><http:listener-config name="l">{listener}'
        "</http:listener-config>",
    )
    [finding] = findings(project, "http-protocol")
    assert "which the project sets to 'https'" in finding["message"]


def listening(listener: str = "", steps: str = CALL, more: str = "") -> str:
    return (
        f'{more}<flow name="get-order">\n<http:listener config-ref="l" path="/o">{listener}</http:listener>'
        f"{steps}</flow>"
    )


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(listening(), id="no error-response"),
        pytest.param(listening('<http:error-response statusCode="500"/>'), id="only a status"),
        pytest.param(
            listening("<http:response><http:body>#[1]</http:body></http:response>"), id="only a response body"
        ),
        pytest.param(
            listening(steps=f"{CALL}<error-handler><on-error-propagate><logger/></on-error-propagate></error-handler>"),
            id="a handler that passes the error on",
        ),
        pytest.param(
            listening(steps='<flow-ref name="call"/>', more=f'<sub-flow name="call">{CALL}</sub-flow>'),
            id="a request in another flow",
        ),
        pytest.param(
            listening(steps='<r:router config-ref="a" xmlns:r="http://www.mulesoft.org/schema/mule/mule-apikit"/>'),
            id="the APIkit router",
        ),
    ],
)
def test_a_listener_that_sends_the_text_of_an_error_is_a_warning(project, body):
    config(project, body)
    [finding] = findings(project, "listener-error-body")
    assert (finding["severity"], finding["line"]) == ("warning", 3)
    assert "The http:listener of get-order has no http:body in an http:error-response" in finding["message"]


CONTINUE = "<on-error-continue><logger/></on-error-continue>"


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            listening("<http:error-response><http:body>#[vars.errorBody]</http:body></http:error-response>"),
            id="a body",
        ),
        pytest.param(listening(steps='<set-payload value="UP"/>'), id="a health check"),
        pytest.param(listening(steps=f"<async>{CALL}</async>"), id="a call in an async scope"),
        pytest.param(listening(steps=f"{CALL}<error-handler>{CONTINUE}</error-handler>"), id="a catch-all handler"),
        pytest.param(
            listening(
                steps=f'{CALL}<error-handler ref="g"/>', more=f'<error-handler name="g">{CONTINUE}</error-handler>'
            ),
            id="a shared catch-all handler",
        ),
        pytest.param(listening(steps=f'{CALL}<error-handler ref="g"/>'), id="a handler that is not in the project"),
        pytest.param(
            listening(
                more=f'<configuration defaultErrorHandler-ref="g"/><error-handler name="g">{CONTINUE}</error-handler>'
            ),
            id="a default catch-all handler",
        ),
    ],
)
def test_a_listener_with_its_own_answer_to_an_error_is_not_reported(project, body):
    config(project, body)
    assert findings(project, "listener-error-body") == []


@pytest.mark.parametrize(
    ("expression", "always", "fix"),
    [
        ("p('orders.max') == 5", "== 5 is always false", "as Number == 5"),
        ("Mule::p('orders.max') != 5", "!= 5 is always true", "as Number != 5"),
        ("if (p('orders.on') == true) 1 else 2", "== true is always false", "as Boolean == true"),
        ("vars.ok and false == p('orders.on')", "== false is always false", "as Boolean == false"),
        ("(1.5 == p('orders.max'))", "== 1.5 is always false", "as Number == 1.5"),
    ],
)
def test_a_property_compared_with_a_number_or_a_boolean_is_an_error(project, expression, always, fix):
    config(project, f'<flow name="f">\n<set-payload value="#[{expression}]"/></flow>')
    [finding] = findings(project, "property-type")
    assert (finding["severity"], finding["line"]) == ("error", 3)
    assert always in finding["message"]
    assert fix in finding["message"]


@pytest.mark.parametrize(
    "expression",
    [
        "p('orders.max') == '5'",
        "p('orders.max') as Number == 5",
        "5 == p('orders.max') as Number",
        "p('orders.max') ~= 5",
        "p('orders.max') &gt; 5",
        "(p('orders.max') default 5) == 5",
        "p('orders.max') == null",
        "p('orders.max') == 5 as String",
        "p('orders.max') == vars.max",
        "vars.a5 == p('orders.max')",
        "'p(\\'a\\') == 5'",
        "do { fun p(k) = 5 --- p('orders.max') == 5 }",
        "import p from modules::calc --- p('orders.max') == 5",
        "using (p = (k) -&gt; 5) p('orders.max') == 5",
        "10 == p('orders.max') * 2",
        "2 == p('orders.max') / 2",
        "true == p('orders.max') &gt; 4",
        "true == p('orders.max') is String",
    ],
)
def test_a_property_comparison_that_can_differ_is_not_reported(project, expression):
    config(project, f'<flow name="f"><set-payload value="#[{expression}]"/></flow>')
    assert findings(project, "property-type") == []


def query(sql: str, parameters: str, operation: str = "select") -> str:
    values = f"\n<db:input-parameters>{parameters}</db:input-parameters>" if parameters else ""
    return (
        '<db:config name="d" xmlns:db="http://www.mulesoft.org/schema/mule/db"/>\n'
        '<flow name="f" xmlns:db="http://www.mulesoft.org/schema/mule/db">'
        f'<db:{operation} config-ref="d"><db:sql>{sql}</db:sql>{values}</db:{operation}></flow>'
    )


@pytest.mark.parametrize(
    ("sql", "parameters", "severity", "text"),
    [
        pytest.param("SELECT 1 FROM t WHERE id = :orderId", "#[{orderid: 1}]", "error", "give only orderid", id="case"),
        pytest.param("DELETE FROM t WHERE id = :id", "", "error", "are missing or empty", id="no parameters"),
        pytest.param(
            "SELECT 1 FROM t WHERE n LIKE '%:name%'", "#[{name: vars.n}]", "warning", "inside quotes", id="quotes"
        ),
        pytest.param("SELECT 1 FROM t WHERE id IN (:ids)", "#[{ids: [1, 2]}]", "warning", "give a list", id="list"),
        pytest.param(
            "SELECT 1 FROM t WHERE id in ( :ids )", "#[{ids: payload.*id}]", "warning", "give a list", id="multi-value"
        ),
        pytest.param(
            "SELECT 1 FROM t WHERE id IN (:x)", "#[{x: payload map $.id}]", "warning", "give a list", id="map"
        ),
        pytest.param("SELECT 1 FROM t WHERE id IN (:ids)", "#[{ids: vars.ids}]", "warning", "a list", id="plural name"),
        pytest.param(
            "SELECT 1 FROM t WHERE id IN (:ids)", "#[{ids: vars.x joinBy ','}]", "warning", "give one text", id="joined"
        ),
    ],
)
def test_an_sql_parameter_that_does_not_work_is_reported(project, sql, parameters, severity, text):
    config(project, query(sql, parameters))
    found = findings(project, "sql-parameter")
    assert [(f["severity"], f["line"]) for f in found] == [(severity, 3)]
    assert text in found[0]["message"]


@pytest.mark.parametrize(
    ("sql", "parameters"),
    [
        pytest.param("SELECT 1 FROM t WHERE id = :id", "#[{id: 1, more: 2}]", id="given"),
        pytest.param("SELECT 1 FROM t WHERE id = :id", "#[payload]", id="parameters from the payload"),
        pytest.param("SELECT a::text, b[1:2] FROM t WHERE id = :id", "#[{id: 1}]", id="a cast and a range"),
        pytest.param("SELECT TO_CHAR(d, 'HH24:MI:SS') FROM t", "", id="a format"),
        pytest.param("SELECT TO_CHAR(d, 'HH24:id') FROM t WHERE id = :id", "#[{id: 1}]", id="a name after a letter"),
        pytest.param("SELECT 1 FROM t -- WHERE id = :id", "", id="a line comment"),
        pytest.param("SELECT 1 /* :id\n it's */ FROM t", "", id="a block comment"),
        pytest.param('SELECT "a:b", "x :id" FROM t', "", id="a quoted column"),
        pytest.param("SELECT v:field, f(v):a FROM t", "", id="a JSON path of the database"),
        pytest.param('#["SELECT 1 FROM $(vars.t) WHERE id = :id"]', "", id="an expression"),
        pytest.param("SELECT 1 FROM t WHERE s IN (:status)", "#[{status: vars.status}]", id="one value in IN"),
        pytest.param("SELECT 1 FROM t WHERE id IN (:id0, :id1)", "#[{id0: 1, id1: 2}]", id="one for each value"),
        pytest.param("SELECT 1 FROM t WHERE id IN (:n)", "#[{n: sizeOf(payload filter $.ok)}]", id="a number"),
        pytest.param("SELECT 1 FROM t WHERE c IN (:c)", "#[{c: vars.parts joinBy '-'}]", id="one key of parts"),
        pytest.param("SELECT 1 FROM t WHERE c IN (:c)", "#[{c: payload map $.id reduce ($$ ++ $)}]", id="reduced"),
    ],
)
def test_an_sql_text_whose_parameters_work_is_not_reported(project, sql, parameters):
    config(project, query(sql, parameters))
    assert findings(project, "sql-parameter") == []


def test_the_parameters_of_a_stored_procedure_are_not_judged(project):
    config(project, query("{call p(:id, :out)}", "#[{id: 1}]", "stored-procedure"))
    assert findings(project, "sql-parameter") == []


def vm(steps: str, queues: str = '<vm:queue queueName="q"/>') -> str:
    return (
        '<vm:config name="v" xmlns:vm="http://www.mulesoft.org/schema/mule/vm">'
        f"<vm:queues>{queues}</vm:queues></vm:config>\n"
        f'<flow name="f" xmlns:vm="http://www.mulesoft.org/schema/mule/vm">{steps}</flow>'
    )


@pytest.mark.parametrize("operation", ["listener", "publish", "consume", "publish-consume"])
def test_a_vm_queue_that_its_configuration_does_not_have_is_an_error(project, operation):
    config(project, vm(f'<vm:{operation} config-ref="v" queueName="qq"/><logger message="x"/>'))
    [finding] = findings(project, "vm-queue")
    assert (finding["severity"], finding["line"]) == ("error", 3)
    assert "uses the queue 'qq', and the vm:config 'v' has only q" in finding["message"]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(vm('<vm:publish config-ref="v" queueName="q"/>'), id="declared"),
        pytest.param(vm('<vm:publish config-ref="v" queueName="#[vars.q]"/>'), id="an expression"),
        pytest.param(vm('<vm:publish config-ref="v" queueName="${q}"/>'), id="a property"),
        pytest.param(vm('<vm:publish config-ref="domain" queueName="qq"/>'), id="a configuration from a domain"),
        pytest.param(
            vm('<vm:publish config-ref="v" queueName="qq"/>', '<vm:queue queueName="${q}"/>'), id="a declared property"
        ),
    ],
)
def test_a_vm_queue_that_may_exist_is_not_reported(project, body):
    config(project, body)
    assert findings(project, "vm-queue") == []


@pytest.mark.parametrize(
    ("attributes", "reported"),
    [
        ('timeout="5000"', True),
        ('timeout="500"', True),
        ('timeout="5000" timeoutUnit="MILLISECONDS"', False),
        ('timeout="5000" timeoutUnit="SECONDS"', False),
        ('timeout="30"', False),
        ('timeout="600"', False),
        ('timeout="0"', False),
        ('timeout="${vm.timeout}"', False),
        ("", False),
    ],
)
def test_a_vm_timeout_that_looks_like_milliseconds_is_a_warning(project, attributes, reported):
    config(project, vm(f'<vm:consume config-ref="v" queueName="q" {attributes}/>'))
    found = findings(project, "time-unit")
    assert [f["severity"] for f in found] == (["warning"] if reported else [])


def mock(returned: str) -> str:
    return (
        '<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:munit="http://www.mulesoft.org/schema/mule/munit"\n'
        ' xmlns:munit-tools="http://www.mulesoft.org/schema/mule/munit-tools"><munit:config name="s"/>\n'
        '<munit:test name="t"><munit:behavior><munit:set-event><munit:payload value="ok"/></munit:set-event>'
        '<munit-tools:mock-when processor="http:request"><munit-tools:then-return>\n'
        f"{returned}</munit-tools:then-return></munit-tools:mock-when></munit:behavior></munit:test></mule>"
    )


@pytest.mark.parametrize(
    ("returned", "element"),
    [
        ('<munit-tools:payload value="ok"/>', "munit-tools:payload"),
        ('<munit-tools:attributes value="ok"/>', "munit-tools:attributes"),
        (
            '<munit-tools:variables><munit-tools:variable key="a" value="ok"/></munit-tools:variables>',
            "munit-tools:variable",
        ),
    ],
)
def test_a_mock_that_returns_plain_text_is_an_error(project, returned, element):
    write(project, "src/test/munit/s-suite.xml", mock(returned))
    [finding] = findings(project, "mock-literal")
    assert (finding["severity"], finding["line"]) == ("error", 4)
    assert f'value="ok" on {element} in a then-return' in finding["message"]
    assert "value=\"#['ok']\"" in finding["message"]


@pytest.mark.parametrize("value", ["#['ok']", "${mock.body}", ""])
def test_a_mock_that_returns_an_expression_is_not_reported(project, value):
    write(project, "src/test/munit/s-suite.xml", mock(f'<munit-tools:payload value="{value}"/>'))
    assert findings(project, "mock-literal") == []


@pytest.mark.parametrize(
    ("message", "reported"),
    [
        pytest.param("#[if (p('secure::k') == null) 'none' else p('secure::k')]", True, id="a check and the value"),
        pytest.param("#[isEmpty(p('secure::k')) as String ++ p('secure::k')]", True, id="a test and the value"),
        pytest.param("#[upper(p('secure::k'))]", True, id="in a function"),
        pytest.param("#[if (p('secure::k') == null) 'none' else 'set']", False, id="only a check"),
        pytest.param("Length: #[sizeOf(p('secure::k'))]", False, id="the length"),
        pytest.param("#[isEmpty(Mule::p('secure::k'))]", False, id="only a test"),
        pytest.param("#[vars.key]", True, id="a variable"),
        pytest.param("Key #[vars['key'] default 'x']", True, id="a variable in brackets"),
        pytest.param("#[vars.KEY]", True, id="a variable in another case"),
        pytest.param("#[vars.key != null]", False, id="whether the variable is set"),
        pytest.param("#[sizeOf(vars.key)]", False, id="the length of the variable"),
        pytest.param("#['vars.key']", False, id="a text"),
        pytest.param("#[vars.keyName]", False, id="another variable"),
    ],
)
@pytest.mark.parametrize("value", ["${secure::k}", "#[p('secure::k')]"])
def test_a_logger_that_writes_a_secret_is_a_warning(project, message, reported, value):
    config(
        project,
        f'<flow name="f"><set-variable variableName="key" value="{value}"/>\n<logger message="{message}"/></flow>',
    )
    assert [f["line"] for f in findings(project, "logger-secret")] == ([3] if reported else [])


@pytest.mark.parametrize(
    "between",
    ['<set-variable variableName="key" value="x"/>', '</flow><flow name="g">'],
)
def test_a_variable_that_holds_no_secret_any_more_is_not_reported(project, between):
    config(
        project,
        f'<flow name="f"><set-variable variableName="key" value="${{secure::k}}"/>{between}'
        '<logger message="#[vars.key]"/></flow>',
    )
    assert findings(project, "logger-secret") == []


@pytest.mark.parametrize(
    ("message", "reported"),
    [
        ("#[&quot;A: $(attributes)&quot;]", True),
        ("Request: #[attributes]", True),
        ("#[output application/json --- attributes]", True),
        ("#[write(message.attributes, 'application/json')]", True),
        ("#[{request: attributes}]", True),
        ("#['A ' ++ write(attributes.headers, 'application/json')]", True),
        ("#[keysOf(attributes.headers)]", False),
        ("#[sizeOf(attributes.queryParams)]", False),
        ("#[isEmpty(attributes)]", False),
        ("#[{attributes: 1}]", False),
        ("#[attributes.requestPath]", False),
        ("#[attributes != null]", False),
        ("#[payload.attributes]", False),
        ("#[masked(attributes)]", False),
        ("#[attributes - 'headers']", False),
        ("all attributes", False),
        ("#[(attributes.headers default {})['x-request-id']]", False),
        ("#['ID ' ++ ((attributes.headers default {}).'x-request-id' default '')]", False),
        ("#[(attributes default {}).statusCode]", False),
        ("#[(attributes default {}).headers.host]", False),
        ("#[(attributes default {}).headers]", True),
        ("#[(attributes default {}).queryParams default {}]", True),
        ("#[(attributes.headers default {})]", True),
        ("#[write(attributes.headers, 'application/json')[0 to 99]]", True),
    ],
)
def test_a_logger_that_writes_the_whole_attributes_is_a_warning(project, message, reported):
    config(project, f'<flow name="f"><logger message="{message}"/></flow>')
    assert len(findings(project, "logger-attributes")) == reported


@pytest.mark.parametrize(
    ("script", "reported"),
    [
        ("(write(payload, 'application/json'))", True),
        ("output json --- ((write(payload, 'application/json')))", True),
        ("write(payload, 'application/json; charset=UTF-8')", True),
        ("write(payload, 'json')", True),
        ("write(payload, 'application/json', {indent: false})", True),
        ("payload write 'application/json'", True),
        ("(payload.order write 'json')", True),
        ("write(payload, 'application/xml')", False),
        ("payload write 'application/xml'", False),
        ("(write(payload, 'json')) ++ (write(vars.a, 'json'))", False),
        ("payload write 'json' as Binary", False),
        ("output text/plain --- payload write 'json'", False),
        ("{a: write(payload, 'json')}", False),
    ],
)
def test_every_form_of_a_json_text_is_reported(project, script, reported):
    config(project, f'<flow name="f"><http:request path="/"><http:body>#[{script}]</http:body></http:request></flow>')
    assert len(findings(project, "json-text")) == reported


@pytest.mark.parametrize(
    ("expression", "reported"),
    [
        ("['401', '403'] contains attributes.statusCode", True),
        ("[ '401' ] contains (attributes.statusCode default 0)", True),
        ("['401', '403'] contains attributes.statusCode as String", False),
        ("['401', '403'] contains (attributes.statusCode as String)", False),
        ("['401', 403] contains attributes.statusCode", False),
        ("[401, 403] contains attributes.statusCode", False),
        ("vars.codes['401'] contains attributes.statusCode", False),
        ("toString(attributes.statusCode) == '404'", False),
        ("(attributes.statusCode) == '404'", True),
        ("not (attributes.statusCode == '404')", True),
    ],
)
def test_a_status_code_in_a_list_of_strings_or_in_a_call(project, expression, reported):
    config(project, f'<flow name="f"><logger message="#[{expression}]"/></flow>')
    found = findings(project, "status-code-text")
    assert len(found) == reported
    if reported:
        assert "always false" in found[0]["message"]


@pytest.mark.parametrize(
    ("sql", "reported"),
    [
        ("'SELECT * FROM t ' ++ 'WHERE id = :id'", False),
        ("output text/plain --- 'SELECT * FROM ' ++ p('db.table') ++ ' WHERE id = :id'", False),
        ("'SELECT 1 FROM t ' ++ (if (vars.all) '' else 'WHERE id = :id')", False),
        ("'SELECT 1 FROM t WHERE id = ' ++ vars.id", True),
        ("'SELECT 1 FROM t ' ++ (if (vars.all) '' else vars.where)", True),
    ],
)
def test_an_sql_text_put_together_from_fixed_texts_is_not_reported(project, sql, reported):
    config(project, query(f"#[{sql}]", "#[{id: 1}]"))
    assert len(findings(project, "sql-from-values")) == reported


@pytest.mark.parametrize(
    ("script", "module"),
    [
        ("dw::core::Strngs::capitalize(payload)", "dw::core::Strngs"),
        ("payload map dw::util::Missing::f($)", "dw::util::Missing"),
        ("dw::core::Strings::capitalize(payload)", None),
        ("dw::tools::upperAll(payload)", None),
        ("dw::Runtime::try(() -> 1)", None),
        ("'dw::core::Strngs::capitalize'", None),
        ("import dw::core::Strings --- Strings::capitalize(payload)", None),
        ("import  dw::core::Strings --- Strings::capitalize(payload)", None),
        ("import capitalize from\n  dw::core::Strings --- capitalize(payload)", None),
    ],
)
def test_the_full_path_of_a_function_names_a_module(project, script, module):
    write(project, "src/main/resources/dw/tools.dwl", "%dw 2.0\nfun upperAll(x) = x\n")
    config(project, f'<flow name="f">\n<set-payload value="#[{script}]"/></flow>')
    found = findings(project, "dw-module")
    assert [f["line"] for f in found] == ([3] if module else [])
    if module:
        assert f"DataWeave module '{module}' is not in" in found[0]["message"]


@pytest.mark.parametrize(
    ("zone", "text"),
    [
        ("UTC+2", "an offset is written GMT+2"),
        ("+02:00", "an offset is written GMT+2"),
        ("UTC-03:30", "an offset is written GMT-3:30"),
        ("Europe/Amstredam", "it knows Europe/Amsterdam"),
        ("europe/amsterdam", "it knows Europe/Amsterdam"),
        ("GMT+2", None),
        ("UTC", None),
        ("UTC+0", None),
        ("Etc/GMT-2", None),
        ("Europe/Kyiv", None),
        ("Mars/Base", None),
        ("America/Argentina/Buenos_Aires", None),
    ],
)
def test_a_time_zone_that_java_reads_as_gmt_is_a_warning(project, monkeypatch, zone, text):
    known = {"America/Argentina/Buenos_Aires", "Etc/GMT-2", "Europe/Amsterdam", "Europe/Kyiv"}
    monkeypatch.setattr(mule_lint, "_zones", lambda: frozenset(known))  # Python on Windows has no time zone data
    config(project, cron("0 0 5 * * ?").replace("UTC", zone))
    found = findings(project, "cron-time-zone")
    assert len(found) == (1 if text else 0)
    if text:
        assert text in found[0]["message"]


def test_a_new_name_of_a_zone_is_right_with_old_time_zone_data(project, monkeypatch):
    monkeypatch.setattr(mule_lint, "_zones", lambda: frozenset({"Europe/Kiev", "Europe/Kirov"}))
    config(project, cron("0 0 5 * * ?").replace("UTC", "Europe/Kyiv"))
    assert findings(project, "cron-time-zone") == []


def test_without_time_zone_data_only_an_offset_is_judged(project, monkeypatch):
    monkeypatch.setattr(mule_lint, "_zones", frozenset)
    config(project, cron("0 0 5 * * ?").replace("UTC", "Europe/Amstredam"))
    assert findings(project, "cron-time-zone") == []
    config(project, cron("0 0 5 * * ?").replace("UTC", "UTC+2"))
    assert len(findings(project, "cron-time-zone")) == 1


def test_a_placeholder_inside_a_placeholder_is_an_error(project):
    config(
        project,
        f'<http:request-config name="c" {XMLNS_DOC}\n doc:name="${{a.${{b}}}}">'
        '<http:request-connection host="${host.${env}}" '
        'port="${port}${n}"/></http:request-config>\n'
        '<flow name="f"><db:sql xmlns:db="http://www.mulesoft.org/schema/mule/db">\nSELECT ${x.${env}} FROM t'
        '</db:sql><logger message="\\${a.${env}}"/></flow>',
    )
    found = findings(project, "nested-placeholder")
    assert [(f["severity"], f["line"], f["message"].split(" ")[0]) for f in found] == [
        ("error", 3, "${host.${env}}"),
        ("error", 5, "${x.${env}}"),
    ]


@pytest.mark.parametrize(
    ("script", "fix"),
    [
        ("vars.order-id", "vars.'order-id'"),
        ("{a: attributes.headers.x-request-id}", "attributes.headers.'x-request-id'"),
        ("attributes.headers.content-type", "attributes.headers.'content-type'"),
        ("payload.items[0].item-no default 1", "payload.items[0].'item-no'"),
        ("payload map (row) -&gt; vars.order-id", "vars.'order-id'"),
        ("vars.'order-id'", None),
        ("vars['order-id']", None),
        ("vars.total - vars.paid", None),
        ("vars.total-vars.paid", None),
        ("vars.total-1", None),
        ("vars.total-tax(payload)", None),
        ("vars.total - tax", None),
        ("var tax = 1 --- vars.total-tax", None),
        ("fun f(tax) = vars.total-tax --- f(1)", None),
        ("payload map (row, index) -&gt; vars.total-index", None),
        ("payload map ((row, index) -&gt; vars.total-index)", None),
        ("payload reduce ((n, sum: Number = 0) -&gt; vars.total-sum)", None),
        ("payload match { case tax if (true) -&gt; vars.total-tax }", None),
        ("import tax from modules::tax --- vars.total-tax", None),
        ("import * from modules::tax --- vars.total-tax", None),
        ("import\n  tax\nfrom modules::tax --- vars.total-tax", None),
        ("import tax from modules::tax --- vars.order-id", "vars.'order-id'"),
        ("using (tax = sizeOf(payload)) vars.total-tax", None),
        ("fun f(tax: Number = g()) = vars.total-tax --- f()", None),
        ("fun f(a: Object, tax: Array&lt;Number&gt;) = vars.total-tax --- f(1)", None),
        ("{a: f(1, 2) != 3, b: vars.order-id}", "vars.'order-id'"),
        ("'vars.order-id'", None),
        ("{order-id: 1}", None),
    ],
)
def test_a_selector_with_a_hyphen_without_quotes_is_an_error(project, script, fix):
    config(project, f'<flow name="f">\n<set-payload value="#[{script}]"/></flow>')
    found = findings(project, "selector-hyphen")
    assert [(f["severity"], f["line"]) for f in found] == ([("error", 3)] if fix else [])
    if fix:
        assert found[0]["message"].endswith(f"in quotes: {fix}.") or f"in quotes: {fix}." in found[0]["message"]


SCHEDULER = '<scheduler disallowConcurrentExecution="true"/>'


@pytest.mark.parametrize(
    ("kind", "source", "attributes", "reported"),
    [
        ("flow", '<http:listener path="/a"/>', "", True),
        ("flow", SCHEDULER, "", True),
        ("flow", '<f:listener xmlns:f="http://www.mulesoft.org/schema/mule/sftp"/>', "", True),
        ("flow", '<http:listener path="/a"/>', 'idExpression="#[payload.id]"', False),
        ("flow", '<http:listener path="/a"/>', 'idExpression="#[correlationId]"', False),
        ("flow", '<v:listener xmlns:v="http://www.mulesoft.org/schema/mule/jms"/>', "", False),
        ("flow", '<logger message="x"/>', "", False),
        ("sub-flow", "", "", False),
    ],
)
def test_an_idempotent_validator_that_compares_the_correlation_id(project, kind, source, attributes, reported):
    config(project, f'<{kind} name="f">{source}\n<idempotent-message-validator {attributes}/></{kind}>')
    found = findings(project, "duplicate-check")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if reported else [])


def listened(steps: str) -> str:
    names = " ".join(f'xmlns:{n}="http://www.mulesoft.org/schema/mule/{n}"' for n in ("db", "file", "os", "vm"))
    return f'<flow name="f" {names}><http:listener path="/o/{{id}}"/>{steps}</flow>'


@pytest.mark.parametrize(
    ("element", "reported"),
    [
        ('<db:select config-ref="d"/>', True),
        ('<db:insert config-ref="d"/>', True),
        ('<file:read config-ref="f" path="a"/>', True),
        ('<os:retrieve objectStore="o" key="k"/>', True),
        ('<vm:publish-consume config-ref="v" queueName="q"/>', True),
        ("<parallel-foreach><logger/></parallel-foreach>", True),
        ("<scatter-gather><route><logger/></route><route><logger/></route></scatter-gather>", True),
        ('<db:select config-ref="d" target="rows"/>', False),
        ('<parallel-foreach target="all"><logger/></parallel-foreach>', False),
        ('<os:store objectStore="o" key="k"/>', False),
        ('<vm:publish config-ref="v" queueName="q"/>', False),
        ('<file:write config-ref="f" path="a"/>', False),
        ('<db:stored-procedure config-ref="d"/>', False),
    ],
)
@pytest.mark.parametrize("field", ["uriParams.id", "headers.'x-id'"])
def test_other_operations_that_replace_the_attributes(project, element, reported, field):
    config(project, listened(f'{element}\n<set-payload value="#[attributes.{field}]"/>'))
    found = findings(project, "attributes-lost")
    assert [f["line"] for f in found] == ([3] if reported else [])


SELECT = '<db:select config-ref="d"/>'


@pytest.mark.parametrize(
    ("steps", "field", "reported"),
    [
        (f'{SELECT}<http:request path="/" target="r" targetValue="#[attributes.headers]"/>', "x", False),
        (f'{SELECT}<flow-ref name="g" target="r" targetValue="#[attributes.headers]"/>', "x", False),
        (f"<choice><when>{SELECT}</when><otherwise>{CALL}</otherwise></choice>", "headers.etag", False),
        (f"<choice><when>{SELECT}</when><otherwise>{CALL}</otherwise></choice>", "uriParams.id", True),
        (f"<choice><when>{CALL}</when><otherwise>{SELECT}</otherwise></choice>", "headers.etag", False),
        (f"<choice><when>{SELECT}</when><otherwise>{SELECT}</otherwise></choice>", "headers.etag", True),
    ],
)
def test_attributes_of_the_operation_that_reads_them(project, steps, field, reported):
    config(project, listened(f'{steps}\n<set-payload value="#[attributes.{field}]"/>'))
    found = findings(project, "attributes-lost")
    assert [f["line"] for f in found] == ([3] if reported else [])


def test_an_operation_in_another_file_that_replaces_the_attributes_is_named_with_its_file(project):
    config(project, f'\n\n\n<sub-flow name="call">{CALL}</sub-flow>', "calls.xml")
    config(project, listened('<flow-ref name="call"/><set-payload value="#[attributes.uriParams.id]"/>'))
    [finding] = findings(project, "attributes-lost")
    assert finding["file"] == "src/main/mule/extra.xml"
    assert "on line 5 of src/main/mule/calls.xml, which" in finding["message"]


ITEMS = '<parallel-foreach maxConcurrency="2"><logger/></parallel-foreach>'
ROUTES = '<scatter-gather><route><logger/></route><route><set-payload value="1"/></route></scatter-gather>'


@pytest.mark.parametrize(
    ("steps", "expression", "field"),
    [
        (ITEMS, "max(payload.changed)", "changed"),
        (ITEMS, "payload map $.id", "id"),
        (ITEMS, "payload[0].id", "id"),
        (ITEMS, "payload.*id", "id"),
        (f'{ITEMS}<set-variable variableName="a" value="1"/>', "payload.id", "id"),
        (f"<try>{ITEMS}</try>", "payload.id", "id"),
        (ROUTES, "payload.id", "id"),
        (f'{ITEMS}<http:request path="/" target="r" targetValue="#[payload.total]"/>', "payload[0].payload", None),
        (ITEMS, "payload.payload", None),
        (ITEMS, "payload map $.payload.id", None),
        (ITEMS, "payload[0].payload.id", None),
        (ITEMS, "sizeOf(payload)", None),
        (ITEMS, "payload map (message) -&gt; message.payload.id", None),
        (ROUTES, "payload.'0'.payload.id", None),
        (ROUTES, "payload['0'].payload.id", None),
        (f'{ITEMS}<set-payload value="#[vars.a]"/>', "payload.id", None),
        (f'{ITEMS}<parse-template location="a.txt"/>', "payload.id", None),
        (f'{ITEMS}<http:request path="/"/>', "payload.id", None),
        (ITEMS.replace("maxConcurrency", 'target="all" maxConcurrency'), "payload.id", None),
        (f"<foreach>{ITEMS}</foreach>", "payload.id", None),
        (
            f"{ITEMS}<ee:transform><ee:message><ee:set-payload>x</ee:set-payload></ee:message></ee:transform>",
            "payload.id",
            None,
        ),
    ],
)
def test_a_field_of_the_records_after_parallel_work_is_a_warning(project, steps, expression, field):
    config(project, f'<flow name="f">{steps}\n<set-payload value="#[{expression}]"/></flow>')
    found = findings(project, "records-lost")
    assert [f["line"] for f in found] == ([3] if field else [])
    if field:
        assert f"The field {field} of the payload is read after a" in found[0]["message"]


COUNT = '<set-variable variableName="done" value="#[vars.done + 1]"/>'
COUNT_OR_ONE = COUNT.replace("vars.done", "(vars.done default 0)")
LIST = COUNT.replace("+ 1", "++ [payload.id]")
MAP = COUNT.replace("+ 1", "++ {id: payload.id}")
ZERO = '<set-variable variableName="done" value="#[0]"/>'
SET = '<set-variable variableName="done" value="x"/>'
READ = '<logger message="#[vars.done]"/>'


@pytest.mark.parametrize(
    ("body", "value"),
    [
        (f"{ZERO}<parallel-foreach><try>{COUNT}</try></parallel-foreach>\n{READ}", "the value from before"),
        (f"{ZERO}<parallel-foreach>{LIST}</parallel-foreach>\n{READ}", "the value from before"),
        (f"{ZERO}<parallel-foreach>{COUNT_OR_ONE}</parallel-foreach>\n{READ}", "the value from before"),
        (f"{ZERO}<parallel-foreach>{MAP}</parallel-foreach>\n{READ}", None),
        (f"<parallel-foreach>{SET}</parallel-foreach>\n{READ}", "null"),
        (f"<async>{SET}</async>\n{READ}", "null"),
        (f"<try><async>{SET}</async></try>\n{READ}", "null"),
        (f"<async>{ZERO}<parallel-foreach>{COUNT}</parallel-foreach>\n{READ}</async>", "the value from before"),
        (f"{ZERO}<foreach>{COUNT}</foreach>\n{READ}", None),
        (f"{ZERO}<parallel-foreach>{SET}</parallel-foreach>\n{READ}", None),
        (f"{ZERO}<parallel-foreach>{COUNT}</parallel-foreach>{ZERO}\n{READ}", None),
        (f"<parallel-foreach>{SET}{READ}</parallel-foreach>", None),
        (f'<parallel-foreach target="done">{SET}</parallel-foreach>\n{READ}', None),
        (
            f'<choice><when expression="#[true]"><async>{SET}</async></when><otherwise>{READ}</otherwise></choice>',
            None,
        ),
    ],
)
def test_a_variable_that_does_not_leave_its_scope_is_a_warning(project, body, value):
    config(project, f'<flow name="f">{body}</flow>')
    found = findings(project, "variable-lost")
    assert [f["line"] for f in found] == ([3] if value else [])
    if value:
        assert f"here it has {value}, without an error" in found[0]["message"]


@pytest.mark.parametrize(
    ("work", "reported"),
    [
        ("<async><http:request path='/'/></async>", True),
        ("<logger message='start'/><async><http:request path='/'/></async><logger message='end'/>", True),
        ("<async><http:request path='/'/></async><http:request path='/b'/>", False),
        ("<http:request path='/'/>", False),
    ],
)
def test_a_scheduler_whose_work_stands_in_an_async_scope_is_a_warning(project, work, reported):
    config(project, f'<flow name="f">{SCHEDULER}\n{work}</flow>')
    assert [f["line"] for f in findings(project, "scheduler-overlap")] == ([3] if reported else [])


@pytest.mark.parametrize(
    ("attributes", "reported"),
    [
        ('frequency="60"', True),
        ('frequency="${sync.every}"', True),
        ('frequency="60" timeUnit="SECONDS"', False),
        ('frequency="60" timeUnit="MILLISECONDS"', False),
        ('frequency="60000"', False),
        ('frequency="200"', False),
        ('frequency="${other}"', False),
    ],
)
def test_a_short_frequency_without_a_unit_is_a_warning(project, attributes, reported):
    config(
        project,
        '<global-property name="sync.every" value="30"/><flow name="f"><scheduler disallowConcurrentExecution="true">'
        f"<scheduling-strategy><fixed-frequency {attributes}/></scheduling-strategy></scheduler><logger/></flow>",
    )
    assert len(findings(project, "time-unit")) == reported


CONNECTORS = " ".join(f'xmlns:{n}="http://www.mulesoft.org/schema/mule/{n}"' for n in ("db", "file", "os", "vm"))


@pytest.mark.parametrize(
    ("element", "fix"),
    [
        ('<http:request path="/orders/#[vars.id]"/>', "path=\"#['/orders/' ++ vars.id]\""),
        (
            '<os:store key="k-#[payload.id]-#[vars.a default 1]"/>',
            "\"#['k-' ++ payload.id ++ '-' ++ (vars.a default 1)]\"",
        ),
        ('<set-payload value="#[vars.a]-#[vars.b]"/>', "value=\"#[vars.a ++ '-' ++ vars.b]\""),
        ('<raise-error type="APP:A" description="bad #[vars.id]"/>', "#['bad ' ++ vars.id]"),
        ("<raise-error type='APP:A' description=\"it's #[vars.id]\"/>", "Write one expression"),
        ('<http:request path=" #[vars.id] "/>', None),
        ("<http:request path=\"#[vars.a['b'] ++ ']']\"/>", None),
        ("<http:request path=\"#['a]#[b']\"/>", None),
        ('<http:request path="/orders" doc:name="Get #[vars.id] now"/>', None),
        ('<logger message="id #[vars.id]"/>', None),
        ('<parse-template content="id #[vars.id]"/>', None),
        ('<x:is-regex xmlns:x="http://www.mulesoft.org/schema/mule/validation" regex="[#[]a"/>', None),
        ('<set-payload value="a \\#[b]"/>', None),
        ("<http:request path='/'><http:body>order #[vars.id]</http:body></http:request>", "#['order ' ++ vars.id]"),
        ("<http:request path='/'><http:body>#[vars.id]</http:body></http:request>", None),
    ],
)
def test_an_attribute_with_an_expression_inside_a_text_is_a_warning(project, element, fix):
    config(project, f'<flow name="f" {CONNECTORS} {XMLNS_DOC}>\n{element}</flow>')
    found = findings(project, "expression-brackets")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if fix else [])
    if fix:
        assert fix in found[0]["message"]


@pytest.mark.parametrize(
    ("attributes", "reported"),
    [
        ('target="a" targetValue="#[{k: vars.k, a: payload.a}]"', "vars"),
        ('target="a" targetValue="#[payload ++ {id: correlationId}]"', "correlationId"),
        ('target="a" targetValue="#[payload.vars]"', None),
        ('target="a" targetValue="#[{vars: payload}]"', None),
        ('target="a" targetValue="#[{s: attributes.statusCode, l: p(&apos;x&apos;)}]"', None),
        ('target="vars.a"', "vars.a"),
        ('target="#[vars.a]"', "#[vars.a]"),
        ('target="varsity"', None),
        ('target="a" targetValue="#[payload map (correlationId) -&gt; correlationId]"', None),
        ('target="a" targetValue="#[using (correlationId = attributes.id) correlationId]"', None),
        ('target="a" targetValue="#[payload map ((vars, i) -&gt; vars.id)]"', None),
        ('target="a" targetValue="#[f(correlationId)]"', "correlationId"),
        ('target="a.b"', None),
    ],
)
@pytest.mark.parametrize("element", ["http:request", "flow-ref"])
def test_a_target_that_cannot_work_is_an_error(project, element, attributes, reported):
    config(project, f'<flow name="f">\n<{element} name="g" {attributes}/></flow><flow name="g"><logger/></flow>')
    found = findings(project, "target-value")
    assert [(f["severity"], f["line"]) for f in found] == ([("error", 3)] if reported else [])
    if reported:
        assert reported in found[0]["message"]


@pytest.mark.parametrize(
    ("body", "value"),
    [
        (f'<scatter-gather target="r"><route>{SET}</route><route><logger/></route></scatter-gather>', "null"),
        (f'{ZERO}<scatter-gather target="r"><route>{COUNT}</route></scatter-gather>', "the value from before"),
        (f"<scatter-gather><route>{SET}</route><route><logger/></route></scatter-gather>", None),
        ('<flow-ref name="sets" target="r"/>', "null"),
        ('<flow-ref name="sets"/>', None),
        ('<flow-ref name="sets"/><flow-ref name="sets" target="r"/>', None),
        ('<flow-ref name="sets" target="done"/>', None),
        (f'{ZERO}<flow-ref name="sets" target="r"/>', None),
    ],
)
def test_a_variable_that_a_target_drops_is_a_warning(project, body, value):
    called = '<sub-flow name="sets"><set-variable variableName="done" value="x"/></sub-flow>' if "sets" in body else ""
    config(project, f'<flow name="f">{body}\n{READ}</flow>{called}')
    found = findings(project, "variable-lost")
    assert [f["line"] for f in found] == ([3] if value else [])
    if value:
        assert f"here it has {value}, without an error" in found[0]["message"]


VALIDATOR = '<idempotent-message-validator idExpression="#[payload.id]"/>'
SEND = '<http:request path="/"/>'


@pytest.mark.parametrize(
    ("steps", "text"),
    [
        ("<foreach>\n<idempotent-message-validator/></foreach>", "every item after the first"),
        ("<parallel-foreach><try>\n<idempotent-message-validator/></try></parallel-foreach>", "every item after"),
        (f"<foreach>\n{VALIDATOR}</foreach>", None),
        (f"<until-successful>\n{VALIDATOR}{SEND}</until-successful>", "until-successful"),
        (f"<until-successful><try>\n{VALIDATOR}</try><logger/>{SEND}</until-successful>", "until-successful"),
        (f"<until-successful>{SEND}\n{VALIDATOR}<logger/></until-successful>", None),
        (f"\n{VALIDATOR}<until-successful>{SEND}</until-successful>", None),
    ],
)
def test_a_validator_that_refuses_its_own_event_is_a_warning(project, steps, text):
    config(project, f'<flow name="f">{steps}</flow>')
    found = findings(project, "duplicate-check")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if text else [])
    if text:
        assert text in found[0]["message"]


@pytest.mark.parametrize("retry", ["reconnect", "reconnect-forever"])
@pytest.mark.parametrize(
    ("form", "reported"),
    [
        ('<flow name="f"><http:request path="/">\n<{0}/></http:request></flow>', True),
        (
            '<http:request-config name="c"><http:request-connection><reconnection>\n<{0}/></reconnection>'
            "</http:request-connection></http:request-config>",
            True,
        ),
        ('<flow name="f"><http:listener path="/">\n<{0}/></http:listener></flow>', False),
        (f'<flow name="f" {CONNECTORS}><db:select>\n<{{0}}/></db:select></flow>', False),
    ],
)
def test_a_reconnect_of_an_http_request_is_a_warning(project, form, reported, retry):
    config(project, form.format(retry))
    found = findings(project, "http-reconnect")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if reported else [])


DEFAULTS = (
    '<http:request-config name="c"><http:request-connection/><http:default-headers>'
    '<http:default-header key="X-Tenant" value="a"/></http:default-headers></http:request-config>'
)


@pytest.mark.parametrize(
    ("script", "text"),
    [
        ("attributes.headers", "Content-Length"),
        ("output application/java --- attributes.headers", "Content-Length"),
        ("attributes.headers - 'host' - 'content-length'", None),
        ("attributes.headers.'x-id'", None),
        ("{'Content-Length': 12}", "Content-Length"),
        ("{'content-length': '12', a: 'b'}", "Content-Length"),
        ("{'Content-Length': 0}", None),
        ("{'Content-Length': sizeOf(vars.file)}", None),
        ("{'x-tenant': vars.tenant}", "X-Tenant"),
        ("{'X-Other': vars.tenant}", None),
    ],
)
def test_the_headers_of_a_request_that_change_it_are_a_warning(project, script, text):
    config(
        project,
        f'{DEFAULTS}<flow name="f"><http:request config-ref="c" path="/">\n'
        f"<http:headers>#[{script}]</http:headers></http:request></flow>",
    )
    found = findings(project, "request-headers")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if text else [])
    if text:
        assert text.lower() in found[0]["message"].lower()


ANSWER = "<http:error-response><http:body>#[vars.b]</http:body></http:error-response>"
WHOLE = '<set-payload value="#[output application/json --- error]"/>'


@pytest.mark.parametrize(
    ("flow", "reported"),
    [
        (f'<http:listener path="/">{ANSWER}</http:listener>\n{WHOLE}', True),
        (
            '<http:listener path="/"><http:error-response>\n<http:body>#[error]</http:body></http:error-response>'
            "</http:listener>",
            True,
        ),
        (f'<http:listener path="/">{ANSWER}</http:listener>\n{WHOLE.replace("error]", "error.description]")}', False),
        (f'<http:listener path="/">{ANSWER}</http:listener>\n{WHOLE}<set-payload value="x"/>', False),
        (f'<http:listener path="/">{ANSWER}</http:listener>\n<set-payload value="#[error]"/>', False),
        (f"{SCHEDULER}\n{WHOLE}", False),
    ],
)
def test_the_whole_error_as_an_answer_is_a_warning(project, flow, reported):
    config(project, f'<flow name="f">{flow}</flow>')
    found = [f for f in findings(project, "listener-error-body") if "whole error" in f["message"]]
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if reported else [])


def pooled(steps: str, pool: str = '<db:pooling-profile maxPoolSize="3"/>', before: str = "") -> str:
    return (
        f'<db:config name="d" {CONNECTORS}><db:generic-connection>{pool}</db:generic-connection></db:config>'
        f'<flow name="f" {CONNECTORS}>{before}<foreach>{steps}</foreach></flow>'
    )


ROWS = '\n<db:select config-ref="d" target="b"><db:sql>SELECT 1</db:sql></db:select>'
FIRST = '<set-variable variableName="a" value="#[vars.b[0].id]"/>'


@pytest.mark.parametrize(
    ("configuration", "reported"),
    [
        (pooled(ROWS + FIRST), True),
        (pooled(ROWS + '<choice><when expression="#[!isEmpty(vars.b)]"><logger/></when></choice>'), True),
        (pooled(f"<try>{ROWS}{FIRST}</try>"), True),
        (pooled(ROWS.replace(' target="b"', "") + FIRST.replace("vars.b", "payload")), True),
        (pooled(ROWS.replace('"b"', '"b" targetValue="#[payload[0]]"') + '<logger message="#[vars.b]"/>'), True),
        (pooled(ROWS + FIRST, pool=""), False),
        (pooled(ROWS + FIRST, pool='<db:pooling-profile maxPoolSize="0"/>'), False),
        (pooled(ROWS), False),
        (pooled(ROWS + FIRST + '<logger message="#[sizeOf(vars.b)]"/>'), False),
        (pooled(ROWS + FIRST + '<foreach collection="#[vars.b]"><logger/></foreach>'), False),
        (pooled(ROWS + FIRST.replace("[0]", "")), False),
        (pooled(f'<try transactionalAction="ALWAYS_BEGIN">{ROWS}{FIRST}</try>'), False),
        (
            pooled(ROWS.replace(' target="b"', "") + FIRST.replace("vars.b", "payload") + "<http:request path='/'/>"),
            False,
        ),
        (pooled(ROWS.replace('"b"', '"b" targetValue="#[payload map $]"') + FIRST), False),
        (pooled(FIRST, before=ROWS), False),
    ],
)
def test_a_select_in_a_loop_that_keeps_its_connection_is_a_warning(project, configuration, reported):
    config(project, configuration)
    found = findings(project, "db-pool")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if reported else [])
    if reported:
        assert "maxPoolSize 3" in found[0]["message"]


@pytest.mark.parametrize(
    ("script", "name"),
    [
        ("{'$top': 5}", "$top"),
        ('{"$filter": vars.f}', "$filter"),
        ("'?$select=id&amp;x=1'", "$select"),
        ("'?a=1&amp;$expand=b'", "$expand"),
        ("{'\\$top': 5}", None),
        ("var top = 1 --- '$top'", None),
        ("payload map ((top) -&gt; '$top')", None),
        ("'$(top)'", None),
        ("using (top = sizeOf(payload)) '$top'", None),
        ("fun f(format: String = upper('json')) = '$format' --- f()", None),
        ("import\n  top\nfrom modules::page --- '$top'", None),
        ("'$vars.top'", None),
        ("'costs $total'", None),
        ("// '$top'\n1", None),
        ("payload.$top", None),
    ],
)
def test_a_dollar_name_of_odata_without_a_backslash_is_an_error(project, script, name):
    quoted = script.replace('"', "&quot;")
    config(project, f'<flow name="f">\n<set-payload value="#[{quoted}]"/></flow>')
    found = findings(project, "dollar-name")
    assert [(f["severity"], f["line"]) for f in found] == ([("error", 3)] if name else [])
    if name:
        assert name in found[0]["message"]


def test_a_config_ref_with_an_expression_is_an_error(project):
    config(project, '<flow name="f">\n<http:request config-ref="#[vars.c]" path="/"/></flow>')
    [finding] = findings(project, "config-ref")
    assert (finding["severity"], finding["line"]) == ("error", 3)


@pytest.mark.parametrize(("second", "reported"), [("b", True), ("a", False)])
def test_a_global_property_with_two_values_is_a_warning(project, second, reported):
    config(project, f'<global-property name="k" value="a"/>\n<global-property name="k" value="{second}"/>')
    found = findings(project, "property")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if reported else [])


LISTEN = '<http:listener config-ref="l" path="/"/>'
HANDLED = '<error-handler><on-error-continue type="ANY"><logger/></on-error-continue></error-handler>'
AS_XML = '<set-payload value="#[output application/xml --- {a: vars.a}]"/>'


def looped(collection: str, before: str = LISTEN) -> str:
    return f'<flow name="f">{before}\n<foreach collection="#[{collection}]"><logger/></foreach></flow>'


@pytest.mark.parametrize(
    ("collection", "reported"),
    [
        ("payload.items map ($.q as Number)", "as Number"),
        ("output application/java --- payload.items map {n: $.q as Number}", "as Number"),
        ("payload map ((item, index) -> {d: item.d as Date {format: 'yyyy'}})", "as Date"),
        ("map(payload, (item) -> item.d as Number)", "as Number"),
        ("(payload.items map ($.q as Number)) default []", "as Number"),
        ("payload.items map (($.q default 0) as Number)", "as Number"),
        ("payload.values pluck ($ as Number)", "as Number"),
        ("payload map (if ($ == 2) dw::Runtime::fail('no') else $)", "fail"),
        ("(payload filter ($.q != null)) map ($.q as Number)", "as Number"),
        # The error comes while Mule asks for the next item, so a handler gets it.
        ("payload.items filter (($.q as Number) &gt; 0)", None),
        ("payload flatMap ($.l map ($ as Number))", None),
        ("payload flatMap [$.q as Number]", None),
        ("(payload map ($.q as Number)) filter ($ &gt; 0)", None),
        ("(payload map ($.q as Number)) distinctBy $", None),
        ("payload orderBy ($.q as Number)", None),
        ("sizeOf(payload map ($.q as Number)) to 9", None),
        ("do { var l = payload map ($.q as Number) var n = sizeOf(l) --- l }", None),
        # No conversion that depends on the item, or one behind a check.
        ("1 to ('3' as Number)", None),
        ("1 to (p('n') as Number)", None),
        ("(1 to 3) map ($ as Number)", None),
        ("payload map {q: $.q as String}", None),
        ("payload map {q: $.q, i: $$ as Number}", None),
        ("payload map {q: $.q, n: vars.n as Number}", None),
        ("payload map {q: sizeOf($.q) as Number}", None),
        ("payload map (if ($.q is Number) $.q as Number else 0)", None),
        ("payload map {text: 'as Number'}", None),
        ("payload.map", None),
        ("vars.items", None),
    ],
)
def test_a_conversion_in_the_map_of_a_foreach_collection(project, collection, reported):
    config(project, looped(collection))
    found = findings(project, "foreach-collection")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if reported else [])
    if reported:
        assert reported in found[0]["message"]


LOOP = '<foreach collection="#[payload map ($.q as Number)]"><logger/></foreach>'


@pytest.mark.parametrize(
    ("steps", "reported"),
    [
        (f'<flow name="f">{LISTEN}<try>{LOOP}{HANDLED}</try></flow>', True),
        (f'<flow name="f"><scheduler/>{LOOP}{HANDLED}</flow>', True),
        (f'<flow name="f">{LISTEN}<choice><when expression="#[true]">{LOOP}</when></choice></flow>', True),
        (f'<sub-flow name="f">{LOOP}</sub-flow>', True),
        (f'<flow name="f"><try>{LOOP}{HANDLED}</try></flow>', True),
        (f'<flow name="f">{LOOP}{HANDLED}</flow>', True),
        (f'<flow name="f">{LISTEN}<foreach><try>{LOOP}{HANDLED}</try></foreach></flow>', True),
        # The caller or the outer scope gets the error.
        (f'<flow name="f">{LOOP}</flow>', False),
        (f'<flow name="f">{LISTEN}<foreach>{LOOP}</foreach></flow>', False),
        (f'<flow name="f">{LISTEN}<until-successful>{LOOP}</until-successful></flow>', False),
        (f'<flow name="f">{LISTEN}{LOOP.replace("foreach", "parallel-foreach")}</flow>', False),
        # The numbers of a table are numbers already.
        (f'<flow name="f">{LISTEN}<db:select config-ref="d"/>{LOOP}</flow>', False),
    ],
)
def test_where_the_error_of_a_foreach_collection_vanishes(project, steps, reported):
    config(project, steps)
    assert bool(findings(project, "foreach-collection")) == reported


@pytest.mark.parametrize(
    ("collection", "before", "reported"),
    [
        ("payload.a.*b", AS_XML, True),
        ("payload.a.*b default []", AS_XML + '<set-variable variableName="n" value="1"/>', True),
        ("payload..*b", AS_XML, True),
        ("payload.a.*b map {n: $.n, m: $.m}", AS_XML, True),
        ("payload.a.*b", '<http:request config-ref="r" path="/" outputMimeType="application/xml"/>', True),
        ("payload.a.*b", '<flow-ref name="gives-xml"/>', True),
        ("payload.ns0#a.*ns0#b", AS_XML, True),
        ("output application/java --- payload.a.*b", AS_XML, False),
        ("payload.a.b", AS_XML, False),
        ("payload.a.*b", "", False),
        ("payload.a.*b", AS_XML + '<set-payload value="#[output application/json --- payload]"/>', False),
        ("payload.a.*b", AS_XML + '<http:request config-ref="r" path="/"/>', False),
        ("vars.a.*b", AS_XML, False),
    ],
)
def test_elements_of_an_xml_payload_in_a_foreach_collection(project, collection, before, reported):
    config(project, f'<sub-flow name="gives-xml">{AS_XML}</sub-flow>' + looped(collection, before))
    found = findings(project, "foreach-collection")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if reported else [])


def test_an_attribute_of_the_item_shows_that_the_collection_is_xml(project):
    steps = '<foreach collection="#[payload.a.*b]"><logger message="#[payload.@id]"/></foreach>'
    config(project, f'<flow name="f">{steps}</flow>')
    assert findings(project, "foreach-collection")


JSON_FLOW = '<flow name="f"><set-payload value="#[output application/json --- {a: 1}]"/></flow>'


def suite_with(project: Path, test: str, flow: str = JSON_FLOW, rest: str = "") -> None:
    config(project, flow)
    write(
        project,
        "src/test/munit/s-suite.xml",
        '<mule xmlns="http://www.mulesoft.org/schema/mule/core" '
        'xmlns:munit="http://www.mulesoft.org/schema/mule/munit" '
        f'xmlns:munit-tools="http://www.mulesoft.org/schema/mule/munit-tools">{rest}\n'
        f'<munit:test name="t">{test}</munit:test></mule>',
    )


RUN = '<munit:execution><flow-ref name="f"/></munit:execution>'


@pytest.mark.parametrize(
    ("expression", "matcher", "reported"),
    [
        ("#[payload]", "not(MunitTools::containsString('x'))", True),
        ("#[payload.a.b]", "not(MunitTools::hasItem(2))", True),
        ("#[payload]", "not(hasKey('x'))", True),
        ("#[payload.a]", "not(MunitTools::hasSize(MunitTools::equalTo(2)))", True),
        ("#[payload.a]", "not(MunitTools::containsString('x'))", False),
        ("#[output application/java --- payload.a]", "not(MunitTools::hasItem(2))", False),
        ("#[payload.^raw as String]", "not(MunitTools::containsString('x'))", False),
        ("#[payload]", "containsString('x')", False),
        ("#[payload]", "not(MunitTools::equalTo(2))", False),
        ("#[vars.a]", "not(MunitTools::hasItem(2))", False),
    ],
)
def test_a_negated_matcher_that_json_never_meets(project, expression, matcher, reported):
    check = f'<munit-tools:assert-that expression="{expression}" is="#[MunitTools::{matcher}]"/>'
    for form in (f"{RUN}<munit:validation>{check}</munit:validation>", RUN.replace("/><", f"/>{check}<")):
        suite_with(project, form)
        found = findings(project, "assert-never-fails")
        assert [(f["severity"], f["line"]) for f in found] == ([("warning", 2)] if reported else [])


@pytest.mark.parametrize(
    "flow",
    [
        JSON_FLOW.replace("json", "java"),
        '<flow name="f"><http:request config-ref="r" path="/"/></flow>',
        '<flow name="g"/>',
    ],
)
def test_a_negated_matcher_is_right_for_another_or_an_unknown_payload(project, flow):
    check = '<munit-tools:assert-that expression="#[payload.a]" is="#[MunitTools::not(MunitTools::hasItem(2))]"/>'
    suite_with(project, f"{RUN}<munit:validation>{check}</munit:validation>", flow)
    assert findings(project, "assert-never-fails") == []


def mocks(processor: str, attributes: str = "") -> str:
    pairs = f"<munit-tools:with-attributes><munit-tools:with-attribute {attributes}/></munit-tools:with-attributes>"
    steps = pairs if attributes else ""
    steps += '<munit-tools:then-return><munit-tools:payload value="#[1]"/></munit-tools:then-return>'
    return f'<munit-tools:mock-when processor="{processor}">{steps}</munit-tools:mock-when>'


EXACT = mocks("os:retrieve", 'attributeName="key" whereValue="a"')


@pytest.mark.parametrize(
    ("steps", "execution", "text"),
    [
        (mocks("flow-ref"), RUN, 'also takes the flow-ref to "f"'),
        (mocks("mule:flow-ref"), RUN, 'also takes the flow-ref to "f"'),
        (mocks("flow-ref", 'attributeName="name" whereValue="g"'), RUN, None),
        (mocks("flow-ref", 'attributeName="doc:id" whereValue="1"'), RUN, None),
        (mocks("flow-ref"), RUN.replace('flow-ref name="f"', "logger"), None),
        (EXACT + mocks("os:retrieve"), RUN, "is never used"),
        (mocks("os:retrieve") + EXACT, RUN, None),
        (EXACT + mocks("os:store"), RUN, None),
        (EXACT + EXACT, RUN, None),
    ],
)
def test_a_mock_that_takes_the_wrong_calls(project, steps, execution, text):
    suite_with(project, f"<munit:behavior>{steps}</munit:behavior>{execution}")
    found = findings(project, "mock-scope")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 2)] if text else [])
    if text:
        assert text in found[0]["message"]


SET_K = '<set-variable variableName="k" value="1"/>'


@pytest.mark.parametrize(
    ("place", "steps", "rules"),
    [
        ("before-suite", mocks("os:retrieve"), ["mock-scope"]),
        ("before-suite", SET_K, []),
        ("before-suite", SET_K + mocks("os:store"), ["mock-scope"]),
        ("before-suite", mocks("os:retrieve") + SET_K + '<flow-ref name="f"/>', []),
        ("before-suite", SET_K + '<logger message="#[vars.k]"/>', []),
        ("before-test", mocks("os:retrieve") + SET_K, []),
    ],
)
def test_a_mock_or_a_variable_of_before_suite(project, place, steps, rules):
    suite_with(project, RUN, rest=f'<munit:{place} name="b">{steps}</munit:{place}>')
    found = mule_lint.lint(project)["findings"]
    assert [f["rule"] for f in found if f["rule"] in ("mock-scope", "test-variable")] == rules


def test_a_variable_of_before_suite_that_a_flow_reads(project):
    flow = '<flow name="f"><logger message="#[vars.k]"/></flow>'
    suite_with(project, RUN, flow, f'<munit:before-suite name="b">{SET_K}</munit:before-suite>')
    [finding] = findings(project, "test-variable")
    assert (finding["severity"], finding["line"]) == ("warning", 1)


EVENT = '<munit:set-event{}><munit:payload value="#[1]"/></munit:set-event>'


@pytest.mark.parametrize(
    ("steps", "reported"),
    [
        (SET_K + EVENT.format(""), True),
        (SET_K + EVENT.format(' cloneOriginalEvent="false"'), True),
        (SET_K + EVENT.format(' cloneOriginalEvent="true"'), False),
        (SET_K + EVENT.format(' cloneOriginalEvent="${clone}"'), False),
        (EVENT.format("") + SET_K, False),
        (SET_K + EVENT.format("").replace("#[1]", "#[vars.k]"), False),
        (SET_K + EVENT.format("") + SET_K, False),
        (
            f'{SET_K}<ee:transform xmlns:ee="http://www.mulesoft.org/schema/mule/ee/core">'
            "<ee:message>\n<ee:set-payload><![CDATA[%dw 2.0\n---\n{a: vars.k}]]>"
            f"</ee:set-payload></ee:message></ee:transform>{EVENT.format('')}",
            False,
        ),
        (SET_K, False),
    ],
)
def test_a_variable_that_set_event_drops(project, steps, reported):
    suite_with(project, f"<munit:behavior>{steps}</munit:behavior>{RUN}")
    assert bool(findings(project, "test-variable")) == reported


@pytest.mark.parametrize(
    ("script", "name"),
    [
        ("import HMACWith from dw::Crypto --- HMACWith(vars.k as Binary, payload.^raw)", "HMACWith"),
        ("dw::Crypto::HMACBinary(vars.k as Binary, f(1, 2))", "HMACBinary"),
        ("import * from dw::Crypto --- hashWith(payload as Binary)", "hashWith"),
        ("import * from dw::Crypto --- hashWith(payload as Binary, 'SHA-256')", None),
        ("dw::Crypto::HMACWith(vars.k as Binary, payload.^raw, 'HmacSHA1')", None),
        ("import * from dw::Crypto --- payload.^raw hashWith ('SHA-256')", None),
        ("import * from dw::Crypto --- (payload as Binary) hashWith ('SHA-256')", None),
        ("dw::Crypto --- if (f(vars.a)) dw::Crypto::hashWith(payload as Binary) else ''", "hashWith"),
        ("dw::Crypto --- (payload as Binary) then dw::Crypto::hashWith($)", "hashWith"),
        ("dw::Crypto::SHA1(payload as Binary)", None),
        ("import * from lib::Crypto fun hashWith(a) = a --- hashWith(payload)", None),
    ],
)
def test_a_hash_without_an_algorithm(project, script, name):
    config(project, f'<flow name="f">\n<set-payload value="#[{script}]"/></flow>')
    found = findings(project, "default-hash")
    assert [(f["severity"], f["line"]) for f in found] == ([("warning", 3)] if name else [])
    if name:
        assert name in found[0]["message"]


def test_errors_come_before_warnings(project):
    config(
        project,
        "<flow name='a'><http:request config-ref='none' path='/x'/>"
        "<choice><when expression=\"#[attributes.statusCode == '401']\"><logger/></when></choice></flow>",
    )
    severities = [finding["severity"] for finding in mule_lint.lint(project)["findings"]]
    assert severities[0] == "error"
    assert severities == sorted(severities)
    assert "warning" in severities


def test_a_finding_names_the_path_of_a_reference_that_is_installed(project, tmp_path, monkeypatch):
    page = tmp_path / "skills" / "mule-flows" / "references" / "error-handling.md"
    page.parent.mkdir(parents=True)
    page.write_text("x", encoding="utf-8")
    finding = mule_config.Finding("c", "warning", "Text.", rule="retry-unfiltered")
    monkeypatch.setattr(mule_lint, "SKILLS", tmp_path / "skills")
    mule_lint.point_to_references([finding])
    assert finding.message == f"Text. See {page}."
