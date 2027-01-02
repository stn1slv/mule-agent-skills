"""Validate a Mule application with the Mule Maven plugin and print the findings as JSON.

Usage:
    python3 mule_validate.py [--project DIR] [--maven PATH] [--offline] [--timeout SECONDS]

Runs ``process-classes``. In that phase the Mule Maven plugin validates the
configuration files against the schemas of the connector versions in pom.xml
and, from the application model (AST), reports unknown error types and
flow-ref targets that do not exist. Measured on Mule 4.9.9 with
mule-maven-plugin 4.3.0 and 4.10.3:

- it does not report missing config-ref targets, missing properties or broken
  DataWeave. The script adds the first one itself: after a clean run it reads
  the model and reports each literal config-ref that names no global element
  (including the ones imported from plugin jars). References with ``${...}`` or
  ``#[...]`` are not checked. The MUnit run checks the rest;
- for an unknown connector error type ("Could not find error 'HTTP:CONFLICT'") the
  script adds the types that the connector's jar in the local Maven repository
  defines (the enums that implement ErrorTypeDefinition) and the nearest one; a
  connector whose name differs from its namespace or whose types live in another
  jar (File, WSC, APIkit) gets no list;
- it stops at the first file with schema errors or with a schemaLocation URL that no
  dependency provides (reported with the file and line), so other files are unchecked;
- ``skipAST``, ``skipASTValidation`` and ``skipValidation`` (for example from
  .mvn/jvm.config) turn checks off, so the script always passes them as false;
- the plugin skips the model in several cases, many of them silent (skipAST
  set in the pom, a domain dependency, a policy project, configuration files
  only in subfolders, properties in ``<import file>``). The script therefore
  requires positive evidence: META-INF/mule-artifact/artifact.ast written by
  this run in the build directory (target/ or any other first-level folder).
  Without it the result is "partial";
- the plugin builds but never validates the model when the packaging or the
  classifier of its process-classes execution is mule-plugin. The script reads
  both from Maven's effective pom (``help:effective-pom``, which resolves
  properties, profiles and parent poms) and refuses such projects. Without
  --offline, a failed read is tried once more offline, because Maven cannot
  update a read-only local repository; if the effective pom still cannot be
  read, the result is marked incomplete.

Known limits that no output shows: according to the plugin's bytecode, it
ignores parameters whose value is a ``${property}`` and silently swallows one
internal error-type check failure;
and plugin 4.10.3 builds the model with its bundled runtime (4.13.0, from its
artifact-info.properties), not 4.9. The first two come from the plugin's bytecode.
Tested with Maven 3.9 on macOS only.

Output: {"check", "status", "complete", "maven", "findings"}.
status: "clean" (no errors), "errors" (the application has problems),
"partial" (schemas passed but the model checks could not run) or
"environment" (Maven could not do the check). "complete" is true only when the
plugin's process-classes goal ran, no schema error stopped it early, no known
signal says that the model checks were skipped and the model could be read for
the config-ref check; it is not proof that every check ran. A failed Maven run
is never "clean". The MUnit run is the backstop.

Exit codes: 0 clean, 1 application errors, 2 usage error, 3 partial or environment problem.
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
import signal
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from project_files import XML_ERRORS, local_repository

CHECK = "mule-validate"
# Where select_maven() looks for a Maven 3.9 when mvn on PATH is missing or too new.
MAVEN_SEARCH = [Path.home() / ".m2" / "wrapper" / "dists", Path.home() / ".sdkman" / "candidates" / "maven"]
MODEL_FILE = Path("target", "META-INF", "mule-artifact", "artifact.ast")
# The build directory can be renamed (<build><directory>), so look in every first-level folder.
MODEL_GLOB = "*/META-INF/mule-artifact/artifact.ast"
PACKAGING_BANNER = re.compile(r"^\[INFO\] -+\[ ([\w.-]+) \]-+\s*$", re.MULTILINE)
# Passed to every Maven command, so profiles activated by these properties match in all of them. The last three: with
# a time in front of each line (MAVEN_OPTS) or with -q in .mvn/maven.config, which hides the lines at INFO, the scripts
# recognised no line and said that no test ran (measured with Maven 3.9.11).
FORCED_PROPERTIES = (
    "-DskipAST=false",
    "-DskipASTValidation=false",
    "-DskipValidation=false",
    "-Dorg.slf4j.simpleLogger.showDateTime=false",
    "-Dorg.slf4j.simpleLogger.log.org.apache.maven=info",
    "-Dorg.slf4j.simpleLogger.log.org.mule=info",
)
REFUSED = "this check validates Mule applications; the plugin does not validate the model of a mule-plugin"
TIMEOUT_SECONDS = 900
MESSAGE_LIMIT = 1000
COLOUR = re.compile(r"\x1b\[[0-9;]*m")  # -Dstyle.color=always or --color always in .mvn/maven.config
MODEL_HEADER = b"JSON#1.0#UTF-8#"
KNOWN_NAMES_LIMIT = 20
MAVEN_VERSION = re.compile(r"Apache Maven (\d+)\.(\d+)\.(\d+)")
# Maven 3.9 prints the plugin prefix ("mule:"); older Maven prints the artifact id.
GOAL_RAN = re.compile(r"--- (?:mule|mule-maven-plugin):\S+:process-classes ")
PARSING_FILE = re.compile(r"^\[ERROR\] .*errors? while parsing the given file '([^']+)'")
SAX_ERROR = re.compile(r"^\[ERROR\] .*SAXParseException; lineNumber: (\d+); columnNumber: (\d+); (.+)$")
LOCATED = re.compile(r"^\[(ERROR|WARNING)\] \[([^\]:]+):(\d+)\]: (.+)$")
# A schemaLocation URL that no dependency provides stops the plugin while it loads the file.
UNRESOLVED_SCHEMA = re.compile(r"Error loading: ([^,]+), Can't resolve (\S+?), A dependency or plugin might be missing")
# Any other error that stops the plugin while it loads a file, such as an unbound prefix (measured on 4.3.0).
LOAD_ERROR = re.compile(r"Error loading: ([^,]+), (.+?)(?: -> \[Help \d+\])?$", re.MULTILINE)
LOAD_ELEMENT = re.compile(r'element type "([^"]+)"')
DOC_NAMESPACE = "http://www.mulesoft.org/schema/mule/documentation"
# A <sharedLibrary> of the Mule Maven plugin without the matching <dependency>; Maven names them artifact:group.
MISSING_SHARED = re.compile(r"The mule application does not contain the following shared libraries: \[([^\]]*)\]")
NO_MODEL = re.compile(r"^\[WARNING\] .*artifact AST for it cannot be generated", re.MULTILINE)
UNRESOLVED_ARTIFACT = re.compile(
    r"(?:Could not find artifact|could not be resolved:|Failure to (?:find|transfer)) ([\w.-]+:[\w.-]+:[\w.:-]+?)"
    r"(?: |,|$)"
)
ERROR_LINE = re.compile(r"^\[ERROR\] (.*)$")
MAVEN_NOISE = re.compile(
    r"^(-> \[Help \d+\]|To see the full stack trace|Re-run Maven|For more information|\[Help \d+\]|$)"
)
# Maven problems that say nothing about the application. Checked in this order.
# A dependency, or a module it loads, declares a Java version that the Mule Maven plugin does not know (measured
# with plugin 4.3.0: MUnit 3.7.5 gave JAVA_21; mule-oauth-module 1.1.30 gave JAVA_25 through the HTTP and sockets
# connectors it loads).
UNKNOWN_JAVA_VERSION = re.compile(
    r"EnumConstantNotPresentException: org\.mule\.sdk\.api\.meta\.JavaVersion\.(?P<java>JAVA_\d+)"
)
PLUGIN_GOAL = re.compile(r"org\.mule\.tools\.maven:mule-maven-plugin:(?:jar:)?(?P<version>\d[^:\s]*):")
# A connector or module in pom.xml is too old for the Java of the runtime. Measured with mule-maven-plugin 4.10.3
# and Mule 4.9.22: mule-json-module 2.1.5 and 2.4.2 stopped the build with "Extension 'JSON' does not support
# Java 17. Supported versions are: [1.8, 11]"; 2.5.4 and 2.5.11 built.
EXTENSION_JAVA = re.compile(
    r"Extension '(?P<name>[^']+)' does not support Java (?P<java>[\d.]+)\. "
    r"Supported versions are: \[(?P<supported>[^\]]*)\]"
)
# mule-maven-plugin 4.10.3 and later compares javaSpecificationVersions with minMuleVersion. Measured with 4.10.3:
# 4.9.0 with ["1.8"], with ["1.8", "17"] and without the field, and 4.4.0 with ["17"] stopped the build.
ARTIFACT_JAVA = re.compile(
    r"The Mule Runtime (?P<minimum>\S+) \(as declared in minMuleVersion\) does not support the Java version\(s\) "
    r"\[(?P<java>[^\]]*)\] (?P<how>declared|assumed by default)[^\n]*?"
    r"This runtime supports Java \[(?P<supported>[^\]]*)\]"
)
# A numeric attribute holds text. Measured on maxConcurrency of a flow, parallel-foreach and scatter-gather with
# plugins 4.3.0, 4.5.3, 4.6.1 and 4.10.3: an expression failed with 4.3.0, 4.6.1 and 4.10.3; a property placeholder
# failed with 4.3.0 only.
NUMBER_CAST = re.compile(
    r"mule-maven-plugin:\d[^:\s]*:process-classes\b[^\n]*"
    r"class java\.lang\.String cannot be cast to class java\.lang\.Number"
)
TEXT_MAX_CONCURRENCY = re.compile(
    r"\bmaxConcurrency\s*=\s*(?P<quote>[\"'])(?P<value>(?:(?!(?P=quote)).)*?(?:\$\{|#\[)(?:(?!(?P=quote)).)*)(?P=quote)"
)
XML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# The first plugin version on which a property placeholder in maxConcurrency built (4.4.x was not measured).
PLACEHOLDER_BUILT = (4, 5, 3)
NUMBER_CAST_ADVICE = (
    "Measured on maxConcurrency of a flow, parallel-foreach and scatter-gather: an expression #[...] failed the build "
    "with mule-maven-plugin 4.3.0, 4.6.1 and 4.10.3 (4.5.3 built it); a property placeholder ${...} failed with 4.3.0 "
    "and built with 4.5.3, 4.6.1 and 4.10.3. Fix: write a number. To keep a property placeholder, raise "
    "mule-maven-plugin to the "
    "version of a measured set in references/pom-and-artifact.md of the mule-project skill; in an existing project, "
    "propose it to the user first."
)
ENVIRONMENT_PATTERNS = (
    # Measured with mule-maven-plugin 4.3.0 in an agent sandbox that could not write to ~/.m2: the plugin checks the
    # metadata of a version range once a day by default, also with -o, and stops when it cannot write the result.
    # It stops in the same way (X.lastUpdated) for an artifact that came from a repository the project does not declare.
    (
        "local-repository",
        re.compile(
            r"^\[ERROR\] Failed to execute goal [^\n]*(?:FileSystemException: "
            r"[^\n]*(?:resolver-status\.properties|\.lastUpdated)"
            r"[^\n]*: (?:Operation not permitted|Read-only file system)"
            r"|AccessDeniedException: [^\n]*(?:resolver-status\.properties|\.lastUpdated))",
            re.MULTILINE,
        ),
    ),
    (
        "java",
        re.compile(
            r"JAVA_HOME environment variable is not defined correctly|No compiler is provided"
            r"|requires Java \d+ or later"
        ),
    ),
    ("maven-incompatible", re.compile(r"API incompatibility|NoSuchMethodError: 'org\.eclipse\.aether")),
    (
        "authentication",
        re.compile(r"status code: 40[13]|reason phrase: (?:Unauthorized|Forbidden)|Not authorized"),
    ),
    # The two texts of the check for an earlier failure in maven-resolver-impl 1.9.24, the resolver of Maven 3.9.11.
    (
        "cached-failure",
        re.compile(
            r"^\[ERROR\] [^\n]*(?:during a previous attempt\. This failure was cached in the local repository"
            r"|Failure to (?:find|transfer) \S+ (?:in|from) )",
            re.MULTILINE,
        ),
    ),
    ("too-many-requests", re.compile(r"^\[ERROR\] [^\n]*(?:status code: 429|Too Many Requests)", re.MULTILINE)),
    ("offline", re.compile(r"Cannot access .* in offline mode|offline mode and the artifact")),
    (
        "dependency-resolution",
        re.compile(
            r"Could not resolve dependencies|Could not collect dependencies|Could not transfer artifact"
            r"|Could not find artifact|Failed to read artifact descriptor|Non-resolvable|Unresolveable build extension"
        ),
    ),
)
# The marker that Maven could not write for an artifact, on the line of the failed goal.
BLOCKED_MARKER = re.compile(
    r"^\[ERROR\] Failed to execute goal [^\n]*Exception: ([^\n]+?)\.lastUpdated\b", re.MULTILINE
)
UNKNOWN_ERROR = re.compile(r"^Could not find error '([A-Z][A-Z0-9_-]*):([A-Z0-9_]+)'")
# Error namespaces whose connector name differs from the namespace.
NAMESPACE_ALIASES = {"os": "objectstore"}
# "from/to <server id> (<url>): status code: 401": the server entry of settings.xml that needs credentials.
REFUSED_REPOSITORY = re.compile(r"from/to ([\w.-]+) \(([^)\s]+)\): status code: (40[13])")
# Offline Maven names the artifact it could not find as group:artifact:type[:classifier]:version.
NOT_DOWNLOADED = re.compile(r"the artifact ([\w.-]+:[\w.-]+:[\w.-]+(?::[\w.-]+)?:[\w.-]+) has not been downloaded")
ENVIRONMENT_ADVICE = {
    "local-repository": (
        "This session may not write to the local Maven repository. The application and the tests are not the cause. "
        "The Mule Maven plugin checks version ranges there, once a day by default, and writes down the result, also "
        "with --offline. "
        "Ask the user to allow the write, or to run the same command once outside the sandbox."
    ),
    "java": "Set JAVA_HOME to a JDK 17 installation, the version Mule 4.9 requires.",
    "maven-incompatible": (
        "Maven {version} does not work with the Mule Maven plugin; use Maven 3.9.x (pass its path with --maven). "
        "Without --maven or ./mvnw, the scripts also use a Maven 3.9 from ~/.m2/wrapper/dists or SDKMAN."
    ),
    "authentication": "A repository refused the credentials; check the servers in Maven's settings.xml.",
    "cached-failure": (
        "An earlier try to get this artifact failed, and Maven keeps that answer, by default for a day, so it did not "
        "ask again. If the names and versions in pom.xml are right, run Maven once with -U (for example mvn -U "
        "process-classes): it asks again and shows the real reason. Unresolved: {artifacts}."
    ),
    "too-many-requests": (
        "A repository answered 429, too many requests: it limits the downloads from this address. The application is "
        "not the cause. Wait and run the same command again, or use a mirror in Maven's settings.xml; do not change "
        "a version for this. Unresolved: {artifacts}."
    ),
    "offline": "Run once without --offline so Maven can download the missing artifacts.",
    "dependency-resolution": (
        "Either a version or name in pom.xml is wrong, or the repositories or credentials in Maven's "
        "settings are missing. Unresolved: {artifacts}."
    ),
}


@dataclass
class Finding:
    """One problem, in the format every check script prints."""

    check: str
    severity: str
    message: str
    file: str | None = None
    line: int | None = None
    column: int | None = None


class MavenEnvironmentError(Exception):
    """Raised when Maven cannot run the check, independent of the application. output: what Maven printed before it
    was stopped. log: the file that keeps it."""

    output: str = ""
    log: str | None = None


def installed_maven_39() -> str | None:
    """The newest Maven 3.9.x that a Maven wrapper downloaded or SDKMAN installed, read from the folder names."""
    executable = "mvn.cmd" if os.name == "nt" else "mvn"
    found: list[tuple[tuple[int, ...], str]] = []
    for root in MAVEN_SEARCH:
        # Wrapper downloads: apache-maven-3.9.x-bin/<hash>/apache-maven-3.9.x/bin and apache-maven-3.9.x/<hash>/bin.
        # SDKMAN: candidates/maven/3.9.x/bin.
        for pattern in ("apache-maven-3.9.*-bin/*/apache-maven-3.9.*", "apache-maven-3.9.*/*", "3.9.*"):
            try:
                homes = list(root.glob(pattern)) if root.is_dir() else []
            except OSError:
                continue  # a folder this user cannot read: skip it, as any unusable install
            for home in homes:
                match = re.search(r"(?:^|-)3\.9\.(\d+)(?:-bin)?$", home.relative_to(root).parts[0])
                command = home / "bin" / executable
                try:
                    usable = command.is_file() and os.access(command, os.X_OK)
                except OSError:
                    usable = False
                if match and usable:
                    found.append(((3, 9, int(match.group(1))), str(command)))
    return max(found)[1] if found else None


def select_maven(project: Path, explicit: str | None) -> list[str]:
    """Return the command that starts Maven: --maven, then ./mvnw, then mvn on PATH.

    When PATH has no mvn, or its mvn is 3.10 or later (measured: 3.10 does not work with the Mule Maven plugin),
    use the newest Maven 3.9.x that installed_maven_39() finds instead.
    """
    if explicit:
        # A path is resolved from the caller's directory; a bare name is looked up on PATH.
        return [str(Path(explicit).resolve())] if os.sep in explicit or "/" in explicit else [explicit]
    wrapper = project / ("mvnw.cmd" if os.name == "nt" else "mvnw")
    if wrapper.is_file() and os.access(wrapper, os.X_OK):
        return [str(wrapper.resolve())]
    found = shutil.which("mvn")
    if found:
        try:
            version = maven_version([found], project, timeout=30)
        except MavenEnvironmentError:
            version = None
        numbers = tuple(int(n) for n in version.split(".")) if version else None
        if numbers is None or numbers[:2] < (3, 10):
            return [found]
    fallback = installed_maven_39()
    if fallback:
        return [fallback]
    if not found:
        raise MavenEnvironmentError(
            "Maven was not found: install Maven 3.9, add a Maven wrapper, or pass --maven. "
            f"No Maven 3.9 was found in {' or '.join(str(r) for r in MAVEN_SEARCH)} either."
        )
    return [found]


def _parents() -> list[tuple[int, int]]:
    """(process, its parent) for every process, on POSIX: from /proc on Linux, because a slim container has no ps, and
    from ps elsewhere, because macOS has no /proc."""
    pairs = []
    with contextlib.suppress(OSError):
        for name in filter(str.isdigit, os.listdir("/proc")):
            with contextlib.suppress(OSError, IndexError, ValueError):  # the process has just ended
                fields = Path("/proc", name, "stat").read_text(errors="replace").rpartition(")")[2].split()
                pairs.append((int(name), int(fields[1])))
    if pairs:
        return pairs
    try:
        ps = ["ps", "-A", "-o", "pid=", "-o", "ppid="]
        listed = subprocess.run(ps, capture_output=True, text=True, check=False).stdout  # noqa: S603  # a fixed command
    except OSError:
        return []  # only Maven itself is stopped
    return [(int(child), int(parent)) for child, parent in re.findall(r"(\d+)\s+(\d+)", listed)]


def _descendants(pid: int) -> list[int]:
    """The child processes of a process and their children, on POSIX."""
    pairs = _parents()
    found = [pid]
    for known in found:  # grows while it is read
        found += [child for child, parent in pairs if parent == known and child not in found]
    return found[1:]


def _stop(process: subprocess.Popen[str]) -> None:
    """Stop Maven and every process that it started: MUnit runs the application in a second Java, which went on after
    Maven alone was stopped (measured with MUnit 3.7.5). They stay in the process group of this script, so whoever
    stops that group stops them too."""
    if os.name == "nt":
        kill = ["taskkill", "/F", "/T", "/PID", str(process.pid)]
        with contextlib.suppress(OSError):
            subprocess.run(kill, capture_output=True, check=False)  # noqa: S603  # a fixed command of Windows
        process.kill()
    else:
        children = _descendants(process.pid)
        process.kill()  # first: a shell in between would write to the log that its child was stopped
        for pid in children:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
    process.wait()


def positive_seconds(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("expected a whole number of seconds, 1 or more")
    return int(text)


def add_timeout(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--timeout",
        type=positive_seconds,
        default=TIMEOUT_SECONDS,
        metavar="SECONDS",
        help=f"stop Maven after this time (default: {TIMEOUT_SECONDS})",
    )


TIMEOUT_ADVICE = " The option --timeout SECONDS gives it more time."


def _run(command: list[str], project: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    """Run Maven; its output comes without colour codes, in which the scripts recognise no line. The output goes to
    files, so what Maven printed before a timeout is kept."""
    with (
        tempfile.TemporaryFile("w+", errors="replace") as out,
        tempfile.TemporaryFile("w+", errors="replace") as errors,
    ):

        def printed() -> tuple[str, str]:
            for stream in (out, errors):
                stream.seek(0)
            return COLOUR.sub("", out.read()), COLOUR.sub("", errors.read())

        try:
            process = subprocess.Popen(  # noqa: S603  # the command is Maven, chosen by select_maven()
                command, cwd=project, stdout=out, stderr=errors, text=True
            )
        except OSError as err:
            raise MavenEnvironmentError(f"cannot start {command[0]}: {err.strerror or err}") from err
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired as err:
            _stop(process)
            step = " This first step only asks Maven for its version: nothing was built or tested." * (
                command[-1:] == ["-v"]
            )
            failure = MavenEnvironmentError(
                f"{' '.join(command)} did not finish within {timeout} seconds, so it was stopped together with the "
                f"processes that it started.{step}" + ("" if step else TIMEOUT_ADVICE)
                # Not every limit for mvn -v comes from the option: maven_version adds the sentence.
            )
            failure.output = "".join(printed())
            raise failure from err
        except BaseException:  # such as Ctrl+C
            _stop(process)
            raise
        return subprocess.CompletedProcess(command, process.returncode, *printed())


def maven_version(maven: list[str], project: Path, timeout: int, *, from_option: bool = False) -> str | None:
    """Return the version of the selected Maven, or None when it cannot be read. from_option: --timeout sets the
    limit, so the message names it."""
    try:
        completed = _run([*maven, "-v"], project, timeout)
    except MavenEnvironmentError as err:
        if from_option and isinstance(err.__cause__, subprocess.TimeoutExpired):
            raise MavenEnvironmentError(f"{err}{TIMEOUT_ADVICE}") from err
        raise
    output = completed.stdout + completed.stderr
    match = MAVEN_VERSION.search(output)
    if completed.returncode and not match:  # such as a Maven wrapper that cannot download Maven
        advice = ENVIRONMENT_ADVICE["java"] + " " if dict(ENVIRONMENT_PATTERNS)["java"].search(output) else ""
        said = " | ".join([line.strip() for line in output.splitlines() if line.strip()][-5:]) or "no output"
        raise MavenEnvironmentError(
            f"Maven did not start: '{' '.join([*maven, '-v'])}' ended with exit code {completed.returncode}. {advice}"
            f"It said: {said}"
        )
    return ".".join(match.groups()) if match else None


def _cap(text: str, limit: int = MESSAGE_LIMIT) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _resolve(project: Path, name: str) -> str:
    """Map a configuration file name from Maven's output to a project path when it is unambiguous."""
    reported = Path(name)
    root = project / "src" / "main" / "mule"
    candidate = reported if reported.is_absolute() else root / reported
    try:
        if candidate.is_file():
            return candidate.resolve().relative_to(project.resolve()).as_posix()
    except ValueError:
        return name  # a file outside the project: keep the path Maven reported
    matches = sorted(root.rglob(reported.name)) if root.is_dir() else []
    return matches[0].relative_to(project).as_posix() if len(matches) == 1 else name


