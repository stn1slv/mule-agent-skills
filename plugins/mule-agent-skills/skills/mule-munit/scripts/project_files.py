"""Read what a Mule project keeps outside its configuration files: its POMs with their parents, the jars of its
dependencies in the local Maven repository, and its property files. Shared by the check scripts; reads only.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import shutil
import xml.etree.ElementTree as ET
import xml.parsers.expat
import zipfile
from pathlib import Path

import mini_yaml

# Why an XML file cannot be read. ValueError and LookupError: the parser of Python does not know the encoding in the XML
# declaration, such as GB2312, or knows no encoding of this name; Java, which Mule and Maven use, reads more of them.
XML_ERRORS = (OSError, ET.ParseError, xml.parsers.expat.ExpatError, ValueError, LookupError)

# Properties that need no property file: the built-in ones, from "Configuring Properties" in the Mule 4.9 documentation;
# the one that MUnit gives a test run, from "Dynamic Directories" in the MUnit documentation; and the system properties
# that every JVM sets, from System.getProperties in the Java 17 documentation.
BUILT_IN_PROPERTIES = frozenset(
    {
        "app.home",
        "app.name",
        "domain.name",
        "api.name",
        "mule.home",
        "munit.temporary.directory",
        "java.class.path",
        "java.class.version",
        "java.home",
        "java.io.tmpdir",
        "java.library.path",
        "java.runtime.name",
        "java.runtime.version",
        "java.specification.name",
        "java.specification.vendor",
        "java.specification.version",
        "java.vendor",
        "java.vendor.url",
        "java.vendor.version",
        "java.version",
        "java.version.date",
        "java.vm.name",
        "java.vm.specification.name",
        "java.vm.specification.vendor",
        "java.vm.specification.version",
        "java.vm.vendor",
        "java.vm.version",
        "file.encoding",
        "file.separator",
        "line.separator",
        "native.encoding",
        "os.arch",
        "os.name",
        "os.version",
        "path.separator",
        "user.dir",
        "user.home",
        "user.name",
    }
)
PROPERTY_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "f": "\f"}


def split_options(options: str, *, windows: bool) -> list[str]:
    """The options of MAVEN_OPTS. On Windows only " is a quote, and a backslash is part of a path."""
    if not windows:
        return shlex.split(options)
    return [option.replace('"', "") for option in re.findall(r'(?:"[^"]*"|[^\s"])+', options)]


def local_repository(project: Path | None = None) -> Path:
    """Maven's local repository, looked for in the order of Maven 3.9 (the options measured): -Dmaven.repo.local in
    MAVEN_ARGS, in .mvn/maven.config of the project or the nearest folder above it that has a folder .mvn, and in
    MAVEN_OPTS; localRepository in ~/.m2/settings.xml; else ~/.m2/repository. Without a project, .mvn is not read. A
    relative path starts in the project, where these scripts start Maven."""
    base = Path.cwd() if project is None else project
    named = (
        _repository_option(os.environ.get("MAVEN_ARGS", ""))
        or (_maven_config(project) if project is not None else "")
        or _repository_option(os.environ.get("MAVEN_OPTS", ""))
        or _settings_repository()
    )
    return base / Path(named).expanduser() if named else Path.home() / ".m2" / "repository"


REPOSITORY_OPTION = "-Dmaven.repo.local="


def _repository_option(options: str) -> str:
    with contextlib.suppress(ValueError):  # unbalanced quotes
        for option in reversed(split_options(options, windows=os.name == "nt")):
            if option.startswith(REPOSITORY_OPTION):
                return option[len(REPOSITORY_OPTION) :]
    return ""


def _maven_config(project: Path) -> str:
    """Maven 3.9 reads one option from each line, so a path can hold a space."""
    folder = next((f for f in (project.resolve(), *project.resolve().parents) if (f / ".mvn").is_dir()), None)
    if folder is None:
        return ""
    try:
        lines = (folder / ".mvn" / "maven.config").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return ""
    found = (line.strip()[len(REPOSITORY_OPTION) :] for line in lines if line.strip().startswith(REPOSITORY_OPTION))
    return ["", *found][-1]  # the last one wins


