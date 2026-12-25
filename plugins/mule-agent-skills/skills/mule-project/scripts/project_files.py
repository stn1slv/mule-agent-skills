"""Read what a Mule project keeps outside its configuration files: its POMs with their parents, the jars of its
dependencies in the local Maven repository, and its property files. Shared by the check scripts; reads only.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import mini_yaml

PROPERTY_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "f": "\f"}


def split_options(options: str, *, windows: bool) -> list[str]:
    """The options of MAVEN_OPTS. On Windows only " is a quote, and a backslash is part of a path."""
    if not windows:
        return shlex.split(options)
    return [option.replace('"', "") for option in re.findall(r'(?:"[^"]*"|[^\s"])+', options)]


def local_repository() -> Path:
    """Maven's local repository: -Dmaven.repo.local in MAVEN_OPTS, else ~/.m2/repository."""
    with contextlib.suppress(ValueError):  # unbalanced quotes
        for option in split_options(os.environ.get("MAVEN_OPTS", ""), windows=os.name == "nt"):
            if option.startswith("-Dmaven.repo.local="):
                return Path(option.split("=", 1)[1]).expanduser()
    return Path.home() / ".m2" / "repository"


def _artifact_id(pom: Path) -> str:
    with contextlib.suppress(OSError, ET.ParseError):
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
        except (OSError, ET.ParseError):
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


def version_numbers(version: str) -> tuple[int, ...] | None:
    """(4, 9, 0) for 4.9.0, 4.9.0-20250530 and 4.9.0:1e-java17, the form of CloudHub 2.0 and Runtime Fabric."""
    match = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?(?:[-:].*)?", version.strip())
    return tuple(int(part or 0) for part in match.groups()) if match else None


def runtime_versions(project: Path) -> dict[str, str]:
    """The Mule versions that the POM or its parents set, by element: runtimeVersion of the MUnit plugin (the tests)
    and muleVersion of a deployment section of the mule-maven-plugin. The nearest POM wins, also for a property.
    Profiles are not read, and a value that no POM resolves is left out."""
    chain = pom_chain(project / "pom.xml", local_repository())
    properties: dict[str, str] = {}
    values: dict[str, str] = {}
    for root in chain:
        ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
        for item in root.findall(f"{ns}properties/*"):
            if isinstance(item.tag, str):
                properties.setdefault(item.tag[len(ns) :], (item.text or "").strip())
        for path in ("plugins", f"pluginManagement/{ns}plugins"):
            for plugin in root.findall(f"{ns}build/{ns}{path}/{ns}plugin"):
                configuration = plugin.find(f"{ns}configuration")
                name = (plugin.findtext(f"{ns}artifactId") or "").strip()
                found = []
                if configuration is not None and name == "munit-maven-plugin":
                    found = [("runtimeVersion", configuration.findtext(f"{ns}runtimeVersion"))]
                elif configuration is not None and name == "mule-maven-plugin":
                    sections = [s for s in configuration if isinstance(s.tag, str) and s.tag.endswith("Deployment")]
                    found = [("muleVersion", section.findtext(f"{ns}muleVersion")) for section in sections]
                for element, value in found:
                    if value and value.strip():
                        values.setdefault(element, value.strip())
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
    return pom_walk(project / "pom.xml", local_repository())[1]


def _version_key(version: str) -> tuple[tuple[int, ...], str]:
    numbers = tuple(int(part) for part in re.findall(r"\d+", version.split("-")[0]))
    return numbers, version


def _folders(folder: Path) -> list[Path]:
    try:
        return [p for p in folder.iterdir() if p.is_dir()]
    except OSError:
        return []


def dependency_jars(project: Path, without: tuple[str, ...] = ()) -> list[Path]:
    """The jars of the project's dependencies that are in the local Maven repository.

    Dependencies, versions and properties also come from parent POMs found next to the project or in the local
    repository. Only the local repository is read, never the network. For a dependency whose version cannot
    be resolved, every local version of the artifact is returned. "without" names scopes to leave out, such as test.
    """
    repository = local_repository()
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
    except (OSError, ET.ParseError):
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
                raise ValueError(f"malformed \\uxxxx escape in '{line[: i + 6]}'")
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
    text = path.read_text(encoding="utf-8")
    entries: dict[str, str] = {}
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
