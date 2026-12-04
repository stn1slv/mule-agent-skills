"""Validate a Mule application with the Mule Maven plugin and print the findings as JSON.

Usage:
    python3 mule_validate.py [--project DIR] [--maven PATH] [--offline]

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
  properties, profiles and parent poms) and refuses such projects; if the
  effective pom cannot be read, the result is marked incomplete.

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

import argparse
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

CHECK = "mule-validate"
MODEL_FILE = Path("target", "META-INF", "mule-artifact", "artifact.ast")
# The build directory can be renamed (<build><directory>), so look in every first-level folder.
MODEL_GLOB = "*/META-INF/mule-artifact/artifact.ast"
PACKAGING_BANNER = re.compile(r"^\[INFO\] -+\[ ([\w.-]+) \]-+\s*$", re.MULTILINE)
# Passed to every Maven command, so profiles activated by these properties match in all of them.
FORCED_PROPERTIES = ("-DskipAST=false", "-DskipASTValidation=false", "-DskipValidation=false")
REFUSED = "this check validates Mule applications; the plugin does not validate the model of a mule-plugin"
TIMEOUT_SECONDS = 900
MESSAGE_LIMIT = 1000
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
DOC_NAMESPACE = "http://www.mulesoft.org/schema/mule/documentation"
NO_MODEL = re.compile(r"^\[WARNING\] .*artifact AST for it cannot be generated", re.MULTILINE)
UNRESOLVED_ARTIFACT = re.compile(
    r"(?:Could not find artifact|could not be resolved:) ([\w.-]+:[\w.-]+:[\w.:-]+?)(?: |,|$)"
)
ERROR_LINE = re.compile(r"^\[ERROR\] (.*)$")
MAVEN_NOISE = re.compile(
    r"^(-> \[Help \d+\]|To see the full stack trace|Re-run Maven|For more information|\[Help \d+\]|$)"
)
# Maven problems that say nothing about the application. Checked in this order.
ENVIRONMENT_PATTERNS = (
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
    ("offline", re.compile(r"Cannot access .* in offline mode|offline mode and the artifact")),
    (
        "dependency-resolution",
        re.compile(
            r"Could not resolve dependencies|Could not collect dependencies|Could not transfer artifact"
            r"|Could not find artifact|Failed to read artifact descriptor|Non-resolvable"
        ),
    ),
)
# "from/to <server id> (<url>): status code: 401": the server entry of settings.xml that needs credentials.
REFUSED_REPOSITORY = re.compile(r"from/to ([\w.-]+) \(([^)\s]+)\): status code: (40[13])")
# Offline Maven names the artifact it could not find as group:artifact:type[:classifier]:version.
NOT_DOWNLOADED = re.compile(r"the artifact ([\w.-]+:[\w.-]+:[\w.-]+(?::[\w.-]+)?:[\w.-]+) has not been downloaded")
ENVIRONMENT_ADVICE = {
    "java": "Set JAVA_HOME to a JDK 17 installation, the version Mule 4.9 requires.",
    "maven-incompatible": (
        "Maven {version} does not work with the Mule Maven plugin; use Maven 3.9.x (pass its path with --maven)."
    ),
    "authentication": "A repository refused the credentials; check the servers in Maven's settings.xml.",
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
    """Raised when Maven cannot run the check, independent of the application."""


def select_maven(project: Path, explicit: str | None) -> list[str]:
    """Return the command that starts Maven: --maven, then ./mvnw, then mvn on PATH."""
    if explicit:
        # A path is resolved from the caller's directory; a bare name is looked up on PATH.
        return [str(Path(explicit).resolve())] if os.sep in explicit or "/" in explicit else [explicit]
    wrapper = project / ("mvnw.cmd" if os.name == "nt" else "mvnw")
    if wrapper.is_file() and os.access(wrapper, os.X_OK):
        return [str(wrapper.resolve())]
    found = shutil.which("mvn")
    if not found:
        raise MavenEnvironmentError("Maven was not found: install Maven 3.9, add a Maven wrapper, or pass --maven")
    return [found]


def _run(command: list[str], project: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603  # the command is Maven, chosen by select_maven()
            command,
            cwd=project,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except OSError as err:
        raise MavenEnvironmentError(f"cannot start {command[0]}: {err.strerror or err}") from err
    except subprocess.TimeoutExpired as err:
        raise MavenEnvironmentError(f"{' '.join(command)} did not finish within {timeout} seconds") from err


def maven_version(maven: list[str], project: Path) -> str | None:
    """Return the version of the selected Maven, or None when it cannot be read."""
    completed = _run([*maven, "-v"], project, timeout=120)
    match = MAVEN_VERSION.search(completed.stdout + completed.stderr)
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
    for name, url in dict.fromkeys(UNRESOLVED_SCHEMA.findall(output)):
        file = _resolve(project, name.strip())
        findings.append(Finding(CHECK, "error", _schema_advice(url), file, _line_of(project / file, url)))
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


def classify_failure(output: str, version: str | None) -> tuple[str, list[Finding]]:
    """Explain a failed Maven run that produced no configuration errors."""
    for kind, pattern in ENVIRONMENT_PATTERNS:
        if not pattern.search(output):
            continue
        artifacts = ", ".join(dict.fromkeys(UNRESOLVED_ARTIFACT.findall(output))) or "see the Maven output"
        advice = ENVIRONMENT_ADVICE[kind].format(version=version or "(unknown version)", artifacts=artifacts)
        if kind == "offline":
            advice += _local_versions_hint(output)
        if kind == "authentication":
            advice += _repository_hint(output)
        message = f"Maven could not run the check ({kind}). {advice} Maven said: {_excerpt(output)}"
        return "environment", [Finding(CHECK, "error", _cap(message))]
    return "errors", [Finding(CHECK, "error", _cap(f"Maven failed without a recognised error: {_excerpt(output)}"))]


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


def _local_repository() -> Path:
    """Maven's local repository: -Dmaven.repo.local in MAVEN_OPTS, else ~/.m2/repository."""
    with contextlib.suppress(ValueError):  # unbalanced quotes
        for option in shlex.split(os.environ.get("MAVEN_OPTS", "")):
            if option.startswith("-Dmaven.repo.local="):
                return Path(option.split("=", 1)[1]).expanduser()
    return Path.home() / ".m2" / "repository"


