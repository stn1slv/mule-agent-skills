"""Show what the schemas of Mule and of the project's connectors allow, or check files against them, without Maven.

Usage:
    python3 mule_schema.py describe NAME... [--project DIR]
    python3 mule_schema.py check [FILE...] [--project DIR]
    Both take --maven PATH, and --offline, which changes nothing: this script never downloads.

``describe email:send`` prints the attributes of an element (required ones, allowed values, defaults) and its
children in their order, and for an operation or a source what it returns: the payload, and the fields of
``attributes``. ``describe email:`` lists the elements of a namespace. A name without a prefix is a core element, such
as ``flow``. ``check`` validates configuration files and MUnit suites (default: all of them) as the
Mule Maven plugin does, by the schemaLocation of each file, and names what is allowed.
A file that is not well-formed is an error too.

The schemas are those of the connector versions in pom.xml. Most connector jars hold none: the Mule Maven plugin
generates them, so the script runs the same classes. It needs in the local Maven repository a mule-maven-plugin 4.10
or later with its framework (a build with that version puts them there; the project itself can use an older one),
JDK 17 and Maven 3.9. It downloads nothing. The first use takes some seconds; then the schemas are in
target/mule-agent-skills/schemas. Maven runs only on a pom.xml of this script, never on the project's.

Not judged: a connector whose schema cannot be generated or whose version pom.xml does not tell, and everything
that no schema says, such as a config-ref without a target. mule_validate.py checks more.

Output of check: {"check", "status", "complete", "unchecked", "findings"}. status: "clean", "errors" or "environment"
(no schemas). "unchecked" names the connectors without a schema: "complete" is then false, and their elements were
not checked.
Exit codes: 0 done, 1 errors found or a name that no schema has, 2 usage error, 3 no schemas.
"""

from __future__ import annotations

import os  # isort: skip
import sys  # isort: skip

# python3 -I or -P leaves the script's own folder off sys.path, and the scripts import each other from it.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _python_check  # noqa: F401  # isort: skip  # before the other imports: a clear message on Python < 3.9

import argparse
import contextlib
import difflib
import json
import re
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mule_validate
import project_files

CHECK = "mule-schema"
HERE = Path(__file__).resolve().parent
ENGLISH = "-Duser.language=en"  # the messages of Java are read as English text
OUTPUT = "returns.tsv"  # what the operations and sources of a connector return
MESSAGES = (
    "inside foreach or parallel-foreach read payload and attributes, not payload.attributes; "
    "in DataWeave over the list read item.payload and item.attributes"
)
# MuleSoft's Maven client fails when the resolver of Maven 3.9.16 stands next to its own older one, which happens where
# no build has downloaded all jars of the older one. This switch of the client avoids it. It writes a folder .locks into
# the local repository, so it is only the second try.
OWN_LOCKS = "-Dmule.maven.client.concurrent.local.repository=true"
RESOLVER_ERROR = re.compile(r"NameMapper|getCause\(\)")  # the client itself fails while it reports the first one
NATIVE = "mbcs" if os.name == "nt" else "utf-8"  # what Java reads in an argument file and writes to a pipe
NAMESPACE = "http://www.mulesoft.org/schema/mule/"
CORE = NAMESPACE + "core"
XS = "{http://www.w3.org/2001/XMLSchema}"
PLUGIN = ("org", "mule", "tools", "maven", "mule-maven-plugin")
FRAMEWORK = ("com", "mulesoft", "mule", "framework")
REFERENCES = {"type", "base", "ref", "substitutionGroup", "itemType", "memberTypes"}  # attributes that hold names
MANY = 12  # more alternatives than this are not listed
DEEP = 6  # describe shows the content of the children and of their children
LOCK_SECONDS = 180

Coordinates = tuple[str, str, str]  # groupId, artifactId, version


class SchemaError(Exception):
    """The schemas cannot be generated here; the text says why."""


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text))


def plugins(project: Path) -> list[Coordinates]:
    """The Mule plugins (connectors, modules, MUnit) of pom.xml that the local repository holds in one version."""
    # Not the repository that .mvn/maven.config of the project names: Java runs classes of these jars, and the project
    # may be untrusted.
    repository = project_files.local_repository()
    found: dict[tuple[str, str], set[str]] = {}
    for jar in project_files.dependency_jars(project, repository=repository):
        if jar.name.endswith("-mule-plugin.jar"):
            *group, artifact, version, _ = jar.relative_to(repository).parts
            found.setdefault((".".join(group), artifact), set()).add(version)
    # Several versions: pom.xml does not tell which one, and the schemas differ.
    return [(group, artifact, min(versions)) for (group, artifact), versions in found.items() if len(versions) == 1]


def _output(project: Path) -> Path:
    return project / "target" / "mule-agent-skills" / "schemas"