def copy_maven_folder(project: Path, copy: Path) -> None:
    """Copy .mvn, the Maven wrapper and maven.config, for a copy of the project in another place. Maven reads a relative
    -Dmaven.repo.local from the folder where it starts (measured with 3.9.11), so the copy names the full path."""
    if not (project / ".mvn").is_dir():
        return
    shutil.copytree(project / ".mvn", copy / ".mvn")
    config = copy / ".mvn" / "maven.config"
    with contextlib.suppress(OSError, UnicodeDecodeError):
        lines = config.read_text(encoding="utf-8").splitlines()
        full = [
            f"{REPOSITORY_OPTION}{project.resolve() / line.strip()[len(REPOSITORY_OPTION) :]}"
            if line.strip().startswith(REPOSITORY_OPTION)
            else line
            for line in lines
        ]
        if full != lines:
            config.write_text("\n".join(full) + "\n", encoding="utf-8")


def _settings_repository() -> str:
    """localRepository of ~/.m2/settings.xml, unless it holds something other than ${user.home} or ${env.NAME}."""
    try:
        root = ET.parse(Path.home() / ".m2" / "settings.xml").getroot()  # noqa: S314  # the user's own file, read only
    except XML_ERRORS:
        return ""
    text = next((e.text or "" for e in root if str(e.tag).rpartition("}")[2] == "localRepository"), "").strip()
    text = text.replace("${user.home}", str(Path.home()))
    text = re.sub(r"\$\{env\.([^}]+)\}", lambda m: os.environ.get(m[1], m[0]), text)
    return "" if "${" in text else text


def _artifact_id(pom: Path) -> str:
    with contextlib.suppress(*XML_ERRORS):
        root = ET.parse(pom).getroot()  # noqa: S314  # a POM, read only
        ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
        return (root.findtext(f"{ns}artifactId") or "").strip()
    return ""


def pom_walk(pom: Path, repository: Path) -> tuple[list[ET.Element], str | None]:
    """The POM chain, and groupId:artifactId:version of a parent that was looked for and not found."""
    chain: list[ET.Element] = []
    seen: set[Path] = set()
    current: Path | None = pom
    while current is not None and len(chain) < 10 and current.resolve() not in seen:
        seen.add(current.resolve())
        try:
            root = ET.parse(current).getroot()  # noqa: S314  # the project's own POM or one in the local repository
        except XML_ERRORS:
            break
        chain.append(root)
        ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
        parent = root.find(f"{ns}parent")
        if parent is None:
            break
        group, artifact, version = (
            (parent.findtext(f"{ns}{name}") or "").strip() for name in ("groupId", "artifactId", "version")
        )
        if not (group and artifact and version):
            break
        candidates = [repository.joinpath(*group.split("."), artifact, version, f"{artifact}-{version}.pom")]
        element = parent.find(f"{ns}relativePath")  # an empty <relativePath/> means: only the repository
        relative = "../pom.xml" if element is None else (element.text or "").strip()
        if relative:
            local = current.parent / relative
            candidates.insert(0, local / "pom.xml" if local.is_dir() else local)
        current = next((c for c in candidates if c.is_file() and _artifact_id(c) == artifact), None)
        if current is None:
            return chain, f"{group}:{artifact}:{version}"
    return chain, None


def pom_chain(pom: Path, repository: Path) -> list[ET.Element]:
    """The POM and its parents, nearest first: a parent from relativePath (default ../pom.xml) or the local
    repository. Stops at a parent that cannot be found, and after 10 levels."""
    return pom_walk(pom, repository)[0]


def keep_parent(root: ET.Element, project: Path, pom: Path) -> bool:
    """Point the parent of a copied POM at the project's parent file, because the copy lies in another folder; False
    when there is nothing to change."""
    ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
    parent = root.find(f"{ns}parent")
    if parent is None:
        return False
    element = parent.find(f"{ns}relativePath")
    relative = "../pom.xml" if element is None else (element.text or "").strip()
    if not relative:
        return False  # an empty relativePath: only the local repository
    original = project / relative
    original = original / "pom.xml" if original.is_dir() else original
    if not original.is_file():
        return False
    if element is None:
        element = ET.SubElement(parent, f"{ns}relativePath")
    element.text = Path(os.path.relpath(original.resolve(), pom.parent.resolve())).as_posix()
    return True