def parse_output(output: str, project: Path) -> list[Finding]:
    """Turn the configuration errors and warnings in Maven's output into findings."""
    findings: list[Finding] = []
    current_file: str | None = None
    for line in output.splitlines():
        parsing = PARSING_FILE.match(line)
        if parsing:
            current_file = _resolve(project, parsing.group(1))
        sax = SAX_ERROR.match(line)
        if sax:
            message = _cap(sax.group(3).strip())
            findings.append(Finding(CHECK, "error", message, current_file, int(sax.group(1)), int(sax.group(2))))
            continue
        located = LOCATED.match(line)
        if located:
            level, name, number, message = located.groups()
            severity = "error" if level == "ERROR" else "warning"
            findings.append(Finding(CHECK, severity, _cap(message.strip()), _resolve(project, name), int(number)))
    for libraries in dict.fromkeys(MISSING_SHARED.findall(output)):
        message = (
            f"pom.xml declares shared libraries without a matching <dependency>: [{libraries}] (artifactId:groupId). "
            "Add each library as a <dependency>, or remove its <sharedLibrary>."
        )
        findings.append(Finding(CHECK, "error", message, "pom.xml", _line_of(project / "pom.xml", "<sharedLibrar")))
    for name, url in dict.fromkeys(UNRESOLVED_SCHEMA.findall(output)):
        file = _resolve(project, name.strip())
        findings.append(Finding(CHECK, "error", _schema_advice(url), file, _line_of(project / file, url)))
    for name, message in dict.fromkeys(LOAD_ERROR.findall(output)):
        if UNRESOLVED_SCHEMA.match(f"Error loading: {name}, {message}"):
            continue  # reported above, with advice
        file = _resolve(project, name.strip())
        element = LOAD_ELEMENT.search(message)
        number = _line_of(project / file, f"<{element.group(1)}") if element else None
        message = f"Mule could not load {name.strip()}: {message.strip()} The plugin stops at the first such error."
        findings.append(Finding(CHECK, "error", _cap(message), file, number))
    return findings


