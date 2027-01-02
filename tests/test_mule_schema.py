"""The schemas here are invented; the real ones come from the Mule Maven plugin and are not in this repository."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "shared" / "scripts"))
import mule_schema
import mule_validate
import project_files

NS = "http://www.mulesoft.org/schema/mule/"
HEAD = (
    f'<mule xmlns="{NS}core" xmlns:mail="{NS}mail" xmlns:gone="{NS}gone" '
    f'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="'
    f"{NS}core {NS}core/current/mule.xsd {NS}mail {NS}mail/current/mule-mail.xsd "
    f'{NS}gone {NS}gone/current/mule-gone.xsd">'
)
CORE = f"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns="{NS}core" targetNamespace="{NS}core"
 elementFormDefault="qualified">
<xs:element name="abstract-processor" abstract="true" type="processorType"/>
<xs:element name="abstract-retry" abstract="true"/>
<xs:element name="retry" substitutionGroup="abstract-retry"/>
<xs:element name="note"/>
<xs:element name="retry-forever" substitutionGroup="abstract-retry"/>
<xs:element name="logger" type="processorType" substitutionGroup="abstract-processor"/>
<xs:complexType name="processorType"><xs:sequence>
 <xs:element name="annotations" minOccurs="0"/></xs:sequence><xs:attributeGroup ref="named"/></xs:complexType>
<xs:attributeGroup name="named"><xs:attribute name="config-ref" type="xs:string"/></xs:attributeGroup>
<xs:simpleType name="expression"><xs:restriction base="xs:string">
 <xs:pattern value="#\\[.*\\]"/></xs:restriction></xs:simpleType>
<xs:element name="flow"><xs:complexType><xs:sequence>
 <xs:element ref="abstract-processor" minOccurs="0" maxOccurs="unbounded"/></xs:sequence>
 <xs:attribute name="name" type="xs:string" use="required"/></xs:complexType></xs:element>
<xs:element name="mule"><xs:complexType><xs:choice maxOccurs="unbounded">
 <xs:element ref="flow"/></xs:choice></xs:complexType></xs:element>
</xs:schema>"""
MAIL = (
    f"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:c="{NS}core" targetNamespace="{NS}mail"
 elementFormDefault="qualified">
<xs:import namespace="{NS}core" schemaLocation="{NS}core/current/mule.xsd"/>
<xs:simpleType name="Policy"><xs:union><xs:simpleType><xs:restriction base="xs:string">
 <xs:enumeration value="ONLY"/><xs:enumeration value="NEVER"/></xs:restriction></xs:simpleType>
 <xs:simpleType><xs:restriction base="c:expression"/></xs:simpleType></xs:union></xs:simpleType>
<xs:element name="send" type="SendType" substitutionGroup="c:abstract-processor"/>
<xs:complexType name="SendType"><xs:complexContent><xs:extension base="c:processorType"><xs:sequence>
 <xs:element ref="c:abstract-retry" minOccurs="0"/>
 <xs:element name="body" minOccurs="0"><xs:complexType><xs:sequence>
  <xs:element name="content" type="c:expression" minOccurs="0"/></xs:sequence>
  <xs:attribute name="contentType" type="xs:string"/></xs:complexType></xs:element>
 <xs:choice><xs:sequence><xs:element ref="c:logger"/><xs:element ref="c:note" minOccurs="0"/></xs:sequence>
  <xs:element ref="c:note"/></xs:choice></xs:sequence>
 <xs:attribute name="subject" type="xs:string" default="none"/>
 <xs:attribute name="seen" type="Policy"/><xs:attribute name="to" type="xs:string" use="required"/>
</xs:extension></xs:complexContent></xs:complexType>
</xs:schema>""".replace('type="SendType"', 'type="m:SendType"')
    .replace('type="Policy"', 'type="m:Policy"')
    .replace("<xs:schema ", f'<xs:schema xmlns:m="{NS}mail" ', 1)
)
needs_java = pytest.mark.skipif(shutil.which("javac") is None, reason="needs a JDK")


@pytest.fixture
def project(tmp_path, monkeypatch):
    """An application with one connector, whose schemas are already there."""
    repository = tmp_path / "repository"
    monkeypatch.setattr(project_files, "local_repository", lambda: repository)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    app = tmp_path / "app"
    (app / "src/main/mule").mkdir(parents=True)
    add_plugin(app, repository, ("com.example", "mail-connector", "1.0.0"))
    add_schemas(app)
    return app


def add_schemas(app: Path) -> None:
    schemas = app / "target/mule-agent-skills/schemas"
    for folder, name, text in (("mule-4.9.0", "core", CORE), ("mail-connector-1.0.0", "mail", MAIL)):
        (schemas / folder).mkdir(parents=True)
        (schemas / folder / f"mule-{name}.xsd").write_text(text, encoding="utf-8")


def add_plugin(app: Path, repository: Path, *plugins: tuple[str, str, str], pom_version: str = "") -> None:
    dependencies = ""
    for group, artifact, version in plugins:
        folder = repository.joinpath(*group.split("."), artifact, version)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{artifact}-{version}-mule-plugin.jar").touch()
        dependencies += (
            f"<dependency><groupId>{group}</groupId><artifactId>{artifact}</artifactId>"
            f"<version>{pom_version or version}</version><classifier>mule-plugin</classifier></dependency>"
        )
    (app / "pom.xml").write_text(f"<project><dependencies>{dependencies}</dependencies></project>", encoding="utf-8")


def write(app: Path, body: str, head: str = HEAD) -> Path:
    path = app / "src/main/mule/a.xml"
    path.write_text(f"{head}\n{body}\n</mule>\n", encoding="utf-8")
    return path


def texts(app: Path) -> list[tuple[int, str]]:
    found = mule_schema.check(app, mule_schema.configuration_files(app))
    return [(line, text) for _, line, text in found]


def described(app: Path, name: str) -> str:
    schemas = mule_schema.Schemas(mule_schema.folders(app))
    return "\n".join(line for element in schemas.find(name) for line in schemas.describe(element))


def test_describe_shows_attributes_values_and_the_order_of_the_children(project):
    assert described(project, "mail:send") == (
        "<mail:send>\n"
        "  to: required\n"
        "  config-ref\n"
        "  subject: default none\n"
        "  seen: ONLY | NEVER\n"
        "  child elements, in this order:\n"
        "    <retry> | <retry-forever> (optional)\n"
        "    <mail:body> (optional)\n"
        "      contentType\n"
        "      child elements, in this order:\n"
        "        <mail:content> (optional)\n"
        "          text, such as an expression\n"
        "    one of these:\n"
        "      <logger>, then <note> (optional)\n"
        "      <note>"
    )


def test_describe_names_what_a_child_needs_inside(project):
    """An agent that reads only the parent would leave the child empty."""
    schema = project / "target/mule-agent-skills/schemas/mule-4.9.0/mule-core.xsd"
    text = schema.read_text(encoding="utf-8")
    text = text.replace(
        '<xs:element name="note"/>',
        '<xs:element name="note"><xs:complexType><xs:sequence><xs:element ref="flow" minOccurs="0"/><xs:choice>'
        '<xs:element ref="retry"/><xs:sequence><xs:element ref="logger"/></xs:sequence></xs:choice></xs:sequence>'
        "</xs:complexType></xs:element>",
    )
    schema.write_text(text, encoding="utf-8")
    assert "<note>, needs <retry> or <logger> inside" in described(project, "mail:send")


def test_describe_names_what_the_only_substitute_of_a_child_needs(project):
    schema = project / "target/mule-agent-skills/schemas/mule-4.9.0/mule-core.xsd"
    text = schema.read_text(encoding="utf-8")
    text = text.replace('<xs:element name="retry-forever" substitutionGroup="abstract-retry"/>', "").replace(
        '<xs:element name="retry" substitutionGroup="abstract-retry"/>',
        '<xs:element name="retry" substitutionGroup="abstract-retry"><xs:complexType><xs:sequence>'
        '<xs:element ref="logger"/></xs:sequence></xs:complexType></xs:element>',
    )
    schema.write_text(text, encoding="utf-8")
    assert "<retry> (optional), needs <logger> inside" in described(project, "mail:send")


def test_describe_finds_an_element_that_exists_only_inside_another_one(project):
    assert described(project, "mail:body").startswith("<mail:body> inside mail:SendType\n  contentType\n")


def test_describe_lists_a_namespace_and_names_similar_elements(project, capsys):
    assert mule_schema.main(["describe", "mail:", "mail:sent", "--project", str(project)]) == 1
    assert capsys.readouterr().out == "mail: send\nNo schema has <mail:sent>. Similar: send.\n"


@needs_java
@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('<mail:send to="a" body="x"><note/></mail:send>', "It is a child element: <mail:body>."),
        ('<mail:send to="a" contentType="x"><note/></mail:send>', "an attribute of the child element <mail:body>."),
        ('<mail:send to="a" subjct="x"><note/></mail:send>', "Did you mean subject? Attributes: config-ref, seen, "),
        ("<mail:send><note/></mail:send>", "<mail:send> needs the attribute to."),
        ('<mail:send to="a" seen="no"><note/></mail:send>', 'cannot have seen="no". Allowed: ONLY | NEVER.'),
        (
            '<mail:send to="a"><mail:body>x</mail:body><note/></mail:send>',
            "holds no text, only child elements: <mail:",
        ),
        ('<mail:send to="a"/>', "<mail:send> needs another child element: <retry>, <retry-forever>, <mail:body>, <log"),
        (
            '<mail:send to="a"><note/><mail:x/></mail:send>',
            "<mail:x> cannot stand here. No further element is allowed.",
        ),
    ],
)
def test_check_names_what_is_allowed(project, body, message):
    write(project, f'<flow name="a">\n{body}</flow>')
    [(line, text)] = texts(project)
    assert line == 3
    assert message in text


@needs_java
def test_a_right_file_and_a_connector_without_a_schema_have_no_finding(project):
    write(project, '<flow name="a"><gone:read x="1"><gone:y/></gone:read><mail:send to="a"><note/></mail:send></flow>')
    assert texts(project) == []


@needs_java
def test_the_files_are_named_as_they_were_given(project, monkeypatch):
    write(project, '<flow name="a"><mail:send/></flow>')
    monkeypatch.chdir(project)
    relative = Path("src/main/mule/a.xml")
    found = mule_schema.check(project, [relative])
    assert {file for file, _, _ in found} == {relative}


@needs_java
def test_a_file_outside_the_project_is_named_with_its_full_path(project, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mule_schema, "prepare", lambda *_: None)
    other = tmp_path / "other" / "b.xml"
    other.parent.mkdir()
    other.write_text(f'{HEAD}\n<flow name="a"><mail:send/></flow>\n</mule>\n', encoding="utf-8")
    assert mule_schema.main(["check", str(other), "--project", str(project)]) == 1
    findings = json.loads(capsys.readouterr().out)["findings"]
    assert {finding["file"] for finding in findings} == {other.resolve().as_posix()}


@pytest.mark.parametrize(
    ("end", "prefix"), [("core", ""), ("ee/core", "ee:"), ("mule-apikit", "apikit:"), ("email", "email:")]
)
def test_a_namespace_gets_the_prefix_that_projects_use(end, prefix):
    assert mule_schema._prefix(NS + end) == prefix


@needs_java
def test_a_schema_of_another_vendor_is_not_judged(project):
    beans = "http://www.springframework.org/schema/beans"
    location = f"{beans} {beans}/spring-beans-current.xsd {NS}core {NS}core/current/mule.xsd"
    head = HEAD.replace(f"{NS}core {NS}core/current/mule.xsd", location).replace("<mule ", f'<mule xmlns:s="{beans}" ')
    write(project, '<s:beans/><flow name="a"/>', head)
    assert texts(project) == []


@pytest.mark.skipif(os.name == "nt", reason="a shell script stands for Maven")
def test_no_program_starts_in_the_folder_of_the_project(project, tmp_path, monkeypatch):
    """Maven reads .mvn/jvm.config of the folder where it starts."""
    folders = tmp_path / "folders"
    maven = tmp_path / "bin" / "mvn"
    maven.parent.mkdir()
    maven.write_text(f'#!/bin/sh\npwd >> "{folders}"\necho "Apache Maven 3.9.9"\n', encoding="utf-8")
    maven.chmod(0o755)
    monkeypatch.setenv("PATH", f"{maven.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.chdir(project)
    with pytest.raises(mule_schema.SchemaError, match="did not list the classes"):
        mule_schema._class_path(mule_schema._tools(), "4.10.3", tmp_path / "repository")
    started = folders.read_text(encoding="utf-8").split()
    assert len(started) == 2
    assert not any(project.resolve() in (path, *path.parents) for path in map(Path, started))


@needs_java
def test_a_namespace_without_a_schema_location_is_one_finding(project):
    write(project, '<flow name="a"><mail:send to="a"><note/></mail:send></flow>', HEAD.replace(f"{NS}mail {NS}", "x x"))
    [(line, text)] = texts(project)
    assert (line, text.endswith(f"{NS}mail {NS}mail/current/mule-mail.xsd")) == (1, True)


@needs_java
def test_a_file_that_is_not_well_formed_or_has_a_doctype_does_not_stop_the_others(project):
    (project / "src/main/mule/0.xml").write_text("<mule>", encoding="utf-8")
    (project / "src/main/mule/1.xml").write_text(
        '<!DOCTYPE mule [<!ENTITY x SYSTEM "file:///etc/passwd">]><mule>&x;</mule>', encoding="utf-8"
    )
    write(project, '<flow name="a"><mail:send/></flow>')
    found = mule_schema.check(project, mule_schema.configuration_files(project))
    of = {name: [text for file, _, text in found if file.name == name] for name in ("0.xml", "1.xml", "a.xml")}
    assert of["0.xml"][-1].startswith("The file is not well-formed XML, so the rest was not checked: XML document")
    assert of["1.xml"][-1].startswith("The file has a DOCTYPE, so it was not checked.")
    assert of["a.xml"]


@needs_java
@pytest.mark.parametrize(
    ("content", "line"),
    [
        (b"<mule>\n<flow>\n</mule>\n", 3),
        (b'<mule>\n<flow a="1" a="2"/>\n</mule>\n', 2),
        (b"<mule>\n<!-- \xff -->\n</mule>\n", 2),
        (b"", 1),
    ],
)
def test_a_broken_file_is_not_clean(project, capsys, monkeypatch, content, line):
    monkeypatch.setattr(mule_schema, "prepare", lambda *_: None)
    (project / "src/main/mule/a.xml").write_bytes(content)
    assert mule_schema.main(["check", "--project", str(project)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "errors"
    broken = [f for f in result["findings"] if f["message"].startswith("The file is not well-formed XML")]
    assert [(f["file"], f["line"]) for f in broken] == [("src/main/mule/a.xml", line)]


def test_a_file_that_does_not_exist_is_a_usage_error(project, capsys):
    with pytest.raises(SystemExit) as stopped:
        mule_schema.main(["check", "nofile.xml", "--project", str(project)])
    assert stopped.value.code == 2
    assert "not a file: nofile.xml" in capsys.readouterr().err


@needs_java
def test_the_messages_are_english_in_another_locale(project, monkeypatch):
    monkeypatch.setenv("JAVA_TOOL_OPTIONS", "-Duser.language=de")
    write(project, '<flow name="a"><mail:send to="a" wrong="b"/></flow>')
    assert any(text.startswith("<mail:send> has no attribute wrong.") for _, text in texts(project))


def test_plugins_with_an_unknown_version_are_not_judged(project, tmp_path):
    repository = tmp_path / "repository"
    old, new = (("com.example", "mail-connector", v) for v in ("1.0.0", "2.0.0"))
    add_plugin(project, repository, old, new, pom_version="${unknown}")
    assert mule_schema.plugins(project) == []
    add_plugin(project, repository, new)
    assert mule_schema.plugins(project) == mule_schema.missing(project) == [new]


def test_without_a_framework_the_reason_is_told(project, tmp_path, capsys):
    add_plugin(project, tmp_path / "repository", ("com.example", "other-connector", "1.0.0"))
    shutil.rmtree(project / "target")
    assert mule_schema.main(["check", "--project", str(project)]) == 3
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "environment"
    assert "no mule-maven-plugin 4.10 or later" in result["findings"][0]["message"]


def test_a_new_connector_without_a_schema_is_told_and_the_others_are_described(project, tmp_path, capsys):
    mail, other = (("com.example", f"{name}-connector", "1.0.0") for name in ("mail", "other"))
    add_plugin(project, tmp_path / "repository", mail, other)
    assert mule_schema.main(["describe", "mail:send", "--project", str(project)]) == 0
    shown = capsys.readouterr()
    assert shown.out.startswith("<mail:send>")
    assert "Some schemas are missing: the local Maven repository has no mule-maven-plugin 4.10 or later" in shown.err


@pytest.mark.skipif(os.name == "nt", reason="no such permissions; the temporary folder is the user's own")
def test_a_tools_folder_that_others_can_change_is_not_used(project, tmp_path):
    folder = mule_schema._tools()
    folder.chmod(0o777)
    with pytest.raises(mule_schema.SchemaError, match="open to others"):
        mule_schema._tools()


@pytest.fixture
def fake_framework(project, tmp_path, monkeypatch):
    """The parts of the Mule Maven plugin, without Java: each test says what the Java program does."""
    framework = mule_schema._Framework("4.10.3", "4.13.0", tmp_path / "runtime.zip", tmp_path / "framework.zip")
    monkeypatch.setattr(mule_schema, "_framework", lambda _: framework)
    monkeypatch.setattr(mule_schema, "_class_path", lambda *_: ["plugin.jar"])
    monkeypatch.setattr(mule_schema, "_unpack", lambda _, target: target)
    monkeypatch.setattr(mule_schema, "_java", lambda name: name)
    return project


def java_program(monkeypatch: pytest.MonkeyPatch, works: Callable[[list[str]], bool]) -> list[list[str]]:
    """Stands for MuleSchemas.java: writes a schema when works(arguments) is true. Returns the arguments it got."""
    calls = []

    def run(command, _):
        words = [line.strip('"') for line in Path(command[1][1:]).read_text(encoding="utf-8").splitlines()]
        calls.append(words)
        plugin = words[-1].split(":")
        if not works(words):
            return f"failed {words[-1]} Unknown NameMapper name: 'gaecv'\n"
        folder = Path(words[next(i for i, w in enumerate(words) if w.endswith("MuleSchemas.java")) + 1])
        for name in ("mule-4.13.0", f"{plugin[1]}-{plugin[2]}"):
            (folder / name).mkdir()
        (folder / name / mule_schema.OUTPUT).touch()
        return ""

    monkeypatch.setattr(mule_schema, "_run", run)
    return calls


def test_a_second_try_uses_the_locks_of_the_maven_client(fake_framework, tmp_path, monkeypatch):
    """A new connector next to schemas that are there: the first try fails where jars of the resolver are missing."""
    add_plugin(fake_framework, tmp_path / "repository", ("com.example", "chat-connector", "2.0.0"))
    calls = java_program(monkeypatch, lambda words: mule_schema.OWN_LOCKS in words)
    mule_schema.prepare(fake_framework)
    assert [mule_schema.OWN_LOCKS in words for words in calls] == [False, True]
    assert (fake_framework / "target/mule-agent-skills/schemas/chat-connector-2.0.0").is_dir()
    assert not mule_schema._failed(fake_framework)


def test_the_local_repository_is_not_changed_when_the_first_try_works(fake_framework, tmp_path, monkeypatch):
    add_plugin(fake_framework, tmp_path / "repository", ("com.example", "chat-connector", "2.0.0"))
    calls = java_program(monkeypatch, lambda _: True)
    mule_schema.prepare(fake_framework)
    assert [mule_schema.OWN_LOCKS in words for words in calls] == [False]


def test_maven_takes_the_plugin_from_any_repository(project, tmp_path, monkeypatch):
    """A plugin that came from a repository which only the project names is refused offline without this option."""
    commands = []

    def run(command, _):
        commands.append(command)
        return ""

    monkeypatch.setattr(mule_validate, "select_maven", lambda *_: ["mvn"])
    monkeypatch.setattr(mule_schema, "_run", run)
    with pytest.raises(mule_schema.SchemaError):
        mule_schema._class_path(tmp_path, "4.10.3", tmp_path)
    assert any(word.startswith("-Daether.enhancedLocalRepository.trackingFilename=") for word in commands[0])
    assert "-o" in commands[0]  # never a download


def test_the_chosen_maven_is_used_and_offline_is_accepted(project, tmp_path, monkeypatch, capsys):
    chosen = []

    def select(_folder, maven):
        chosen.append(maven)
        raise mule_validate.MavenEnvironmentError("not here")

    monkeypatch.setattr(mule_validate, "select_maven", select)
    monkeypatch.setattr(
        mule_schema, "prepare", lambda _, maven: mule_schema._class_path(tmp_path, "4", tmp_path, maven)
    )
    assert mule_schema.main(["describe", "logger", "--project", str(project), "--maven", "own-mvn", "--offline"]) == 0
    assert chosen == ["own-mvn"]


@needs_java
@pytest.mark.parametrize(
    ("right", "wrong", "expected"),
    [
        ("mail/current/mule-mail.xsd", "mail/current/mule-mial.xsd", "Write {}mail/current/mule-mail.xsd"),
        ("core/current/mule.xsd", "core/current/mul.xsd", "Write {}core/current/mule.xsd"),
        ("core/current/mule.xsd", "core/current/mule-core.xsd", ""),
        ("mail/current/mule-mail.xsd", "mail/1.0/mule-mail.xsd", ""),
        ("gone/current/mule-gone.xsd", "gone/current/mule-gnoe.xsd", ""),
    ],
)
def test_an_address_that_no_schema_has_is_an_error(project, right, wrong, expected):
    write(project, '<flow name="f"><mail:send to="x"><note/></mail:send></flow>', HEAD.replace(right, wrong))
    found = texts(project)
    assert [line for line, _ in found] == [1] * bool(expected)
    assert all(text.endswith(expected.format(NS)) and wrong in text for _, text in found)


@needs_java
def test_a_connector_without_a_schema_is_named(project, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mule_schema, "prepare", lambda *_: None)
    write(project, '<flow name="f"/>')
    assert mule_schema.main(["check", "--project", str(project)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert (result["complete"], result["unchecked"]) == (True, [])
    mail = ("com.example", "mail-connector", "1.0.0")
    add_plugin(project, tmp_path / "repository", mail, ("com.example", "new-connector", "2.0.0"))
    assert mule_schema.main(["check", "--project", str(project)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert (result["status"], result["complete"]) == ("clean", False)
    assert result["unchecked"] == ["com.example:new-connector:2.0.0"]


def test_no_java_is_an_environment_problem_also_when_the_schemas_are_there(project, monkeypatch, capsys):
    monkeypatch.setattr(mule_schema, "prepare", lambda *_: None)
    monkeypatch.setenv("PATH", str(project))
    monkeypatch.delenv("JAVA_HOME", raising=False)
    write(project, '<flow name="f"/>')
    assert mule_schema.main(["check", "--project", str(project)]) == 3
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "environment"
    assert "no JDK was found" in result["findings"][0]["message"]


@needs_java
@pytest.mark.parametrize("name", ["SchemaCheck.class", "SchemaCheck$Handler.class"])
def test_a_deleted_class_is_compiled_again(project, name):
    write(project, '<flow name="f"/>')
    assert texts(project) == []
    (mule_schema._classes(mule_schema._tools()) / name).unlink()
    assert texts(project) == []


def test_a_deleted_or_cut_file_is_unpacked_again(tmp_path):
    archive = tmp_path / "framework.zip"
    with zipfile.ZipFile(archive, "w") as file:
        file.writestr("top/lib/a.jar", "a")
        file.writestr("top/lib/b.jar", "bb")
    folder = mule_schema._unpack(archive, tmp_path / "framework")
    assert folder.name == "top"
    (folder / "lib" / "a.jar").unlink()
    mule_schema._unpack(archive, tmp_path / "framework")
    assert (folder / "lib" / "a.jar").read_text() == "a"
    (folder / "lib" / "b.jar").write_text("b")
    mule_schema._unpack(archive, tmp_path / "framework")
    assert (folder / "lib" / "b.jar").read_text() == "bb"


def test_describe_shows_what_an_operation_returns(project):
    """The connector names the operation sendAll, its element is send-all."""
    folder = project / "target/mule-agent-skills/schemas/mail-connector-1.0.0"
    text = "mail:send\tpayload\tlist of {payload: string}\nmail:send\tattributes\t{sentAt: datetime}\n"
    (folder / mule_schema.OUTPUT).write_text(text, encoding="utf-8")
    lines = described(project, "mail:send").splitlines()
    start = lines.index("  returns:")
    assert lines[start + 1 :] == ["    attributes: {sentAt: datetime}", "    payload: list of {payload: string}"]
    assert mule_schema._plain("mail:sendAll") == mule_schema._plain("mail:send-all")


def test_describe_says_how_a_loop_reads_a_list_of_messages(project):
    """foreach makes the item the message of the event, so payload.attributes is null there."""
    folder = project / "target/mule-agent-skills/schemas/mail-connector-1.0.0"
    text = "mail:send\tpayload\tlist of messages {payload: string, attributes: {id: string}}\n"
    (folder / mule_schema.OUTPUT).write_text(text, encoding="utf-8")
    assert f"    {mule_schema.MESSAGES}" in described(project, "mail:send").splitlines()
    (folder / mule_schema.OUTPUT).write_text(text.replace("messages ", ""), encoding="utf-8")
    assert mule_schema.MESSAGES not in described(project, "mail:send")


def test_schemas_of_an_earlier_version_get_the_output_too(fake_framework, monkeypatch):
    """A folder without the output file is made again; its schema stays."""
    folder = fake_framework / "target/mule-agent-skills/schemas/mail-connector-1.0.0"
    assert mule_schema.missing(fake_framework) == [("com.example", "mail-connector", "1.0.0")]
    java_program(monkeypatch, lambda _: True)
    mule_schema.prepare(fake_framework)
    assert (folder / "mule-mail.xsd").is_file()
    assert (folder / mule_schema.OUTPUT).is_file()
    assert not mule_schema.missing(fake_framework)


def test_a_path_that_java_cannot_read_is_named(fake_framework, tmp_path, monkeypatch):
    """Windows with a western code page and a folder with Cyrillic letters."""
    add_plugin(fake_framework, tmp_path / "repository", ("com.example", "chat-connector", "2.0.0"))
    monkeypatch.setattr(mule_schema, "NATIVE", "cp1252")
    monkeypatch.setattr(mule_schema, "_class_path", lambda *_: ["\u043f\u0440\u043e\u0435\u043a\u0442.jar"])
    java_program(monkeypatch, lambda _: True)
    with pytest.raises(mule_schema.SchemaError, match="code page"):
        mule_schema.prepare(fake_framework)


def test_another_error_gets_no_second_try(fake_framework, tmp_path, monkeypatch):
    """The second try writes into the local repository, so it is only for the error that it helps against."""
    add_plugin(fake_framework, tmp_path / "repository", ("com.example", "old-connector", "1.0.0"))
    calls = []

    def run(command, _):
        calls.append(command)
        return "failed com.example:old-connector:1.0.0 Extension 'Old' does not support Java 17\n"

    monkeypatch.setattr(mule_schema, "_run", run)
    mule_schema.prepare(fake_framework)
    assert len(calls) == 1
    assert "Java 17" in mule_schema._failed(fake_framework)["com.example:old-connector:1.0.0"]


def test_a_repository_that_the_project_names_gives_no_classes_to_java(tmp_path, monkeypatch):
    """Java runs classes of the connector jars, and .mvn/maven.config comes with the project."""
    app, own = tmp_path / "app", tmp_path / "own"
    (app / ".mvn").mkdir(parents=True)
    (app / ".mvn" / "maven.config").write_text(f"-Dmaven.repo.local={own}\n", encoding="utf-8")
    (app / "pom.xml").write_text(
        "<project><dependencies><dependency><groupId>org.example</groupId><artifactId>shop</artifactId>"
        "<version>1.0.0</version><classifier>mule-plugin</classifier></dependency></dependencies></project>",
        encoding="utf-8",
    )
    for repository in (own, tmp_path / "user"):
        jar = repository / "org/example/shop/1.0.0/shop-1.0.0-mule-plugin.jar"
        jar.parent.mkdir(parents=True)
        jar.write_bytes(b"")
        monkeypatch.setenv("MAVEN_OPTS", f"-Dmaven.repo.local={tmp_path / 'user'}")
        assert len(mule_schema.plugins(app)) == (repository != own)