def _failed(project: Path) -> dict[str, str]:
    try:
        failed = json.loads((_output(project) / "failed.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return failed if isinstance(failed, dict) else {}


def missing(project: Path) -> list[Coordinates]:
    """The plugins of pom.xml whose schemas are not there yet and were not tried."""
    out, failed = _output(project), _failed(project)
    # Without the output file, the folder is from an earlier version of this script.
    return [
        p for p in plugins(project) if not (out / f"{p[1]}-{p[2]}" / OUTPUT).is_file() and ":".join(p) not in failed
    ]


def folders(project: Path) -> list[Path]:
    """The folders with the schemas of this project that are there now: the newest runtime, then the plugins."""
    out = _output(project)
    core = sorted((p for p in out.glob("mule-[0-9]*") if p.is_dir()), key=lambda p: _version(p.name))[-1:]
    return core and core + [p for p in (out / f"{a}-{v}" for _, a, v in plugins(project)) if p.is_dir()]


def _tools() -> Path:
    """A folder for the unpacked framework and compiled classes that only this user can change."""
    user = os.getuid() if hasattr(os, "getuid") else None
    folder = Path(tempfile.gettempdir()) / f"mule-agent-skills-schema-{user or 'user'}"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    status = folder.lstat()
    if folder.is_symlink() or (user is not None and (status.st_uid != user or status.st_mode & 0o077)):
        raise SchemaError(f"{folder} belongs to another user or is open to others")
    return folder


def _java(name: str) -> str:
    home = os.environ.get("JAVA_HOME")
    suffix = ".exe" if os.name == "nt" else ""
    path = Path(home, "bin", name + suffix) if home else None
    found = str(path) if path and path.is_file() else shutil.which(name)
    if not found:
        raise SchemaError("no JDK was found: set JAVA_HOME to a JDK 17")
    return found


def _run(command: list[str], folder: Path) -> str:
    """Run Java or Maven in a folder of this script. Never in the project: Maven reads .mvn/jvm.config of the folder
    where it starts, so an untrusted project could run code."""
    try:
        done = subprocess.run(  # noqa: S603  # Java or Maven with arguments of this script
            command,
            cwd=folder,
            capture_output=True,
            text=True,
            encoding=NATIVE,
            errors="replace",
            timeout=120,
            check=False,
            creationflags=0x08000000 if os.name == "nt" else 0,  # CREATE_NO_WINDOW
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        raise SchemaError(f"{Path(command[0]).name} did not run: {err}") from err
    if done.returncode:
        lines = [line for line in (done.stderr + done.stdout).splitlines() if "ERROR" in line or "rror:" in line]
        raise SchemaError(f"{Path(command[0]).name} failed: {(lines or ['no message'])[0][:300]}")
    return done.stdout


def _unpack(archive: Path, target: Path) -> Path:
    with zipfile.ZipFile(archive) as file:
        if target.is_dir() and not all(_there(target, entry) for entry in file.infolist()):
            shutil.rmtree(target)  # a cleaner of the temporary folder deleted some of it
        if not target.is_dir():
            with _part(target) as part:
                file.extractall(part)  # from the local Maven repository; extractall refuses paths outside
    return next((lib.parent for lib in target.glob("*/lib")), target)  # the archive has one folder at its top


def _there(target: Path, entry: zipfile.ZipInfo) -> bool:
    try:
        return entry.is_dir() or (target / entry.filename).stat().st_size == entry.file_size
    except OSError:
        return False


@contextlib.contextmanager
def _part(target: Path) -> Iterator[Path]:
    """A new folder that becomes the target when the block ends without an error, and is deleted otherwise."""
    part = Path(tempfile.mkdtemp(prefix="part-", dir=target.parent))
    try:
        yield part
        with contextlib.suppress(OSError):  # another process was faster
            part.rename(target)
    finally:
        shutil.rmtree(part, ignore_errors=True)


@dataclass
class _Framework:
    """The files of a Mule Maven plugin that generate schemas."""

    plugin: str
    version: str  # of the runtime
    runtime: Path
    implementation: Path


def _framework(repository: Path) -> _Framework:
    """The newest mule-maven-plugin 4.10 or later in the local repository that has its framework there too."""
    folder = repository.joinpath(*PLUGIN)
    versions = [p.name for p in folder.iterdir() if re.fullmatch(r"\d+(\.\d+)+", p.name)] if folder.is_dir() else []
    for version in sorted(versions, key=_version, reverse=True):
        try:
            with zipfile.ZipFile(folder / version / f"mule-maven-plugin-{version}.jar") as jar:
                text = jar.read("artifact-info.properties").decode("utf-8")
        except (OSError, KeyError, zipfile.BadZipFile):
            continue
        info = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
        framework, runtime = info.get("muleFrameworkLatestVersion"), info.get("muleRuntimeLatestVersion")
        if framework and runtime:
            base = repository.joinpath(*FRAMEWORK)
            bundle = base / "mule-framework-latest-bundle" / framework / f"mule-framework-latest-bundle-{framework}.zip"
            implementation = base / "mule-framework" / framework / f"mule-framework-{framework}-dependencies.zip"
            if bundle.is_file() and implementation.is_file():
                return _Framework(version, runtime.strip(), bundle, implementation)
    raise SchemaError(
        "the local Maven repository has no mule-maven-plugin 4.10 or later with its framework, which generates the "
        "schemas. A build of any Mule application with mule-maven-plugin 4.10.3 downloads them"
    )


def _class_path(tools: Path, plugin: str, repository: Path, chosen: str | None = None) -> list[str]:
    """The jars of the Mule Maven plugin, as Maven lists them for a project that has only this plugin."""
    saved = tools / f"class-path-{plugin}.json"
    with contextlib.suppress(OSError, ValueError):
        jars = json.loads(saved.read_text(encoding="utf-8"))
        if all(Path(jar).is_file() for jar in jars):
            return list(jars)
    folder = tools / f"maven-{plugin}"
    folder.mkdir(exist_ok=True)
    (folder / "pom.xml").write_text(
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>'
        "<groupId>local</groupId><artifactId>schemas</artifactId><version>1</version><packaging>pom</packaging>"
        "<build><plugins><plugin><groupId>org.mule.tools.maven</groupId><artifactId>mule-maven-plugin</artifactId>"
        f"<version>{plugin}</version><extensions>true</extensions></plugin></plugins></build></project>\n",
        encoding="utf-8",
    )
    try:
        maven = mule_validate.select_maven(folder, chosen)
    except mule_validate.MavenEnvironmentError as err:
        raise SchemaError(str(err)) from err
    # Maven notes for each file from which repository it came, and offline it refuses a file from one that this pom.xml
    # does not name. With another name for that note it takes every file that is there.
    tracking = "-Daether.enhancedLocalRepository.trackingFilename=not-used"
    log = _run([*maven, "-o", "-B", "-X", tracking, "-f", str(folder / "pom.xml"), "validate"], folder)
    realm = re.search(
        r"Populating class realm extension>org\.mule\.tools\.maven:mule-maven-plugin:.*\n((?:.*Included:.*\n)+)", log
    )
    if not realm:
        raise SchemaError("Maven did not list the classes of the mule-maven-plugin")
    jars = []
    for name in re.findall(r"Included: (\S+)", realm[1]):
        group, artifact, *classifier, version = [part for part in name.split(":") if part != "jar"]
        file = "-".join([artifact, version, *classifier]) + ".jar"
        path = repository.joinpath(*group.split("."), artifact, version, file)
        if path.is_file():
            jars.append(str(path))
        # The plugin uses its own version of Maven's resolver; Maven leaves the jars that it has itself out of the list.
        if artifact == "maven-resolver-supplier":
            own = repository.joinpath(*group.split(".")).glob(f"maven-resolver-*/{version}/*-{version}.jar")
            jars[:0] = sorted(map(str, own))
    home = re.search(r"Maven home: (.+)|maven\.home[ =]+(\S.*)", _run([*maven, "-v"], folder))
    if home:
        jars += sorted(map(str, Path((home[1] or home[2]).strip(), "lib").glob("*.jar")))
    _write(saved, json.dumps(jars))
    return jars


def _write(path: Path, text: str) -> None:
    handle, name = tempfile.mkstemp(prefix="part-", dir=path.parent)
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(text)
    for wait in (0.02, 0.1, 0.3, 0.0):
        try:
            os.replace(name, path)
            return
        except PermissionError:  # noqa: PERF203  # Windows, while another process has the file open
            time.sleep(wait)
    os.unlink(name)


@contextlib.contextmanager
def _lock(out: Path) -> Iterator[None]:
    """One process generates; another one waits for it."""
    path, end = out / "lock", time.time() + LOCK_SECONDS
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if path.stat().st_mtime < time.time() - LOCK_SECONDS:
                    path.unlink()  # its process was stopped
            if time.time() > end:
                raise SchemaError("another process is still generating the schemas") from None
            time.sleep(0.2)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def _generate(
    needed: list[Coordinates], options: list[str], framework: _Framework, unpacked: tuple[Path, Path], out: Path
) -> dict[str, str]:
    """Write the schemas of the plugins into the folder; return the plugins that failed, with the reason."""
    repository, tools = project_files.local_repository(), _tools()
    arguments = tools / f"arguments-{os.getpid()}"
    with tempfile.TemporaryDirectory(prefix="part-", dir=out) as part:
        words = [ENGLISH, *options, str(HERE / "MuleSchemas.java"), part, *map(str, unpacked)]
        words += [framework.version, str(repository), *(":".join(p) for p in needed)]
        quoted = ('"' + word.replace("\\", "\\\\").replace('"', '\\"') + '"' for word in words)
        try:
            arguments.write_text("\n".join(quoted), encoding=NATIVE)  # too long for a Windows command line
            log = _run([_java("java"), f"@{arguments}"], tools)
        except UnicodeEncodeError as err:
            raise SchemaError(
                f"Java cannot read this path with the code page of this Windows: {err.object[:300]}"
            ) from err
        finally:
            arguments.unlink(missing_ok=True)
        # The runtime first: when the script is stopped here, the next call sees which connectors are missing.
        for folder in sorted(Path(part).iterdir(), key=lambda p: p.name != f"mule-{framework.version}"):
            if not (out / folder.name).exists():
                folder.rename(out / folder.name)
            elif (folder / OUTPUT).is_file():
                (folder / OUTPUT).replace(out / folder.name / OUTPUT)
    return dict(line.split(" ", 2)[1:] for line in log.splitlines() if line.startswith("failed "))


def prepare(project: Path, maven: str | None = None) -> None:
    """Generate the schemas that are missing. Raises SchemaError when that is not possible here."""
    out = _output(project)
    if not (project / "pom.xml").is_file():
        raise SchemaError(f"{project} has no pom.xml")
    if folders(project) and not missing(project):
        return
    out.mkdir(parents=True, exist_ok=True)
    with _lock(out):
        needed = missing(project)
        if not needed and folders(project):
            return
        if not needed:
            raise SchemaError("pom.xml names no Mule plugin that is in the local Maven repository")
        repository, tools = project_files.local_repository(), _tools()
        framework = _framework(repository)
        with _lock(tools):  # sessions of other projects use the same folder
            jars = _class_path(tools, framework.plugin, repository, maven)
            runtime = _unpack(framework.runtime, tools / framework.runtime.stem)
            implementation = _unpack(framework.implementation, tools / framework.implementation.stem)
        java = ["-cp", os.pathsep.join(jars)]
        failed = _generate(needed, java, framework, (runtime, implementation), out)
        if any(RESOLVER_ERROR.search(reason) for reason in failed.values()) and os.access(repository, os.W_OK):
            failed = _generate(needed, [OWN_LOCKS, *java], framework, (runtime, implementation), out)
        if failed and not folders(project):  # not the fault of one connector: try again next time
            raise SchemaError(f"no schema could be generated: {next(iter(failed.values()))[:300]}")
        if failed:
            _write(out / "failed.json", json.dumps({**_failed(project), **failed}, indent=1))


def _classes(tools: Path) -> Path:
    """The compiled SchemaCheck."""
    source = HERE / "SchemaCheck.java"
    # For Java 11, so that classes that a newer JDK compiled also run on an older one.
    target = tools / f"classes-11-{hash_of(source)}"
    if not (target / "SchemaCheck.class").is_file() or not (target / "SchemaCheck$Handler.class").is_file():
        shutil.rmtree(target, ignore_errors=True)  # a cleaner of the temporary folder deleted some of it
        with _part(target) as part:
            _run([_java("javac"), "-J" + ENGLISH, "--release", "11", "-d", str(part), str(source)], tools)
    return target


def hash_of(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


# ---------------------------------------------------------------- reading the schemas


@dataclass
class Element:
    """What a schema says about an element."""

    space: str
    name: str
    node: ET.Element
    parent: str = ""  # for an element that exists only inside another one


@dataclass
class Particle:
    """A child, or a group of children. kind: element, sequence, choice, all or any."""

    kind: str
    many: bool
    needed: bool
    element: Element | None = None
    parts: list[Particle] = field(default_factory=list)


class Schemas:
    """The schemas of a project, with the names that they define."""

    def __init__(self, found: list[Path]) -> None:
        self.elements: dict[tuple[str, str], Element] = {}
        self.local: dict[tuple[str, str], list[Element]] = {}
        self.types: dict[tuple[str, str], ET.Element] = {}
        self.groups: dict[tuple[str, str], ET.Element] = {}
        self.members: dict[tuple[str, str], list[Element]] = {}
        self.space: dict[ET.Element, str] = {}
        self.source: dict[str, str] = {}  # namespace: the folder that its schema comes from
        self.files: dict[str, str] = {}  # namespace: the name of its file
        self.prefixes: dict[str, str] = {}
        self.output: dict[str, list[str]] = {}  # element, as _plain writes it: its payload and attributes
        for folder in found:
            with contextlib.suppress(OSError):
                for line in (folder / OUTPUT).read_text(encoding="utf-8").splitlines():
                    name, part, text = line.split("\t")
                    self.output.setdefault(_plain(name), []).append(f"{part}: {text}")
            for path in sorted(folder.glob("*.xsd")):
                self._read(path, folder.name)

    def _read(self, path: Path, folder: str) -> None:
        """Read a file; every name in type, base, ref and so on becomes "namespace name"."""
        bindings: list[tuple[str, str]] = []
        depth: list[int] = []
        pending = 0
        root: ET.Element | None = None
        value: Any  # (prefix, namespace) for start-ns, else the element
        for event, value in ET.iterparse(path, ("start-ns", "start", "end")):  # noqa: S314  # generated by Mule
            if event == "start-ns":
                bindings.append(value)
                pending += 1
            elif event == "start":
                root = value if root is None else root
                depth.append(pending)
                pending = 0
                names = dict(bindings)
                for key in REFERENCES.intersection(value.keys()):
                    words = (word.rpartition(":") for word in value.get(key).split())
                    value.set(key, "|".join(f"{names.get(prefix, '')} {local}" for prefix, _, local in words))
            else:
                del bindings[len(bindings) - depth.pop() :]
        if root is None:
            return
        space = root.get("targetNamespace", "")
        self.source.setdefault(space, folder)
        self.files.setdefault(space, path.name)
        self.prefixes.setdefault(space, _prefix(space))
        for node in root.iter():
            self.space[node] = space
        for node in list(root):
            place = (space, node.get("name", ""))
            if node.tag == XS + "element":
                element = Element(space, place[1], node)
                self.elements.setdefault(place, element)
                if "substitutionGroup" in node.attrib:
                    self.members.setdefault(_key(node.attrib["substitutionGroup"]), []).append(element)
            elif node.tag in (XS + "complexType", XS + "simpleType"):
                self.types.setdefault(place, node)
            elif node.tag in (XS + "group", XS + "attributeGroup"):
                self.groups.setdefault((node.tag + space, place[1]), node)
            holder = f"{self.prefixes[space]}{place[1]}"
            for inner in node.iter(XS + "element"):
                if inner is not node and "name" in inner.attrib:
                    local = Element(space, inner.attrib["name"], inner, holder)
                    self.local.setdefault((space, local.name), []).append(local)

    def shown(self, element: Element) -> str:
        return self.prefixes.get(element.space, "") + element.name

    def find(self, name: str) -> list[Element]:
        """The elements with this name, such as email:send: the global one, else those inside other elements."""
        prefix, _, local = name.rpartition(":")
        spaces = [s for s, p in self.prefixes.items() if p.rstrip(":") == prefix] or [CORE] * (not prefix)
        for space in spaces:
            if (space, local) in self.elements:
                return [self.elements[(space, local)]]
        same: dict[str, Element] = {}
        for element in (e for space in spaces for e in self.local.get((space, local), [])):
            same.setdefault("\n".join(self.describe(element)[1:]), element)  # many places use the same type
        return list(same.values())

    def names(self, prefix: str) -> list[str]:
        spaces = [s for s, p in self.prefixes.items() if p.rstrip(":") == prefix]
        return sorted(e.name for (s, _), e in self.elements.items() if s in spaces and e.node.get("abstract") != "true")

    def _type(self, element: Element) -> ET.Element | None:
        node = element.node
        inner = node.find(XS + "complexType")
        inner = node.find(XS + "simpleType") if inner is None else inner
        return inner if inner is not None else self.types.get(_key(node.get("type", "")))

    def _bases(self, kind: ET.Element | None) -> list[ET.Element]:
        """The nodes that hold the content of a type, the one of its base first."""
        found: list[ET.Element] = []
        while kind is not None and len(found) < 20:
            content = next((c for c in kind if c.tag in (XS + "complexContent", XS + "simpleContent")), None)
            extension = (
                None
                if content is None
                else next(
                    iter(
                        content.iter(
                            XS + "extension",
                        )
                    ),
                    None,
                )
            )
            restriction = None if content is None else next(iter(content.iter(XS + "restriction")), None)
            node = extension if extension is not None else restriction if restriction is not None else kind
            found.insert(0, node)
            if extension is None:
                break
            kind = self.types.get(_key(extension.get("base", "")))
        return found

    def attributes(self, element: Element) -> dict[str, ET.Element]:
        found: dict[str, ET.Element] = {}

        def collect(node: ET.Element) -> None:
            for child in node:
                if child.tag == XS + "attribute" and child.get("use") != "prohibited" and "name" in child.attrib:
                    found[child.attrib["name"]] = child
                elif child.tag == XS + "attributeGroup" and "ref" in child.attrib:
                    space, name = _key(child.attrib["ref"])
                    group = self.groups.get((child.tag + space, name))
                    if group is not None:
                        collect(group)

        for node in self._bases(self._type(element)):
            collect(node)
        return found

    def children(self, element: Element) -> list[Particle]:
        found = []
        for node in self._bases(self._type(element)):
            for child in node:
                part = self._particle(child)
                if part:
                    found.append(part)
        return found

    def _particle(self, node: ET.Element) -> Particle | None:
        many = node.get("maxOccurs", "1") not in ("0", "1")
        needed = node.get("minOccurs", "1") != "0"
        if node.get("maxOccurs") == "0":
            return None
        if node.tag == XS + "element":
            if node.get("name") == "annotations":
                return None  # every element can have it, and nobody writes it
            if "ref" in node.attrib:
                target = self.elements.get(_key(node.attrib["ref"]))
                return Particle("element", many, needed, target) if target else None
            return Particle("element", many, needed, Element(self.space[node], node.get("name", ""), node))
        if node.tag == XS + "group" and "ref" in node.attrib:
            space, name = _key(node.attrib["ref"])
            group = self.groups.get((node.tag + space, name))
            parts = [p for p in map(self._particle, group if group is not None else ()) if p]
            return Particle("sequence", many, needed, None, parts) if parts else None
        for kind in ("sequence", "choice", "all"):
            if node.tag == XS + kind:
                parts = [p for p in map(self._particle, node) if p]
                return Particle(kind, many, needed, None, parts) if parts else None
        return Particle("any", many, needed) if node.tag == XS + "any" else None

    def inner(self, element: Element) -> list[Element]:
        """The elements that can be children, without the groups around them."""

        def flat(parts: list[Particle]) -> Iterator[Element]:
            for part in parts:
                if part.element:
                    yield part.element
                yield from flat(part.parts)

        return list(flat(self.children(element)))

    def concrete(self, element: Element) -> list[Element]:
        """The elements that can stand for this one: itself unless abstract, and its substitutes."""
        found = [] if element.node.get("abstract") == "true" else [element]
        for member in self.members.get((element.space, element.name), []):
            if member is not element:
                found += self.concrete(member)
        return found

    def has_text(self, element: Element) -> bool:
        kind = self._type(element)
        if kind is None or kind.tag == XS + "simpleType":
            return "type" in element.node.attrib or kind is not None
        mixed = any(node.get("mixed") == "true" for node in (kind, *kind.findall(XS + "complexContent")))
        return mixed or any(n.find(XS + "simpleContent") is not None for n in self._chain(kind))

    def _chain(self, kind: ET.Element | None) -> list[ET.Element]:
        found: list[ET.Element] = []
        while kind is not None and len(found) < 20:
            found.append(kind)
            base = next((e for e in kind.iter(XS + "extension")), None)
            kind = None if base is None else self.types.get(_key(base.get("base", "")))
        return found

    def values(self, attribute: ET.Element) -> list[str]:
        """The allowed values, when there is a list of them. A type can also allow an expression or ${property}."""
        found: list[str] = []

        def collect(node: ET.Element | None, depth: int) -> None:
            if node is None or depth > 6:
                return
            found.extend(e.get("value", "") for e in node.iter(XS + "enumeration"))
            for union in node.iter(XS + "union"):
                for name in filter(None, union.get("memberTypes", "").split("|")):
                    collect(self.types.get(_key(name)), depth + 1)

        inner = attribute.find(XS + "simpleType")
        collect(inner if inner is not None else self.types.get(_key(attribute.get("type", ""))), 0)
        return list(dict.fromkeys(found))

    def describe(self, element: Element, depth: int = 0) -> list[str]:
        """The text about an element: a line for each attribute and each child, in the order of the schema."""
        pad = "  " * depth
        lines = [f"{pad}<{self.shown(element)}>"]
        if element.parent and not depth:
            lines[0] += f" inside {element.parent}"
        for name, node in sorted(self.attributes(element).items(), key=lambda item: item[1].get("use") != "required"):
            values = self.values(node)
            notes = ["required"] if node.get("use") == "required" else []
            notes += [" | ".join(values)] if values else []
            notes += [f"default {node.get('default')}"] if node.get("default") else []
            lines.append(f"{pad}  {name}" + (f": {', '.join(notes)}" if notes else ""))
        if self.has_text(element):
            lines.append(f"{pad}  text, such as an expression")
        inner = [line for part in self.children(element) for line in self._describe_part(part, depth + 2)]
        if inner:
            lines += [f"{pad}  child elements, in this order:", *inner]
        returned = [] if element.parent or depth else self.output.get(_plain(self.shown(element)), [])
        if returned:
            lines += ["  returns:", *(f"    {line}" for line in sorted(returned))]
            if any(line.startswith("payload: list of messages") for line in returned):
                lines.append(f"    {MESSAGES}")
        return lines

    def _describe_part(self, part: Particle, depth: int) -> list[str]:
        pad = "  " * depth
        count = "" if part.needed else " (optional)"
        if part.many:
            count = " (one or more)" if part.needed else " (any number)"
        if part.kind == "any":
            return [f"{pad}any element{count}"]
        if part.element is not None:
            return self._describe_child(part.element, count, depth)
        if part.kind != "choice":
            return [line for p in part.parts for line in self._describe_part(p, depth)]
        choices = [self._describe_part(p, depth + 1) for p in part.parts]
        # A choice of several elements in a row, such as the trust store and the key store of tls:context: one line.
        deeper = f"{pad}    "
        rows = [
            choice if any(line.startswith(deeper) for line in choice) else [", then ".join(map(str.strip, choice))]
            for choice in choices
            if choice
        ]
        inner = [line if line.startswith("  ") else f"{pad}  {line}" for row in rows for line in row]
        if len(inner) == 1:
            return [pad + inner[0].strip()]
        return [f"{pad}one of these{count}:", *inner] if inner else []

    def _describe_child(self, element: Element, count: str, depth: int) -> list[str]:
        pad = "  " * depth
        known = self.elements.get((element.space, element.name))
        if known is None or known.node is not element.node:  # it exists only here, so show what it holds
            whole = self.describe(element, depth)
            if depth >= DEEP and len(whole) > 1:
                return [f"{pad}<{self.shown(element)}>{count}: describe {self.shown(element)} shows it"]
            return [whole[0] + count, *whole[1:]]
        concrete = self.concrete(element)
        names = [self.shown(e) for e in concrete]
        if len(names) > MANY:
            return [f"{pad}{_family(element.name)}{count}, such as {', '.join(names[:3])}"]
        inside = self._needed(concrete[0]) if len(names) == 1 else []
        note = f", needs {' or '.join(inside)} inside" if inside else ""
        return [pad + " | ".join(f"<{name}>" for name in names) + count + note] if names else []

    def _needed(self, element: Element) -> list[str]:
        """The children of which an element needs one to be valid: an empty tls:context is refused."""

        def first(part: Particle) -> list[str]:
            """The elements that this part needs one of; none when it can be left out."""
            if not part.needed or part.kind == "any":
                return []
            if part.element is not None:
                names = [f"<{self.shown(e)}>" for e in self.concrete(part.element)]
                return [_family(part.element.name)] if len(names) > MANY else names
            found = [first(p) for p in part.parts]
            if part.kind == "choice":
                return [name for names in found for name in names] if all(found) else []
            return next((names for names in found if names), [])

        return list(dict.fromkeys(next(filter(None, map(first, self.children(element))), [])))


def _family(name: str) -> str:
    if "source" in name:
        return "a source (listener or scheduler)"
    if re.search(r"processor|operator|mixed-content", name):
        return "processors"
    return name


def _key(name: str) -> tuple[str, str]:
    space, _, local = name.partition(" ")
    return space, local


def _plain(name: str) -> str:
    """The extension model calls an operation bulkInsert, its element is bulk-insert."""
    return name.replace("-", "").lower()


OWN_PREFIXES = {"ee/core": "ee", "mule-apikit": "apikit"}  # end of the namespace: the prefix that everybody uses


def _prefix(space: str) -> str:
    """The usual prefix of a namespace: none for the core, a few of their own, else its last part."""
    if space == CORE:
        return ""
    name = space[len(NAMESPACE) :] if space.startswith(NAMESPACE) else space.rstrip("/").rsplit("/", 1)[-1]
    return OWN_PREFIXES.get(name, name.rsplit("/", 1)[-1]) + ":"


# ---------------------------------------------------------------- check

_NOT_WELL_FORMED = "not well-formed: "  # SchemaCheck.java writes this in front of the parser's message
_NAME = re.compile(r'"([^"]*)":([\w.-]+)')  # an element in a message: "namespace":name
_NO_ATTRIBUTE = re.compile(r"cvc-complex-type\.3\.2\.2: Attribute '([^']+)' is not allowed .* element '([^']+)'")
_NEEDS_ATTRIBUTE = re.compile(r"cvc-complex-type\.4: Attribute '([^']+)' must appear on element '([^']+)'")
_BAD_VALUE = re.compile(r"cvc-attribute\.3: The value '(.*)' of attribute '([^']+)' on element '([^']+)' is not valid")
_NO_TEXT = re.compile(r"cvc-complex-type\.2\.3: Element '([^']+)' cannot have character")
_NOT_HERE = re.compile(r"cvc-complex-type\.2\.4\.[a-z]+: Invalid content was found starting with element '([^']+)'")
_NOT_COMPLETE = re.compile(r"cvc-complex-type\.2\.4\.[a-z]+: The content of element '([^']+)' is not complete")
_EXPECTED = re.compile(r"One of '(.*)' is expected")
# The validator says first what is wrong with a value, then for which attribute.
_VALUE_ALONE = re.compile(r"cvc-(?!attribute|elt|complex-type|type|assess|id)[\w-]+")


def configuration_files(project: Path) -> list[Path]:
    roots = (project.joinpath("src", *parts) for parts in (("main", "mule"), ("test", "munit")))
    return [path for root in roots if root.is_dir() for path in sorted(root.rglob("*.xml"))]


def check(project: Path, files: list[Path]) -> list[tuple[Path, int, str]]:
    """(file, line, message) of what the schemas refuse. The schemas must be there already."""
    found = folders(project)
    result = _wrong_addresses(files, found)
    tools = _tools()
    given = {str(file.resolve()): file for file in files}  # Java starts in another folder
    output = _run(
        [
            _java("java"),
            "-XX:TieredStopAtLevel=1",
            ENGLISH,
            "-Dfile.encoding=UTF-8",
            "-cp",
            str(_classes(tools)),
            "SchemaCheck",
            *map(str, found),
            "--",
            *given,
        ],
        tools,
    )
    rows = [line.split("\t", 2) for line in output.splitlines() if line.count("\t") >= 2]
    wrong = {str(file.resolve()) for file, _, _ in result}  # the element mule is then unknown too: not a second problem
    rows = [row for row in rows if not (row[0] in wrong and row[2].startswith("cvc-elt.1"))]
    if not rows:
        return result
    schemas = Schemas(found)
    for file in dict.fromkeys(row[0] for row in rows):
        unlocated = _missing_locations(given[file], schemas)
        if unlocated:
            pairs = " ".join(f"{space} {url}" for space, url in unlocated.items())
            result.append((given[file], 1, f"Mule refuses the file: add to xsi:schemaLocation: {pairs}"))
        own = [(int(line), message) for name, line, message in rows if name == file]
        own = [(line, message) for line, message in own if not any(f'"{s}":' in message[:300] for s in unlocated)]
        values = {line for line, message in own if _BAD_VALUE.match(message)}
        for line, message in own:
            if not (line in values and _VALUE_ALONE.match(message)):
                result.append((given[file], line, explain(message, schemas)))
    return result


# Files of the core namespace in the jars of Mule 4.9.22, beside the mule.xsd that Mule itself writes.
CORE_FILES = {"mule.xsd", "mule-core.xsd", "mule-core-common.xsd"}


def _blank(comment: re.Match[str]) -> str:
    return "\n" * comment[0].count("\n")


def _wrong_addresses(files: list[Path], found: list[Path]) -> list[tuple[Path, int, str]]:
    """Each address in xsi:schemaLocation with a file name that its namespace does not have: the Mule Maven plugin
    stops there with "A dependency or plugin might be missing"."""
    names: dict[str, set[str]] = {}
    for path in (path for folder in found for path in folder.glob("*.xsd")):
        with contextlib.suppress(OSError), path.open(encoding="utf-8", errors="replace") as schema:
            space = re.search(r"targetNamespace\s*=\s*[\"']([^\"']+)", schema.read(8192))
            if space:
                names.setdefault(space[1], set()).add(path.name)
    result = []
    for file in files:
        text = file.read_text(encoding="utf-8", errors="replace")
        text = re.sub(r"<!--.*?-->", _blank, text, flags=re.DOTALL)
        for value in re.finditer(r"schemaLocation\s*=\s*[\"']([^\"']*)", text):
            words = list(re.finditer(r"\S+", value[1]))
            for space, address in zip(words[::2], words[1::2]):
                known = names.get(space[0], set()) | (CORE_FILES if space[0] == CORE else set())
                name = address[0].rsplit("/", 1)[-1]
                if space[0] not in names or name in known or not address[0].startswith(space[0] + "/"):
                    continue
                line = text.count("\n", 0, value.start(1) + address.start()) + 1
                right = "mule.xsd" if space[0] == CORE else min(known)
                message = f"No schema has the address {address[0]}. Write {space[0]}/current/{right}"
                result.append((file, line, message))
    return result


def _missing_locations(file: Path, schemas: Schemas) -> dict[str, str]:
    """The namespaces of the file that xsi:schemaLocation does not name, with their URL. Mule refuses every element
    of such a namespace."""
    text = re.sub(r"<!--.*?-->", "", file.read_text(encoding="utf-8", errors="replace"), flags=re.DOTALL)
    located = {word for value in re.findall(r"schemaLocation\s*=\s*[\"']([^\"']*)", text) for word in value.split()}
    missing = {}
    for prefix, space in re.findall(r"xmlns(?::([\w.-]+))?\s*=\s*[\"']([^\"']+)", text):
        used = re.search(rf"<{re.escape(prefix)}:" if prefix else r"<\w+[\s>/]", text)
        if used and space in schemas.source and space not in located:
            name = "mule.xsd" if space == CORE else schemas.files[space]
            missing[space] = f"{space}/current/{name}"
    return missing


def explain(message: str, schemas: Schemas) -> str:
    """The message of the validator, shorter and with what is allowed."""
    if message.startswith(_NOT_WELL_FORMED):
        if "DOCTYPE" in message:
            return "The file has a DOCTYPE, so it was not checked. A Mule configuration file needs none: remove it."
        return f"The file is not well-formed XML, so the rest was not checked: {message[len(_NOT_WELL_FORMED) :]}"
    if match := _NO_ATTRIBUTE.match(message):
        return _no_attribute(match[1], match[2], schemas)
    if match := _NEEDS_ATTRIBUTE.match(message):
        return f"<{match[2]}> needs the attribute {match[1]}."
    if match := _BAD_VALUE.match(message):
        value, name, holder = match.groups()
        node = next((schemas.attributes(e).get(name) for e in schemas.find(holder)), None)
        values = schemas.values(node) if node is not None else []
        kind = "" if node is None else _key(node.get("type", ""))[1]
        allowed = f" Allowed: {' | '.join(values)}." if values else f" Its type is {kind}." if kind else ""
        return f'<{holder}> cannot have {name}="{value}".{allowed}'
    if match := _NO_TEXT.match(message):
        inner = [f"<{schemas.shown(c)}>" for e in schemas.find(match[1])[:1] for c in schemas.inner(e)]
        return f"<{match[1]}> holds no text, only child elements" + (f": {', '.join(inner)}." if inner else ".")
    expected = _EXPECTED.search(message)
    allowed = _allowed(expected[1], schemas) if expected else ""
    if match := _NOT_HERE.match(message):
        name = _NAME.search(match[1])
        child = schemas.prefixes.get(name[1], "") + name[2] if name else match[1]
        return f"<{child}> cannot stand here." + (
            f" Allowed here: {allowed}." if allowed else " No further element is allowed."
        )
    if match := _NOT_COMPLETE.match(message):
        return f"<{match[1]}> needs another child element" + (f": {allowed}." if allowed else ".")
    return message


def _no_attribute(name: str, holder: str, schemas: Schemas) -> str:
    text = f"<{holder}> has no attribute {name}."
    elements = schemas.find(holder)
    if not elements:  # the file uses another prefix for the namespace
        return text
    attributes = sorted({a for e in elements for a in schemas.attributes(e)})
    children = [c for e in elements for c in schemas.inner(e)]
    near = difflib.get_close_matches(name, attributes, 1)
    if any(c.name == name for c in children):
        text += f" It is a child element: <{schemas.shown(next(c for c in children if c.name == name))}>."
    elif owner := next((c for c in children if name in schemas.attributes(c)), None):
        text += f" It is an attribute of the child element <{schemas.shown(owner)}>."
    elif near:
        text += f" Did you mean {near[0]}?"
    return f"{text} Attributes: {', '.join(attributes) or 'none'}."


def _allowed(expected: str, schemas: Schemas) -> str:
    """The elements that the validator expects; an abstract one is replaced by those that can stand for it."""
    names: dict[str, None] = {}
    for space, name in _NAME.findall(expected):
        element = schemas.elements.get((space, name))
        found = [schemas.shown(e) for e in schemas.concrete(element)] if element else []
        found = found or [schemas.prefixes.get(space, "") + name]
        if name != "annotations":
            names.update(dict.fromkeys([_family(name)] if len(found) > MANY else [f"<{n}>" for n in found]))
    return ", ".join(names)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show or check what the schemas of Mule and its connectors allow.")
    parser.add_argument("command", choices=("describe", "check"))
    parser.add_argument("names", nargs="*", help="describe: elements, such as email:send; check: files")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="project root (default: current directory)")
    parser.add_argument(
        "--maven",
        help="Maven 3.9 executable for the first use (default: mvn on PATH, or a Maven 3.9 that is installed)",
    )
    parser.add_argument("--offline", action="store_true", help="no effect: this script never downloads anything")
    args = parser.parse_args(argv)
    project: Path = args.project.resolve()
    missing = [name for name in args.names if args.command == "check" and not Path(name).is_file()]
    if missing:
        parser.error(f"not a file: {', '.join(missing)}")
    if args.command == "describe" and not args.names:
        parser.error("describe needs the name of an element, such as email:send")
    problem = ""
    try:
        prepare(project, args.maven)
    except (SchemaError, OSError) as err:
        problem = str(err)
    if not folders(project):
        result = {"check": CHECK, "status": "environment", "findings": [{"message": problem}]}
        sys.stdout.write(json.dumps(result) + "\n")
        return 3
    if problem:  # the schemas of earlier calls are there, those of a new connector are not
        sys.stderr.write(f"Some schemas are missing: {problem}\n")
    if args.command == "describe":
        return _describe(project, args.names)
    files = [Path(name).resolve() for name in args.names] or configuration_files(project)
    try:
        found = check(project, files)
    except SchemaError as err:  # such as no JDK, when the schemas are from an earlier call
        result = {"check": CHECK, "status": "environment", "findings": [{"message": str(err)}]}
        sys.stdout.write(json.dumps(result) + "\n")
        return 3
    findings = [
        {"file": (f.relative_to(project) if project in f.parents else f).as_posix(), "line": line, "message": text}
        for f, line, text in found
    ]
    there = {folder.name for folder in folders(project)}
    unchecked = [":".join(plugin) for plugin in plugins(project) if f"{plugin[1]}-{plugin[2]}" not in there]
    answer: dict[str, Any] = {
        "check": CHECK,
        "status": "errors" if findings else "clean",
        "complete": not unchecked,
        "unchecked": unchecked,
        "findings": findings,
    }
    sys.stdout.write(json.dumps(answer, indent=2) + "\n")
    return 1 if findings else 0


def _describe(project: Path, names: list[str]) -> int:
    schemas, code = Schemas(folders(project)), 0
    for name in names:
        name = name.strip("<>/")
        if name.endswith(":"):
            listed = schemas.names(name[:-1])
            text = "\n".join([f"{name} {', '.join(listed)}"]) if listed else ""
        else:
            found = schemas.find(name)
            text = "\n".join("\n".join(schemas.describe(e)) + f"\n  ({schemas.source[e.space]})" for e in found[:3])
        if not text:
            code = 1
            prefix, _, local = name.rstrip(":").rpartition(":")
            near = difflib.get_close_matches(local, schemas.names(prefix), 5)
            known = ", ".join(sorted(p for p in schemas.prefixes.values() if p))
            text = f"No schema has <{name}>. " + (
                f"Similar: {', '.join(near)}." if near else f"Namespaces: {known}" + _why(project)
            )
        sys.stdout.write(text + "\n")
    return code


def _why(project: Path) -> str:
    failed = _failed(project)
    return f". Without a schema: {', '.join(failed)}" if failed else ""


if __name__ == "__main__":
    sys.exit(main())