def _schema_advice(url: str) -> str:
    if url.startswith(DOC_NAMESPACE + "/"):
        return (
            f"xsi:schemaLocation names {url}, but the doc namespace has no schema: remove that pair from "
            "xsi:schemaLocation and keep the xmlns:doc declaration."
        )
    namespace = url.rsplit("/current/", 1)[0] if "/current/" in url else url
    return (
        f"Maven cannot find the schema {url}: no dependency in pom.xml provides the namespace {namespace}. "
        "Add the connector or module that owns it (classifier mule-plugin), or fix the URL in xsi:schemaLocation."
    )


def _line_of(path: Path, text: str) -> int | None:
    """The first line of a file that contains the text, or None."""
    with contextlib.suppress(OSError, UnicodeDecodeError):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if text in line:
                return number
    return None


def _text_max_concurrency(project: Path, cause: str, placeholders_built: bool) -> list[Finding]:
    """Each maxConcurrency in the Mule XML that holds an expression, else each that holds a placeholder.

    placeholders_built: the plugin version is one on which a placeholder built, so a placeholder is not the cause.
    """
    expressions: list[Finding] = []
    placeholders: list[Finding] = []
    root = project / "src" / "main" / "mule"
    for path in sorted(root.rglob("*.xml")) if root.is_dir() else []:
        with contextlib.suppress(OSError, UnicodeDecodeError):
            text = path.read_text(encoding="utf-8")
            # Blank out comments but keep their line breaks, so that line numbers stay right.
            text = XML_COMMENT.sub(lambda comment: re.sub(r"[^\n]", " ", comment.group(0)), text)
            for number, line in enumerate(text.splitlines(), start=1):
                for match in TEXT_MAX_CONCURRENCY.finditer(line):
                    value = match["value"]
                    message = f'maxConcurrency="{value}" is not a number, and {cause} {NUMBER_CAST_ADVICE}'
                    finding = Finding(CHECK, "error", _cap(message), path.relative_to(project).as_posix(), number)
                    (expressions if "#[" in value else placeholders).append(finding)
    # An expression failed on every measured plugin that raised this error, a placeholder only on 4.3.0: on a
    # plugin where placeholders built, only the expressions can be the cause.
    return expressions if placeholders_built else expressions + placeholders


