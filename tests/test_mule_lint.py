import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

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
        pytest.param("vars.flag default false and vars.ok", False, id="default"),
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
        pytest.param('<on-error-continue when="#[true]"/>', False, id="a when condition"),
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
    )
    config(project, body)
    found = findings(project, "retry-catch-all")
    assert [(f["line"], f["severity"]) for f in found] == ([(7, "warning")] if reported else [])
    if reported:
        assert "until-successful on line 3" in found[0]["message"]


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
        pytest.param('<set-variable variableName="payload.id" value="x" doc:name="vars.x"/>', False, id="names"),
        pytest.param('<set-variable variableName="note" value="see vars.x"/>', False, id="text around it"),
        pytest.param('<set-variable variableName="file" value="payload.json"/>', False, id="a file name"),
        pytest.param('<logger category="error.handler"/>', False, id="a logger category"),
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
        assert f"a property file sets to '{value}'" in found[0]["message"]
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
        ("vars.n mod 2 == 0", "(a mod b) == c"),
        ("vars.n mod 4 + 1", "(a mod b) + c"),
        ("1 + vars.n mod 4", "a + (b mod c)"),
        ("9 > vars.n mod 4", "a > (b mod c)"),
        ("(vars.a) - vars.n mod 4", "a - (b mod c)"),
        ("9-vars.n mod 4", "a - (b mod c)"),
        ("vars.n mod 4 * 2", "(a mod b) * c"),
        ("vars.ok and vars.n mod 2 == 1", "(a mod b) == c"),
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
    assert mule_lint.lint(project)["status"] == "clean"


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
    names = ["main", "other-file", "imported", "handler", "${target}", "#[vars.flow]"]
    config(
        project,
        '<import file="shared.xml"/>\n<error-handler name="handler"/>\n<global-property name="target" value="main"/>\n'
        f'<flow name="main">{"".join(f"""<flow-ref name="{name}"/>""" for name in names)}</flow>',
    )
    assert findings(project, "flow-ref") == []


def test_a_flow_ref_is_not_judged_when_a_file_cannot_be_read(project):
    config(project, '<import file="gone.xml"/>\n<flow name="main"><flow-ref name="from-gone"/></flow>')
    assert findings(project, "flow-ref") == []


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
        pytest.param(WITH_TARGET, "#['Get']", PAYLOAD, False, id="expression"),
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