def _local_versions(group: str, artifact: str, extension: str, classifier: str | None) -> list[str]:
    """The versions of an artifact whose exact file (same type and classifier) is in the local repository.

    A failed download leaves a version folder with only .lastUpdated files, and a folder may hold only the
    .pom or the jar without the classifier; neither counts.
    """
    if ".." in group.split(".") or artifact in (".", ".."):
        return []
    folder = _local_repository().joinpath(*group.split("."), artifact)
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


def _local_versions_hint(output: str) -> str:
    """Name the versions the local repository has of each artifact that offline Maven could not find."""
    hints = []
    for coordinates in dict.fromkeys(NOT_DOWNLOADED.findall(output)):
        parts = coordinates.split(":")
        group, artifact, extension, wanted = parts[0], parts[1], parts[2], parts[-1]
        classifier = parts[3] if len(parts) == 5 else None
        versions = [found for found in _local_versions(group, artifact, extension, classifier) if found != wanted]
        if versions:
            hints.append(
                f" The local repository has {group}:{artifact} in versions {', '.join(versions[:10])}, "
                f"not {wanted}: use one of them."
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


def effective_mule_plugin(maven: list[str], project: Path, offline: bool) -> tuple[str | None, bool]:
    """Read Maven's effective pom: return (why the project is a mule-plugin or None, whether it could be read).

    Every execution with the process-classes goal counts, whatever its phase: the first one to run writes
    the model, and the plugin skips the later ones. A classifier set for packaging alone does not count.
    A timeout or a failed command means the pom could not be read; it does not stop the check.
    """
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder, "effective-pom.xml")
        options = [*(["-o"] if offline else []), *FORCED_PROPERTIES]
        command = [*maven, "-B", "-q", *options, "help:effective-pom", f"-Doutput={output}"]
        try:
            completed = _run(command, project, timeout=TIMEOUT_SECONDS)
            root = ET.parse(output).getroot()  # noqa: S314  # written by Maven for this project
        except (MavenEnvironmentError, OSError, ET.ParseError):
            return None, False
    if completed.returncode != 0:
        return None, False
    ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
    if (root.findtext(f"{ns}packaging") or "").strip() == "mule-plugin":
        return "the effective packaging is 'mule-plugin'", True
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
                return "the effective mule-maven-plugin classifier for process-classes is 'mule-plugin'", True
    return None, True


def validate(project: Path, maven: list[str], *, offline: bool, timeout: int = TIMEOUT_SECONDS) -> dict[str, Any]:
    """Run process-classes and return the result as a JSON-ready dictionary."""
    version = maven_version(maven, project)
    reason, effective_pom_read = effective_mule_plugin(maven, project, offline)
    if reason:
        raise MavenEnvironmentError(f"{reason}; {REFUSED}")
    command = [*maven, "-B", *(["-o"] if offline else []), *FORCED_PROPERTIES, "process-classes"]
    before = _model_times(project)
    completed = _run(command, project, timeout)
    output = completed.stdout + completed.stderr
    findings = parse_output(output, project)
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
        status, failure = classify_failure(output, version)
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
    # A schema that cannot be resolved stops the plugin at that file too.
    stopped_early = any(f.column is not None for f in errors) or bool(UNRESOLVED_SCHEMA.search(output))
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
    parser.add_argument("--maven", help="Maven executable to use instead of ./mvnw or mvn on PATH")
    parser.add_argument("--offline", action="store_true", help="run Maven in offline mode (-o)")
    args = parser.parse_args(argv)
    project: Path = args.project.resolve()
    if not (project / "pom.xml").is_file():
        parser.error(f"--project: no pom.xml in {project}")
    try:
        result = validate(project, select_maven(project, args.maven), offline=args.offline)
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