def version_numbers(version: str) -> tuple[int, ...] | None:
    """(4, 9, 0) for 4.9.0, 4.9.0-20250530 and 4.9.0:1e-java17, the form of CloudHub 2.0 and Runtime Fabric."""
    match = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?(?:[-:].*)?", version.strip())
    return tuple(int(part or 0) for part in match.groups()) if match else None


def runtime_versions(project: Path, deployment: str = "Deployment") -> dict[str, str]:
    """The Mule versions that the POM or its parents set, by element: runtimeVersion of the MUnit plugin (the tests)
    and muleVersion of a deployment section of the mule-maven-plugin. The nearest POM wins, also for a property.
    Without the element, the MUnit plugin takes the property munit.runtimeVersion, then runtimeVersion (measured with
    MUnit 3.7.5). deployment: the end of the names of the deployment sections to read.
    Profiles are not read, and a value that no POM resolves is left out."""
    chain = pom_chain(project / "pom.xml", local_repository(project))
    properties: dict[str, str] = {}
    values: dict[str, str] = {}
    munit = False
    for root in chain:
        ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
        for item in root.findall(f"{ns}properties/*"):
            if isinstance(item.tag, str):
                properties.setdefault(item.tag[len(ns) :], (item.text or "").strip())
        for path in ("plugins", f"pluginManagement/{ns}plugins"):
            for plugin in root.findall(f"{ns}build/{ns}{path}/{ns}plugin"):
                configuration = plugin.find(f"{ns}configuration")
                name = (plugin.findtext(f"{ns}artifactId") or "").strip()
                munit = munit or name == "munit-maven-plugin"
                found = []
                if configuration is not None and name == "munit-maven-plugin":
                    found = [("runtimeVersion", configuration.findtext(f"{ns}runtimeVersion"))]
                elif configuration is not None and name == "mule-maven-plugin":
                    sections = [s for s in configuration if isinstance(s.tag, str) and s.tag.endswith(deployment)]
                    found = [("muleVersion", section.findtext(f"{ns}muleVersion")) for section in sections]
                for element, value in found:
                    if value and value.strip():
                        values.setdefault(element, value.strip())
    named = properties.get("munit.runtimeVersion") or properties.get("runtimeVersion")
    if munit and named:
        values.setdefault("runtimeVersion", named)
    for _ in range(5):  # a property may name another property
        values = {
            key: re.sub(r"\$\{([^}]+)\}", lambda m: properties.get(m.group(1), m.group(0)), value)
            for key, value in values.items()
        }
    return {key: value for key, value in values.items() if version_numbers(value)}


def missing_parent(project: Path) -> str | None:
    """groupId:artifactId:version of a parent POM that is neither next to the project nor in the local Maven
    repository; None when every parent was found, or the walk stopped for another reason (a cycle, 10 levels,
    incomplete coordinates)."""
    return pom_walk(project / "pom.xml", local_repository(project))[1]


def build_writes(project: Path, folder: str) -> bool:
    """Whether the POM or a parent names src/main/<folder> as the place where a plugin writes files, such as the flows
    that a parent unpacks for several applications. Before the first build these files can be missing."""
    target = re.compile(rf"(?:^|[/\\])src[/\\]main[/\\]{re.escape(folder)}(?:[/\\]|\s*$)")
    for root in pom_chain(project / "pom.xml", local_repository(project)):
        for element in root.iter():
            names = [element.get(name, "") for name in ("todir", "tofile", "dest")]  # tasks of the antrun plugin
            if str(element.tag).rpartition("}")[2] == "outputDirectory":
                names.append(element.text or "")
            if any(target.search(name) for name in names):
                return True
    return False


def _version_key(version: str) -> tuple[tuple[int, ...], str]:
    numbers = tuple(int(part) for part in re.findall(r"\d+", version.split("-")[0]))
    return numbers, version


def _folders(folder: Path) -> list[Path]:
    try:
        return [p for p in folder.iterdir() if p.is_dir()]
    except OSError:
        return []