def _number_cast_findings(output: str, project: Path | None) -> list[Finding]:
    """Point at the attribute that holds text; Maven names no file or attribute."""
    plugin = PLUGIN_GOAL.search(output)
    named = f"mule-maven-plugin {plugin['version']}" if plugin else "mule-maven-plugin"
    cause = f'{named} failed the build ("String cannot be cast to class java.lang.Number").'
    built = plugin is not None and _version_key(plugin["version"])[0] >= PLACEHOLDER_BUILT
    located = _text_max_concurrency(project, cause, built) if project is not None else []
    if located:
        return located
    message = (
        f"A numeric attribute in a Mule XML file holds text, and {cause} Maven does not name the file: search the "
        "Mule XML for maxConcurrency and other numeric attributes that hold ${...} or #[...]. Placeholders in "
        "foreach batchSize and until-successful maxRetries built with 4.3.0"
        + ("; a placeholder in maxConcurrency built with 4.5.3, 4.6.1 and 4.10.3." if built else ".")
        + f" {NUMBER_CAST_ADVICE}"
    )
    return [Finding(CHECK, "error", _cap(message))]


def classify_failure(output: str, version: str | None, project: Path | None = None) -> tuple[str, list[Finding]]:
    """Explain a failed Maven run that produced no configuration errors."""
    if NUMBER_CAST.search(output):
        return "errors", _number_cast_findings(output, project)
    unknown = UNKNOWN_JAVA_VERSION.search(output)
    if unknown:
        plugin = PLUGIN_GOAL.search(output)
        named = f"mule-maven-plugin {plugin['version']}" if plugin else "the mule-maven-plugin version in pom.xml"
        message = (
            f"A dependency in pom.xml, or a module that it loads, declares {unknown['java']}, which {named} does "
            "not know, so the build failed. This is a version mismatch in pom.xml, not the installed JDK or "
            "JAVA_HOME. Measured: MUnit 3.7.5 declares JAVA_21; mule-oauth-module 1.1.30 failed with JAVA_25 "
            "because it loads mule-http-connector 1.12.1 and mule-sockets-connector 1.2.9. Both built with "
            "mule-maven-plugin 4.5.3, 4.6.1 and 4.10.3. Fix: raise mule-maven-plugin to the version of a measured "
            "set in references/pom-and-artifact.md of the mule-project skill; in an existing project, propose it to "
            "the user first. If you added or raised the failing dependency in this task, you may instead go back to "
            "the release that the project or its sibling applications already use, except MUnit on Mule 4.9.12 or "
            "later, where 3.4.0 did not run (3.7.5 ran on 4.9.22)."
        )
        return "errors", [Finding(CHECK, "error", _cap(message), "pom.xml")]
    extension = EXTENSION_JAVA.search(output)
    if extension and extension["java"] != "17" and "17" in re.split(r"[\s,]+", extension["supported"]):
        message = (
            f"Maven runs on Java {extension['java']}, and the '{extension['name']}' connector or module in pom.xml "
            f"supports only Java {extension['supported']}, so the build failed. Set JAVA_HOME to a JDK 17 and run "
            "again; pom.xml needs no change (measured with JDK 21 and 17 and Mule 4.9.22). Raise the dependency only "
            f"when the application must run on Java {extension['java']}."
        )
        return "environment", [Finding(CHECK, "error", _cap(message))]
    if extension:
        message = (
            f"The '{extension['name']}' connector or module in pom.xml supports Java {extension['supported']}, not "
            f"Java {extension['java']}, which the runtime uses, so the build failed. This is the version of that "
            "dependency, not the installed JDK. Fix: raise the dependency to a release that supports Java "
            f"{extension['java']} (its release notes say which). Measured: mule-json-module 2.1.5 and 2.4.2 failed on "
            "Mule 4.9; 2.5.4 and 2.5.11 built. In an existing project, propose the upgrade to the user first."
        )
        return "errors", [Finding(CHECK, "error", _cap(message), "pom.xml")]
    artifact = ARTIFACT_JAVA.search(output)
    if artifact:
        cause = (
            f"javaSpecificationVersions lists Java {artifact['java']}"
            if artifact["how"] == "declared"
            else f"javaSpecificationVersions is missing, so the plugin assumes Java {artifact['java']}"
        )
        message = (
            f"mule-artifact.json does not fit mule-maven-plugin 4.10.3 or later, so the build failed: {cause}, but "
            f"minMuleVersion {artifact['minimum']} supports only Java {artifact['supported']}. This is not the "
            'installed JDK. Fix for Mule 4.9: "minMuleVersion": "4.9.0" and "javaSpecificationVersions": ["17"]. In an '
            "existing project, propose a higher minMuleVersion to the user first: it also changes feature flags "
            "(references/pom-and-artifact.md of the mule-project skill)."
        )
        return "errors", [Finding(CHECK, "error", _cap(message), "mule-artifact.json")]
    for kind, pattern in ENVIRONMENT_PATTERNS:
        if not pattern.search(output):
            continue
        artifacts = ", ".join(dict.fromkeys(UNRESOLVED_ARTIFACT.findall(output))) or "see the Maven output"
        advice = ENVIRONMENT_ADVICE[kind].format(version=version or "(unknown version)", artifacts=artifacts)
        if kind == "offline":
            advice += _local_versions_hint(output, project)
        if kind == "authentication":
            advice += _repository_hint(output)
        if kind == "local-repository" and (marker := BLOCKED_MARKER.search(output)):
            advice = _undeclared_repository_advice(Path(marker.group(1)))
        message = f"Maven could not run the check ({kind}). {advice} Maven said: {_excerpt(output)}"
        return "environment", [Finding(CHECK, "error", _cap(message))]
    return "errors", [Finding(CHECK, "error", _cap(f"Maven failed without a recognised error: {_excerpt(output)}"))]


def _undeclared_repository_advice(file: Path) -> str:
    """Advice for a cached artifact that came from a repository the project does not declare."""
    ids = _recorded_ids(file.parent / "_remote.repositories", file.name)
    source = f"the repository {', '.join(repr(i) for i in ids)}" if ids else "another repository"
    return (
        f"The local Maven repository has {file.name}, downloaded through {source}, which neither pom.xml nor "
        "settings.xml declares, and this session may not write there. Keep the version: add a <repository> with that "
        "<id> to pom.xml, or ask the user to run the same command once outside the sandbox."
    )


def _repository_hint(output: str) -> str:
    """Name each repository that refused the credentials and the settings.xml server entry it needs."""
    hints = []
    for server, url, status in dict.fromkeys(REFUSED_REPOSITORY.findall(output)):
        reason = "no or wrong credentials" if status == "401" else "credentials without access to this artifact"
        hints.append(
            f" Repository '{server}' ({url}) answered {status} ({reason}): settings.xml needs a <server> with "
            f"<id>{server}</id> and valid credentials."
        )
    return "".join(hints)


def _local_versions(
    group: str, artifact: str, extension: str, classifier: str | None, project: Path | None = None
) -> list[str]:
    """The versions of an artifact whose exact file (same type and classifier) is in the local repository.

    A failed download leaves a version folder with only .lastUpdated files, and a folder may hold only the
    .pom or the jar without the classifier; neither counts.
    """
    if ".." in group.split(".") or artifact in (".", ".."):
        return []
    folder = local_repository(project).joinpath(*group.split("."), artifact)
    suffix = f"-{classifier}.{extension}" if classifier else f".{extension}"
    found: list[str] = []
    with contextlib.suppress(OSError):
        found = [entry.name for entry in folder.iterdir() if (entry / f"{artifact}-{entry.name}{suffix}").is_file()]
    return sorted(found, key=_version_key, reverse=True)