def dependency_jars(project: Path, without: tuple[str, ...] = (), repository: Path | None = None) -> list[Path]:
    """The jars of the project's dependencies that are in the local Maven repository.

    Dependencies, versions and properties also come from parent POMs found next to the project or in the local
    repository. Only the local repository is read, never the network. For a dependency whose version cannot
    be resolved, every local version of the artifact is returned. "without" names scopes to leave out, such as test.
    repository: another one than the project uses.
    """
    repository = local_repository(project) if repository is None else repository
    chain = pom_chain(project / "pom.xml", repository)
    properties: dict[str, str] = {}
    managed_raw: list[tuple[str, str, str, str]] = []  # (groupId, artifactId, version, scope), farthest POM first
    dependencies: list[tuple[ET.Element, str]] = []
    for root in reversed(chain):  # the nearest POM wins
        ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
        properties.update({c.tag[len(ns) :]: (c.text or "").strip() for c in root.findall(f"{ns}properties/*")})
        managed_raw.extend(
            (
                (dependency.findtext(f"{ns}groupId") or "").strip(),
                (dependency.findtext(f"{ns}artifactId") or "").strip(),
                (dependency.findtext(f"{ns}version") or "").strip(),
                (dependency.findtext(f"{ns}scope") or "").strip(),
            )
            for dependency in root.findall(f"{ns}dependencyManagement/{ns}dependencies/{ns}dependency")
        )
        # The nearest POM's dependencies come first, as on the classpath: the first jar with an entry wins.
        dependencies[:0] = [(d, ns) for d in root.findall(f"{ns}dependencies/{ns}dependency")]
    if chain:  # project.* names the project itself, with values it inherits from its parent
        ns = chain[0].tag[: chain[0].tag.index("}") + 1] if chain[0].tag.startswith("{") else ""
        for name in ("groupId", "version"):
            inherited = (chain[0].findtext(f"{ns}parent/{ns}{name}") or "").strip()
            properties[f"project.parent.{name}"] = inherited
            properties[f"project.{name}"] = (chain[0].findtext(f"{ns}{name}") or "").strip() or inherited
        properties["project.artifactId"] = (chain[0].findtext(f"{ns}artifactId") or "").strip()

    def resolve(text: str) -> str:
        for _ in range(5):  # a property may name another property
            text = re.sub(r"\$\{([^}]+)\}", lambda m: properties.get(m.group(1), m.group(0)), text)
        return text

    managed: dict[tuple[str, str], str] = {}
    scopes: dict[tuple[str, str], str] = {}
    for group, artifact, version, scope in managed_raw:
        if version:  # an entry without a version, such as one that only sets a scope, keeps the earlier version
            managed[(resolve(group), resolve(artifact))] = version
        if scope:
            scopes[(resolve(group), resolve(artifact))] = scope
    jars: list[Path] = []
    for dependency, ns in dependencies:
        group, artifact, version, classifier, scope = (
            resolve((dependency.findtext(f"{ns}{name}") or "").strip())
            for name in ("groupId", "artifactId", "version", "classifier", "scope")
        )
        if resolve(scope or scopes.get((group, artifact), "")) in without:
            continue
        version = version or resolve(managed.get((group, artifact), ""))
        if not (group and artifact) or "${" in group + artifact:
            continue
        folder = repository.joinpath(*group.split("."), artifact)
        # A version that cannot be resolved here, such as one from a parent POM that is not in the local
        # repository: every local version of the artifact is read.
        versions = (
            [version]
            if version and "${" not in version
            else sorted((p.name for p in _folders(folder)), key=_version_key, reverse=True)  # newest first
        )
        for found in versions:
            jar = folder / found / (f"{artifact}-{found}" + (f"-{classifier}" if classifier else "") + ".jar")
            if jar.is_file():
                jars.append(jar)
    return jars


def dependency_modules(project: Path) -> set[str]:
    """DataWeave modules in the jars of the project's dependencies that are in the local Maven repository."""
    modules: set[str] = set()
    for jar in dependency_jars(project):
        with contextlib.suppress(OSError, zipfile.BadZipFile), zipfile.ZipFile(jar) as archive:
            modules |= {
                "::".join(entry[: -len(".dwl")].split("/"))
                for entry in archive.namelist()
                if entry.endswith(".dwl") and not entry.startswith("META-INF/")
            }
    return modules