def _version_key(version: str) -> tuple[tuple[int, ...], int, str]:
    """Sort key: the numbers, then a release before its qualified versions (2.5.4 after 2.5.4-SNAPSHOT)."""
    base, _, qualifier = version.partition("-")
    numbers = tuple(int(part) if part.isascii() and part.isdigit() else -1 for part in base.split("."))
    return numbers, 0 if qualifier else 1, qualifier


def _recorded_repositories(
    group: str, artifact: str, version: str, file: str, project: Path | None = None
) -> list[str]:
    """The repository ids that Maven recorded for a file in _remote.repositories ("file>id=" lines)."""
    return _recorded_ids(
        local_repository(project).joinpath(*group.split("."), artifact, version, "_remote.repositories"), file
    )


def _recorded_ids(path: Path, file: str) -> list[str]:
    ids: list[str] = []
    with contextlib.suppress(OSError, UnicodeDecodeError):
        for line in path.read_text(encoding="utf-8").splitlines():
            name, _, rest = line.partition(">")
            if name == file and rest.endswith("=") and rest[:-1]:
                ids.append(rest[:-1])
    return list(dict.fromkeys(ids))


# The groups Mule connectors and modules are published under; a model often takes one for another.
MULE_GROUPS = (
    "com.mulesoft.connectors",
    "org.mule.connectors",
    "com.mulesoft.modules",
    "com.mulesoft.module",
    "org.mule.modules",
)


def _other_groups(
    group: str, artifact: str, extension: str, classifier: str | None, project: Path | None = None
) -> list[tuple[str, list[str]]]:
    """Other Mule groups whose folder in the local repository has this artifact, with their versions."""
    return [
        (other, versions)
        for other in MULE_GROUPS
        if other != group and (versions := _local_versions(other, artifact, extension, classifier, project))
    ]


def _local_versions_hint(output: str, project: Path | None = None) -> str:
    """Name the versions the local repository has of each artifact that offline Maven could not find."""
    hints = []
    for coordinates in dict.fromkeys(NOT_DOWNLOADED.findall(output)):
        parts = coordinates.split(":")
        group, artifact, extension, wanted = parts[0], parts[1], parts[2], parts[-1]
        classifier = parts[3] if len(parts) == 5 else None
        local = _local_versions(group, artifact, extension, classifier, project)
        if wanted in local:
            file = f"{artifact}-{wanted}" + (f"-{classifier}" if classifier else "") + f".{extension}"
            ids = _recorded_repositories(group, artifact, wanted, file, project)
            source = (
                f"through the repository {', '.join(repr(i) for i in ids)}" if ids else "through another repository"
            )
            hints.append(
                f" The local repository has {group}:{artifact}:{wanted}, downloaded {source}. Offline Maven uses it "
                "only when pom.xml or settings.xml declares a repository with that id: add a <repository> (or a "
                "<pluginRepository> for a Maven plugin) with that <id> to pom.xml, or run once without --offline."
            )
            continue
        versions = [found for found in local if found != wanted]
        if versions:
            hints.append(
                f" The local repository has {group}:{artifact} in versions {', '.join(versions[:10])}, "
                f"not {wanted}: use one of them."
            )
        elif others := _other_groups(group, artifact, extension, classifier, project):
            found = "; ".join(f"{other}:{artifact} in versions {', '.join(found[:5])}" for other, found in others)
            hints.append(
                f" The local repository has no version of {group}:{artifact}, but it has {found}: the group is "
                "probably wrong, use that group."
            )
        else:
            hints.append(f" The local repository has no version of {group}:{artifact}; check its group and name.")
    return "".join(hints)


def _excerpt(output: str, limit: int = 5) -> str:
    lines = [match.group(1).strip() for match in map(ERROR_LINE.match, output.splitlines()) if match]
    lines = [line for line in lines if not MAVEN_NOISE.match(line)]
    if not lines:
        # Some failures, such as a broken JAVA_HOME, print no [ERROR] lines at all.
        lines = [line.strip() for line in output.splitlines() if line.strip()]
    return " | ".join(_cap(line, 300) for line in lines[:limit]) or "no output"


def _model_times(project: Path) -> dict[Path, float]:
    return {model: model.stat().st_mtime for model in project.glob(MODEL_GLOB) if model.is_file()}


def _fresh_model(project: Path, before: dict[Path, float]) -> Path | None:
    """Return the model file this run wrote: new, or newer than before the run."""
    for model, written in sorted(_model_times(project).items()):
        if model not in before or written > before[model]:
            return model
    return None


def _model_skipped(output: str, project: Path, before: dict[Path, float]) -> str | None:
    """Return why the model (AST) checks did not run, or None when this run wrote the model."""
    if NO_MODEL.search(output):
        return (
            "The schemas passed, but the application structure depends on properties (for example "
            '<import file="${...}">), so error types and flow-ref targets were not checked.'
        )
    if _fresh_model(project, before):
        return None
    return (
        "The schemas passed, but the Mule Maven plugin did not build the application model, so error types and "
        "flow-ref targets were not checked. Possible causes: skipAST in pom.xml, a Mule domain dependency, a "
        "policy project, or configuration files only in subfolders of src/main/mule."
    )


def _namespace(node: dict[str, Any]) -> str:
    identifier = node.get("identifier")
    return str(identifier.get("namespaceUri", "")) if isinstance(identifier, dict) else ""


def _literal_reference(parameter: dict[str, Any]) -> str | None:
    """Return the config-ref value when it is written in the file as a plain name, else None."""
    if parameter.get("modelName") != "config-ref" or parameter.get("defaultValue") is True:
        return None
    if not isinstance(parameter.get("metadata"), dict):
        return None  # an implicit default, not written in any file
    value = parameter.get("value")
    candidates = [parameter.get("unresolvedValue"), value.get("aString") if isinstance(value, dict) else None]
    texts: list[str] = [text for text in candidates if isinstance(text, str)]
    if not texts or any("${" in text or "#[" in text for text in texts):
        return None  # resolved from a property or an expression: not known before deployment
    return texts[-1]


def check_config_refs(model: Path, project: Path) -> list[Finding] | None:
    """Report literal config-ref values that name no global element of the model; None if it cannot be read."""
    try:
        header, _, body = model.read_bytes().partition(b"\n")
        if header.strip() != MODEL_HEADER:
            return None
        tree = json.loads(body.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(tree, dict) or tree.get("artifactType") != "APPLICATION":
        return None
    components = tree.get("topLevelComponentAsts")
    if not isinstance(components, list):
        return None
    names: dict[str, set[str]] = {}
    for component in components:
        if isinstance(component, dict) and isinstance(component.get("componentId"), str):
            names.setdefault(component["componentId"], set()).add(_namespace(component))
    findings: list[Finding] = []
    pending = [component for component in components if isinstance(component, dict)]
    while pending:
        node = pending.pop()
        pending.extend(child for child in node.get("directChildren") or [] if isinstance(child, dict))
        for parameter in node.get("parameters") or []:
            target = _literal_reference(parameter) if isinstance(parameter, dict) else None
            if target is None or target in names:
                continue
            known = sorted(name for name, uris in names.items() if _namespace(node) in uris)
            hint = ", ".join(known[:KNOWN_NAMES_LIMIT]) + (", ..." if len(known) > KNOWN_NAMES_LIMIT else "")
            message = f"config-ref '{target}' does not name a global element" + (
                f"; global elements in the same namespace: {hint}" if known else ""
            )
            metadata = parameter["metadata"]
            line = metadata.get("startLine")
            file = metadata.get("fileName")
            findings.append(
                Finding(
                    CHECK,
                    "error",
                    _cap(message),
                    _resolve(project, file) if isinstance(file, str) else None,
                    line if isinstance(line, int) else None,
                )
            )
    return sorted(findings, key=lambda finding: (finding.file or "", finding.line or 0))


Dependency = tuple[str, str, str]  # groupId, artifactId, version of a mule-plugin dependency


def _effective_pom(maven: list[str], project: Path, offline: bool, timeout: int) -> tuple[ET.Element | None, bool]:
    """Run help:effective-pom: return the root of the pom it wrote (None when Maven could not write it) and
    whether Maven ran, so that a second try can help. A timeout or a Maven that cannot start is not tried again.
    """
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder, "effective-pom.xml")
        options = [*(["-o"] if offline else []), *FORCED_PROPERTIES]
        command = [*maven, "-B", "-q", *options, "help:effective-pom", f"-Doutput={output}"]
        try:
            completed = _run(command, project, timeout)
        except MavenEnvironmentError:
            return None, False
        if completed.returncode != 0:
            return None, True
        try:
            return ET.parse(output).getroot(), True  # noqa: S314  # written by Maven for this project
        except XML_ERRORS:
            return None, True


def effective_mule_plugin(
    maven: list[str], project: Path, offline: bool, timeout: int
) -> tuple[str | None, bool, list[Dependency]]:
    """Read Maven's effective pom: return why the project is a mule-plugin (or None), whether the pom could be
    read, and the mule-plugin dependencies with their resolved versions.

    Every execution with the process-classes goal counts, whatever its phase: the first one to run writes
    the model, and the plugin skips the later ones. A classifier set for packaging alone does not count.
    A timeout or a failed command means the pom could not be read; it does not stop the check.
    """
    root, maven_ran = _effective_pom(maven, project, offline, timeout)
    if root is None and maven_ran and not offline:
        # Without -o, Maven writes resolver status files into the local repository before it runs help:;
        # where that repository is read-only (measured in an agent sandbox), only an offline run can read the pom.
        root, _ = _effective_pom(maven, project, True, timeout)
    if root is None:
        return None, False, []
    ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
    dependencies = [
        (
            (dependency.findtext(f"{ns}groupId") or "").strip(),
            (dependency.findtext(f"{ns}artifactId") or "").strip(),
            (dependency.findtext(f"{ns}version") or "").strip(),
        )
        for dependency in root.findall(f"{ns}dependencies/{ns}dependency")
        if (dependency.findtext(f"{ns}classifier") or "").strip() == "mule-plugin"
    ]
    if (root.findtext(f"{ns}packaging") or "").strip() == "mule-plugin":
        return "the effective packaging is 'mule-plugin'", True, dependencies
    for plugin in root.findall(f"{ns}build/{ns}plugins/{ns}plugin"):
        if (plugin.findtext(f"{ns}artifactId") or "").strip() != "mule-maven-plugin":
            continue
        configurations = [
            execution.find(f"{ns}configuration")
            for execution in plugin.findall(f"{ns}executions/{ns}execution")
            if "process-classes" in [goal.text for goal in execution.findall(f"{ns}goals/{ns}goal")]
        ] or [plugin.find(f"{ns}configuration")]
        for configuration in configurations:
            classifier = "" if configuration is None else (configuration.findtext(f"{ns}classifier") or "")
            if classifier.strip().lower() == "mule-plugin":
                return (
                    "the effective mule-maven-plugin classifier for process-classes is 'mule-plugin'",
                    True,
                    dependencies,
                )
    return None, True, dependencies


def _error_enums(jar: Path) -> list[str]:
    """The constants of the enums in a connector jar that implement ErrorTypeDefinition: its error types."""
    names: list[str] = []
    with contextlib.suppress(OSError, zipfile.BadZipFile), zipfile.ZipFile(jar) as archive:
        for entry in archive.namelist():
            if entry.endswith(".class") and "rror" in entry.rsplit("/", 1)[-1]:
                with contextlib.suppress(ValueError, IndexError, struct.error, KeyError):
                    names += _enum_constants(archive.read(entry))
    return list(dict.fromkeys(names))


def _enum_constants(data: bytes) -> list[str]:
    """Read a class file: the enum constants when the class implements ErrorTypeDefinition, else []."""
    if data[:4] != b"\xca\xfe\xba\xbe":
        return []
    count = struct.unpack_from(">H", data, 8)[0]
    texts: dict[int, str] = {}
    classes: dict[int, int] = {}
    offset, index = 10, 1
    sizes = {3: 4, 4: 4, 5: 8, 6: 8, 8: 2, 9: 4, 10: 4, 11: 4, 12: 4, 15: 3, 16: 2, 17: 4, 18: 4, 19: 2, 20: 2}
    while index < count:
        tag = data[offset]
        if tag == 1:
            length = struct.unpack_from(">H", data, offset + 1)[0]
            texts[index] = data[offset + 3 : offset + 3 + length].decode("utf-8", "replace")
            offset += 3 + length
        elif tag == 7:
            classes[index] = struct.unpack_from(">H", data, offset + 1)[0]
            offset += 3
        else:
            offset += 1 + sizes[tag]  # an unknown tag raises KeyError: the class is skipped
        index += 2 if tag in (5, 6) else 1
    interface_count = struct.unpack_from(">H", data, offset + 6)[0]
    interfaces = [texts[classes[struct.unpack_from(">H", data, offset + 8 + 2 * i)[0]]] for i in range(interface_count)]
    if not any(name.endswith("/ErrorTypeDefinition") for name in interfaces):
        return []
    offset += 8 + 2 * interface_count
    constants = []
    fields, offset = struct.unpack_from(">H", data, offset)[0], offset + 2
    for _ in range(fields):
        flags, name, _descriptor, attributes = struct.unpack_from(">HHHH", data, offset)
        offset += 8
        for _ in range(attributes):
            offset += 6 + struct.unpack_from(">I", data, offset + 2)[0]
        if flags & 0x4000:  # ACC_ENUM
            constants.append(texts[name])
    return constants