def deployment_properties(project: Path) -> dict[str, str]:
    """Keys that a deployment section of pom.xml sets as application properties, such as the properties and
    secureProperties of runtimeFabricDeployment in the mule-maven-plugin, with the section's name."""
    try:
        root = ET.parse(project / "pom.xml").getroot()  # noqa: S314  # the project's own POM, read only
    except XML_ERRORS:
        return {}
    keys: dict[str, str] = {}
    for section in root.iter():
        name = section.tag.rpartition("}")[2]
        if not name.endswith("Deployment"):
            continue
        for holder in section:
            if holder.tag.rpartition("}")[2] in ("properties", "secureProperties"):
                for item in holder:
                    if isinstance(item.tag, str):
                        keys.setdefault(item.tag.rpartition("}")[2], name)
    return keys


def local_file(project: Path, bases: tuple[Path, ...], name: str) -> Path | None:
    """Return the project file an import names, or None when it is not a file inside the project."""
    for base in bases:
        candidate = (base / name).resolve()
        try:
            relative = candidate.relative_to(project.resolve())
        except ValueError:
            continue
        if candidate.is_file():
            return project / relative
    return None


def _flatten(node: mini_yaml.Node, prefix: str, entries: dict[str, str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            _flatten(value, f"{prefix}.{key}" if prefix else key, entries)
    elif prefix:
        entries[prefix] = node if isinstance(node, str) else ""  # a list is not one value


def _check_escapes(line: str) -> None:
    """Raise ValueError for a malformed \\uxxxx escape: java.util.Properties then rejects the whole file."""
    i = 0
    while i < len(line):
        if line[i] == "\\" and i + 1 < len(line):
            if line[i + 1] == "u" and not re.fullmatch(r"[0-9A-Fa-f]{4}", line[i + 2 : i + 6]):
                key = re.match(r"(?:\\.|[^\s=:\\])*", line)
                # Never text of the value, which can be a secret.
                where = f"'{line[: i + 6]}'" if key is None or i < key.end() else f"the value of '{key[0]}'"
                raise ValueError(f"malformed \\uxxxx escape in {where}")
            i += 2
        else:
            i += 1


def _property_entry(line: str) -> tuple[str, str]:
    """Return the key and the value of a logical .properties line, decoded as java.util.Properties does."""

    def decode(i: int, stop: str) -> tuple[str, int]:
        out: list[str] = []
        while i < len(line) and line[i] not in stop:
            if line[i] != "\\" or i + 1 == len(line):
                out.append(line[i])
                i += 1
                continue
            escaped = line[i + 1]
            if escaped == "u":
                out.append(chr(int(line[i + 2 : i + 6], 16)))
                i += 6
            else:
                out.append(PROPERTY_ESCAPES.get(escaped, escaped))
                i += 2
        return "".join(out), i

    key, i = decode(0, "=: \t\f")
    while i < len(line) and line[i] in " \t\f":
        i += 1
    if i < len(line) and line[i] in "=:":
        i += 1
        while i < len(line) and line[i] in " \t\f":
            i += 1
    return key, decode(i, "")[0]


def read_properties(path: Path) -> dict[str, str]:
    """Return the keys and values of a YAML or .properties file; raise ValueError when it cannot be read."""
    entries: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        if path.suffix.lower() != ".properties":
            raise
        text = path.read_text(encoding="latin-1")  # Mule 4.9.22 loads such a file
    if path.suffix.lower() in (".yaml", ".yml"):
        _flatten(mini_yaml.loads(text), "", entries)
        return entries
    logical: list[str] = []
    for raw in re.split(r"\r\n|\r|\n", text):
        line = raw.lstrip(" \t\f")
        if not "".join(logical) and (not line or line[0] in "#!"):
            logical = []  # Java starts a new line here, even after a continuation of an empty line
            continue
        trailing = len(line) - len(line.rstrip("\\"))
        logical.append(line[:-1] if trailing % 2 else line)
        if not trailing % 2:
            _check_escapes("".join(logical))
            entries.update([_property_entry("".join(logical))])
            logical = []
    if logical:  # a continuation at the end of the file still ends a line
        _check_escapes("".join(logical))
        entries.update([_property_entry("".join(logical))])
    entries.pop("", None)
    return entries


def read_property_keys(path: Path) -> set[str]:
    """Return the keys of a YAML or .properties file; raise ValueError when it cannot be read."""
    return set(read_properties(path))