def _known_types(namespace: str, dependencies: list[Dependency], project: Path | None = None) -> list[str]:
    """The error types of the connector that owns a namespace, read from its jar in the local repository."""
    wanted = NAMESPACE_ALIASES.get(namespace.lower(), namespace.lower())
    for group, artifact, version in dependencies:
        core = re.sub(r"^mule4?-|-(connector|module|extension)$", "", artifact)
        if core != wanted or ".." in group.split(".") or not version:
            continue
        jar = local_repository(project).joinpath(
            *group.split("."), artifact, version, f"{artifact}-{version}-mule-plugin.jar"
        )
        return _error_enums(jar)
    return []


def _add_known_types(findings: list[Finding], dependencies: list[Dependency], project: Path | None = None) -> None:
    """Add the real types of the namespace, and the nearest one, to each 'Could not find error' finding."""
    for finding in findings:
        unknown = UNKNOWN_ERROR.match(finding.message)
        if not unknown:
            continue
        namespace, identifier = unknown.groups()
        known = _known_types(namespace, dependencies, project)
        if not known:
            continue
        nearest = difflib.get_close_matches(identifier, known, n=1, cutoff=0.6)
        hint = f" Did you mean {namespace}:{nearest[0]}?" if nearest else ""
        finding.message = _cap(
            f"{finding.message}.{hint} The connector's jar defines these {namespace} types: {', '.join(known)}."
        )


def validate(project: Path, maven: list[str], *, offline: bool, timeout: int = TIMEOUT_SECONDS) -> dict[str, Any]:
    """Run process-classes and return the result as a JSON-ready dictionary."""
    version = maven_version(maven, project, timeout, from_option=True)
    reason, effective_pom_read, dependencies = effective_mule_plugin(maven, project, offline, timeout)
    if reason:
        raise MavenEnvironmentError(f"{reason}; {REFUSED}")
    command = [*maven, "-B", *(["-o"] if offline else []), *FORCED_PROPERTIES, "process-classes"]
    before = _model_times(project)
    completed = _run(command, project, timeout)
    output = completed.stdout + completed.stderr
    findings = parse_output(output, project)
    _add_known_types(findings, dependencies, project)
    goal_ran = bool(GOAL_RAN.search(output))
    errors = [finding for finding in findings if finding.severity == "error"]
    skipped = _model_skipped(output, project, before) if goal_ran and completed.returncode == 0 else None
    banner = PACKAGING_BANNER.search(output)
    plugin_banner = bool(banner and banner.group(1) == "mule-plugin")
    # A library can reference configs that the consuming application defines, so only applications are checked.
    checkable = goal_ran and completed.returncode == 0 and not skipped and effective_pom_read and not plugin_banner
    model = _fresh_model(project, before) if checkable else None
    references = check_config_refs(model, project) if model else None
    if references:
        findings += references
        errors += references
    unreadable = model is not None and references is None
    if unreadable:
        findings.append(
            Finding(
                CHECK, "warning", "The application model could not be read, so config-ref targets were not checked."
            )
        )
    if errors:
        status = "errors"
    elif completed.returncode != 0:
        status, failure = classify_failure(output, version, project)
        findings += failure
    elif not goal_ran:
        status = "environment"
        findings.append(
            Finding(
                CHECK,
                "error",
                "Maven succeeded but the Mule Maven plugin's process-classes goal did not run, so nothing was "
                "validated; check that pom.xml uses <packaging>mule-application</packaging>",
            )
        )
    elif skipped:
        status = "partial"
        findings.append(Finding(CHECK, "warning", skipped))
    else:
        status = "clean"
    if not effective_pom_read and status in ("clean", "partial"):
        findings.append(
            Finding(
                CHECK,
                "warning",
                "Maven's effective pom could not be read, so a mule-plugin classifier, which skips the model "
                "checks, could not be ruled out.",
            )
        )
    if plugin_banner and status in ("clean", "partial"):
        # Packaging resolved from a property: only Maven's banner shows it.
        status = "environment"
        findings.append(Finding(CHECK, "error", f"Maven resolved the packaging to 'mule-plugin'; {REFUSED}"))
    # Complete only with evidence: the goal ran, no schema error stopped it early and no check was skipped.
    # An unrecognised failure has no parsed errors, so it never counts as complete.
    # A schema that cannot be resolved, or a missing shared library, stops the plugin before the model checks.
    stopped_early = any(f.column is not None for f in errors) or bool(
        UNRESOLVED_SCHEMA.search(output) or MISSING_SHARED.search(output) or LOAD_ERROR.search(output)
    )
    parsed_all = status == "errors" and bool(errors) and not stopped_early
    complete = goal_ran and not skipped and not unreadable and effective_pom_read and (status == "clean" or parsed_all)
    return {
        "check": CHECK,
        "status": status,
        "complete": complete,
        "maven": {"command": " ".join(command), "version": version, "exit_code": completed.returncode},
        "findings": [asdict(finding) for finding in findings],
    }


EXIT_CODES = {"clean": 0, "errors": 1, "partial": 3, "environment": 3}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a Mule application with mvn process-classes.")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="project root (default: current directory)")
    parser.add_argument(
        "--maven",
        help=(
            "Maven executable (default: ./mvnw, then mvn on PATH; when that mvn is missing or 3.10 or later, "
            "the newest Maven 3.9 in ~/.m2/wrapper/dists or SDKMAN)"
        ),
    )
    parser.add_argument("--offline", action="store_true", help="run Maven in offline mode (-o)")
    add_timeout(parser)
    args = parser.parse_args(argv)
    project: Path = args.project.resolve()
    if not (project / "pom.xml").is_file():
        parser.error(f"--project: no pom.xml in {project}")
    try:
        result = validate(project, select_maven(project, args.maven), offline=args.offline, timeout=args.timeout)
    except MavenEnvironmentError as err:
        result = {
            "check": CHECK,
            "status": "environment",
            "complete": False,
            "maven": None,
            "findings": [asdict(Finding(CHECK, "error", _cap(str(err))))],
        }
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return EXIT_CODES[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
