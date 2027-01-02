"""Run a DataWeave script on sample inputs through MUnit and print each output as JSON.

Usage:
    python3 dw_run.py --project DIR (--script FILE | --config FILE --doc-name NAME [--variable NAME])
                      --input FILE [--input FILE ...] [--input-type MIME]
                      [--var NAME=FILE ...] [--attributes FILE]
                      [--maven PATH] [--offline] [--property KEY=VALUE ...]
                      [--output-dir DIR] [--timeout SECONDS]

The script runs in a throwaway copy of the project under its build folder
(target/), which is deleted afterwards: the project's own files never change.
The copy holds pom.xml, .mvn/, mule-artifact.json without its "configs" list,
src/main/resources (so the script can import the project's modules), and a
generated flow and suite that run the script once per --input. One Maven run
covers all inputs; it takes about 15 seconds.

- --script: a .dwl file. --config with --doc-name: the payload script of the
  ee:transform with that doc:name in a Mule configuration file, inline or as a
  resource. --variable NAME: the script of that transform's ee:set-variable.
- --input: a sample payload, given to the script as text with a media type:
  --input-type, or one guessed from the file extension (.json, .xml, .csv,
  .yaml, .txt). Reader properties go into the media type, quoted when they
  hold special characters, for example 'application/csv; separator=";"'.
- --var NAME=FILE: a variable for every run, read as a value (readUrl) with the
  media type of the file extension. --attributes FILE: a JSON object used as
  the message attributes.
- A .json, .xml, .csv or .yaml input read as text/plain with --input-type
  gets a "warning" in its case (a .txt copy of such a file is not detected):
  the script then sees a String, while a flow gives such a payload parsed (an HTTP body or
  response with that Content-Type), so payload as String passes here and
  fails in the flow (measured on Mule 4.9.22).

The output of each run is the exact text the script's writer produced, so
writer properties such as indent=false or separator=";" are kept. Output with
the media type application/java has no text form; it is shown as DataWeave
(application/dw). Long output is cut at 16,000 characters ("truncated").
--output-dir DIR also writes each full output to DIR/case-N.txt and names the
file in the case ("output_file"), so a large result can be read in full.

Output: {"check", "status", "cases", "error", "maven", "log", "findings"}. "log"
names the file with Maven's full output, target/dw-run.log, with the --property
values masked.
status: "ok" (every input produced output), "error" (the script does not
compile, or it failed on an input: see "error" or the case's "error", with the
line and column in the script; kind "input" means the input itself could not
be read with its media type) or "environment" (Maven, credentials or the
machine). Known limits: p() and secure properties have no values unless
--property gives them; Java classes of the project (src/main/java) and
other Mule configuration files are not in the copy.

Exit codes: 0 ok, 1 error, 2 usage error, 3 environment problem.
"""

from __future__ import annotations

import os  # isort: skip
import sys  # isort: skip

# python3 -I or -P leaves the script's own folder off sys.path, and the scripts import each other from it.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _python_check  # noqa: F401  # isort: skip  # before the other imports: a clear message on Python < 3.9

import argparse
import json
import re
import secrets
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import quoteattr

from mule_validate import (
    FORCED_PROPERTIES,
    TIMEOUT_SECONDS,
    MavenEnvironmentError,
    _cap,
    _run,
    add_timeout,
    classify_failure,
    maven_version,
    select_maven,
)
from munit_run import MASK, NO_SKIP, RESERVED_PROPERTIES, _masked, _property, _write_log, start_problem, summary
from project_files import XML_ERRORS, copy_maven_folder, keep_parent

CHECK = "dw-run"
LOG_FILE = "target/dw-run.log"
MAX_OUTPUT = 16_000
MEDIA_TYPES = {
    ".json": "application/json",
    ".xml": "application/xml",
    ".csv": "application/csv",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".txt": "text/plain",
}
# What a structured input read as text/plain hides: in a flow the same payload arrives parsed.
TEXT_WARNING = (
    "This {suffix} file was read as text/plain, so the script got a String. In a flow, a payload with a "
    "structured media type, such as an HTTP body or response with Content-Type {media}, arrives parsed: "
    'payload as String then fails with "Cannot coerce ... to String" (measured on Mule 4.9.22). Run the script '
    "with the media type that the flow gives. When the flow needs the text of a parsed payload, use "
    'write(payload, "{media}").'
)
EE = "{http://www.mulesoft.org/schema/mule/ee/core}"
DOC_NAME = "{http://www.mulesoft.org/schema/mule/documentation}name"
# A script that does not compile stops the start; Mule names the script's line and column.
COMPILE_ERROR = re.compile(
    r"ConfigurationException: \[dw-run\.xml:\d+\]: (?P<message>.*?)"
    r"(?: \(line (?P<line>\d+), column (?P<column>\d+)\):?)?$",
    re.MULTILINE,
)
# A script that fails on an input ends its test with the DataWeave message, up to "evaluating expression".
RUN_ERROR = re.compile(
    r"TestExecutionException: Error \[(?P<type>[\w:]+)\] while running test 'case-(?P<case>\d+)':\"(?P<message>.*?)\""
    r" evaluating expression:",
    re.DOTALL,
)
# Any other error that ends a run, such as a media type that cannot be parsed.
OTHER_RUN_ERROR = re.compile(
    r"TestExecutionException: Error \[(?P<type>[\w:]+)\] while running test 'case-(?P<case>\d+)':(?P<message>[^\n]*)"
)
BAD_MEDIA_TYPE = re.compile(r"MediaType cannot be parsed: (?P<value>[^\n]+)")
INPUT_ERROR = re.compile(r"while reading `(?:payload|vars\.\w+|attributes)` as \w+")
# A script that names a function or variable DataWeave cannot resolve compiles when it first runs.
LATE_COMPILE = re.compile(r"'\s+has errors:\s*(?P<errors>.*)", re.DOTALL)
LATE_LOCATION = re.compile(r" at (?P<line>\d+) : (?P<column>\d+)")
RUN_LOCATION = re.compile(r"\(line: (?P<line>\d+), column: (?P<column>\d+)\)")
TEST_LOG = """<?xml version="1.0" encoding="UTF-8"?>
<Configuration>
  <Appenders>
    <Console name="Console" target="SYSTEM_OUT"><PatternLayout pattern="%m%n"/></Console>
  </Appenders>
  <Loggers>
    <Logger name="dw-run" level="INFO"/>
    <Root level="ERROR"><AppenderRef ref="Console"/></Root>
  </Loggers>
</Configuration>
"""
FLOW = """<?xml version="1.0" encoding="UTF-8"?>
<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:ee="http://www.mulesoft.org/schema/mule/ee/core"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
 xsi:schemaLocation="http://www.mulesoft.org/schema/mule/core http://www.mulesoft.org/schema/mule/core/current/mule.xsd
 http://www.mulesoft.org/schema/mule/ee/core http://www.mulesoft.org/schema/mule/ee/core/current/mule-ee.xsd">
  <flow name="dw-run-flow">
    <ee:transform>
      <ee:message>
        <ee:set-payload resource="{resource}"/>
      </ee:message>
    </ee:transform>
    <logger level="ERROR" category="dw-run" message={message}/>
  </flow>
</mule>
"""
SUITE = """<?xml version="1.0" encoding="UTF-8"?>
<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:munit="http://www.mulesoft.org/schema/mule/munit"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
 xsi:schemaLocation="http://www.mulesoft.org/schema/mule/core http://www.mulesoft.org/schema/mule/core/current/mule.xsd
 http://www.mulesoft.org/schema/mule/munit http://www.mulesoft.org/schema/mule/munit/current/mule-munit.xsd">
  <munit:config name="dw-run-suite.xml"/>
{tests}</mule>
"""
TEST = """  <munit:test name="case-{index}">
    <munit:execution>
      <munit:set-event>
        <munit:payload value="#[MunitTools::getResourceAsString('{folder}/input-{index}')]" mediaType={media_type}/>
{attributes}{variables}      </munit:set-event>
      <set-variable variableName="dwRunCase" value="#['{index}']"/>
      <flow-ref name="dw-run-flow"/>
    </munit:execution>
  </munit:test>
"""


class UsageError(Exception):
    """The arguments name a script, input or file that cannot be used."""


def media_type(path: Path, given: str | None) -> str:
    if given:
        return given
    return MEDIA_TYPES.get(path.suffix.lower(), "text/plain")


def transform_script(config: Path, doc_name: str, project: Path, variable: str | None = None) -> str:
    """The payload script (or the script of one variable) of the ee:transform with that doc:name."""
    try:
        root = ET.parse(config).getroot()  # noqa: S314  # the project's own configuration file
    except XML_ERRORS as err:
        raise UsageError(f"--config: cannot read {config.name}: {err}") from None
    found = [t for t in root.iter(EE + "transform") if t.get(DOC_NAME) == doc_name]
    if len(found) != 1:
        raise UsageError(f"--doc-name: {len(found)} ee:transform elements named {doc_name!r} in {config.name}")
    names = [v.get("variableName") for v in found[0].iter(EE + "set-variable")]
    payload: ET.Element | None
    if variable:
        matches = [v for v in found[0].iter(EE + "set-variable") if v.get("variableName") == variable]
        if not matches:
            sets = f"; it sets {names}" if names else ""
            raise UsageError(f"--variable: the transform {doc_name!r} sets no variable {variable!r}{sets}")
        payload = matches[0]
    else:
        payload = found[0].find(f"{EE}message/{EE}set-payload")
    if payload is None:
        hint = f"; it sets the variables {names}: run one with --variable NAME" if names else ""
        raise UsageError(f"--doc-name: the transform {doc_name!r} sets no payload{hint}")
    resource = payload.get("resource")
    if resource:
        path = project / "src" / "main" / "resources" / resource
        if not path.is_file():
            raise UsageError(f"--doc-name: the transform's resource {resource} is not in src/main/resources")
        return _script(path, "--doc-name")
    return (payload.text or "").strip("\n")


def _artifact(project: Path) -> str:
    """mule-artifact.json without "configs": the copy holds none of the project's configuration files."""
    try:
        data = json.loads((project / "mule-artifact.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        data = {"minMuleVersion": "4.9.0", "javaSpecificationVersions": ["17"]}
    data.pop("configs", None)
    return json.dumps(data, indent=2) + "\n"


def _copy_pom(project: Path, copy: Path) -> None:
    """Copy pom.xml; a parent next to the project is found from the copy too."""
    shutil.copy2(project / "pom.xml", copy)
    try:
        tree = ET.parse(copy)  # noqa: S314  # the project's own pom.xml
    except XML_ERRORS:
        return  # Maven says what is wrong with it
    root = tree.getroot()
    if keep_parent(root, project, copy):
        if root.tag.startswith("{"):
            ET.register_namespace("", root.tag[1 : root.tag.index("}")])
        tree.write(copy, encoding="UTF-8", xml_declaration=True)


def _script(path: Path, option: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as err:
        raise UsageError(f"{option}: {path.name} is not valid UTF-8 (byte {err.start}): save it as UTF-8") from None


def build_copy(
    project: Path,
    work: Path,
    script: str,
    inputs: list[tuple[Path, str]],
    variables: list[tuple[str, Path]],
    attributes: Path | None,
    token: str,
) -> None:
    """Write the throwaway project that runs the script once per input."""
    _copy_pom(project, work / "pom.xml")
    copy_maven_folder(project, work)
    (work / "mule-artifact.json").write_text(_artifact(project), encoding="utf-8")
    resources = project / "src" / "main" / "resources"
    if resources.is_dir():
        shutil.copytree(resources, work / "src" / "main" / "resources")
    folder = f"dw-run-{token}"
    main = work / "src" / "main" / "resources" / folder
    main.mkdir(parents=True)
    (main / "script.dwl").write_text(script if script.endswith("\n") else script + "\n", encoding="utf-8")
    test_resources = work / "src" / "test" / "resources"
    data = test_resources / folder
    data.mkdir(parents=True)
    (test_resources / "log4j2-test.xml").write_text(TEST_LOG, encoding="utf-8")
    marker = f"DWRUN-{token}"
    # Java values have no text form, so they are shown as DataWeave; every other output keeps its own text.
    message = (
        f'#[output text/plain --- "{marker}-" ++ vars.dwRunCase ++ "-BEGIN" ++ (payload.^mimeType default "") ++ "|"'
        ' ++ (if ((payload.^mimeType default "") startsWith "application/java")'
        ' write(payload, "application/dw", {ignoreSchema: true})'
        ' else (payload.^raw as String {encoding: payload.^encoding default "UTF-8"}))'
        f' ++ "{marker}-" ++ vars.dwRunCase ++ "-END"]'
    )
    mule = work / "src" / "main" / "mule"
    mule.mkdir(parents=True)
    (mule / "dw-run.xml").write_text(
        FLOW.format(resource=f"{folder}/script.dwl", message=quoteattr(message)), encoding="utf-8"
    )
    attribute_xml = ""
    if attributes is not None:
        shutil.copy2(attributes, data / "attributes.json")
        value = f"#[readUrl('classpath://{folder}/attributes.json', 'application/json')]"
        attribute_xml = f"        <munit:attributes value={quoteattr(value)}/>\n"
    variable_xml = ""
    if variables:
        lines = []
        for index, (name, path) in enumerate(variables):
            shutil.copy2(path, data / f"var-{index}")
            value = f"#[readUrl('classpath://{folder}/var-{index}', '{media_type(path, None)}')]"
            lines.append(f"          <munit:variable key={quoteattr(name)} value={quoteattr(value)}/>\n")
        variable_xml = "        <munit:variables>\n" + "".join(lines) + "        </munit:variables>\n"
    tests = []
    for index, (path, kind) in enumerate(inputs, start=1):
        shutil.copy2(path, data / f"input-{index}")
        tests.append(
            TEST.format(
                index=index,
                folder=folder,
                media_type=quoteattr(kind),
                attributes=attribute_xml,
                variables=variable_xml,
            )
        )
    suite = work / "src" / "test" / "munit"
    suite.mkdir(parents=True)
    (suite / "dw-run-suite.xml").write_text(SUITE.format(tests="".join(tests)), encoding="utf-8")


def _location(text: str) -> tuple[int | None, int | None]:
    match = RUN_LOCATION.search(text)
    return (int(match.group("line")), int(match.group("column"))) if match else (None, None)


def parse_output(output: str, token: str, count: int) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Each input's output or error, and the compile error when the script did not start."""
    compiled = COMPILE_ERROR.search(output)
    if compiled:
        error = {
            "kind": "compile",
            "message": _cap(compiled.group("message").strip()),
            "line": int(compiled.group("line")) if compiled.group("line") else None,
            "column": int(compiled.group("column")) if compiled.group("column") else None,
        }
        return [{"status": "not run"} for _ in range(count)], error
    results: dict[int, dict[str, Any]] = {}
    marker = re.compile(
        rf"DWRUN-{token}-(?P<case>\d+)-BEGIN(?P<mime>[^|]*)\|(?P<text>.*?)DWRUN-{token}-(?P=case)-END", re.DOTALL
    )
    for match in marker.finditer(output):
        text = match.group("text")
        results[int(match.group("case"))] = {
            "status": "ok",
            "media_type": "application/dw"
            if match.group("mime").startswith("application/java")
            else match.group("mime"),
            "output": text,
        }
    for match in RUN_ERROR.finditer(output):
        case = int(match.group("case"))
        if case in results:
            continue
        message = match.group("message")
        late = LATE_COMPILE.search(message)
        if late:
            errors = late.group("errors").strip()
            located = LATE_LOCATION.search(errors)
            results[case] = {
                "status": "error",
                "error": {
                    "kind": "compile",
                    "type": match.group("type"),
                    "message": _cap(re.sub(r"\s*\n\s*", "; ", errors)),
                    "line": int(located.group("line")) if located else None,
                    "column": int(located.group("column")) if located else None,
                },
            }
            continue
        line, column = _location(message)
        # A --var or --attributes file that cannot be read fails in the generated readUrl, not in the script.
        # Mule repeats the failing expression right after the message, so the readUrl call shows there.
        after = output[match.end() : match.end() + 300]
        given = f"classpath://dw-run-{token}/" in message + after
        if given:
            line, column = None, None
        results[case] = {
            "status": "error",
            "error": {
                # DataWeave reads the input lazily, so an input it cannot parse fails inside the script.
                "kind": "input" if given or INPUT_ERROR.search(message) else "run",
                "type": match.group("type"),
                "message": _cap(message.split("\nTrace:")[0].strip()),
                "line": line,
                "column": column,
            },
        }
    bad_type = BAD_MEDIA_TYPE.search(output)
    for match in OTHER_RUN_ERROR.finditer(output):
        case = int(match.group("case"))
        if case in results:
            continue
        message = match.group("message").strip()
        kind = "run"
        if bad_type:
            kind = "input"
            message = (
                f"The media type {bad_type.group('value').strip()} cannot be parsed. Quote a parameter value that"
                ' holds ";" or other special characters, for example application/csv; separator=";".'
            )
        results[case] = {
            "status": "error",
            "error": {
                "kind": kind,
                "type": match.group("type"),
                "message": _cap(message),
                "line": None,
                "column": None,
            },
        }
    return [results.get(index, {"status": "not run"}) for index in range(1, count + 1)], None


def run(
    project: Path,
    maven: list[str],
    script: str,
    inputs: list[tuple[Path, str]],
    *,
    variables: list[tuple[str, Path]] | None = None,
    attributes: Path | None = None,
    offline: bool = False,
    properties: dict[str, str] | None = None,
    timeout: int = TIMEOUT_SECONDS,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    properties = properties or {}
    token = secrets.token_hex(6)
    work = project / "target" / f"dw-run-{token}"
    # Run only the generated suite, also when the pom selects other tests.
    options = [*(["-o"] if offline else []), *FORCED_PROPERTIES, *NO_SKIP, "-Dmunit.test=dw-run-suite.xml"]
    command = [*maven, "-B", *options, *(f"-D{key}={value}" for key, value in properties.items()), "test"]
    shown = [*maven, "-B", *options, *(f"-D{key}={MASK}" for key in properties), "test"]
    try:
        work.mkdir(parents=True)
        build_copy(project, work, script, inputs, variables or [], attributes, token)
        version = maven_version(maven, work, timeout, from_option=True)
        try:
            completed = _run(command, work, timeout)
        except MavenEnvironmentError as err:
            stopped = MavenEnvironmentError(_masked(str(err), properties))
            if err.output:
                stopped.log = _write_log(project, _masked(err.output, properties), LOG_FILE)
            raise stopped from err
    finally:
        shutil.rmtree(work, ignore_errors=True)
    output = completed.stdout + completed.stderr
    log = _write_log(project, _masked(output, properties), LOG_FILE)
    cases, error = parse_output(output, token, len(inputs))
    findings: list[str] = []
    counts = summary(output)
    if error or any(case["status"] == "error" for case in cases):
        status = "error"
    elif all(case["status"] == "ok" for case in cases) and completed.returncode == 0 and counts:
        status = "ok"
    else:
        findings, machine = start_problem(output, project, properties, offline=offline)
        if not findings:
            kind, failure = classify_failure(_masked(output, properties), version)
            machine = kind == "environment"
            findings = [f.message for f in failure] or ["MUnit ran, but the script's output was not found."]
        status = "environment" if machine else "error"
    for number, (case, (path, kind)) in enumerate(zip(cases, inputs), start=1):
        case["input"] = path.name
        case["input_type"] = kind
        structured = MEDIA_TYPES.get(path.suffix.lower(), "text/plain")
        if kind.split(";")[0].strip().lower() == "text/plain" and structured != "text/plain":
            case["warning"] = TEXT_WARNING.format(suffix=path.suffix.lower(), media=structured)
        if "error" in case:
            case["error"]["message"] = _masked(case["error"]["message"], properties)
        if "output" in case:
            text = _masked(case["output"], properties)
            if output_dir is not None:
                output_dir.mkdir(parents=True, exist_ok=True)
                target = output_dir / f"case-{number}.txt"
                target.write_text(text, encoding="utf-8")
                case["output_file"] = str(target)
            case["output"] = text[:MAX_OUTPUT]
            case["truncated"] = len(text) > MAX_OUTPUT
    if error:
        error["message"] = _masked(error["message"], properties)
    return {
        "check": CHECK,
        "status": status,
        "cases": cases,
        "error": error,
        "maven": {"command": " ".join(shown), "version": version, "exit_code": completed.returncode},
        "log": log,
        "findings": [_masked(f, properties) for f in findings],
    }


def _variable(text: str) -> tuple[str, Path]:
    name, separator, value = text.partition("=")
    if not separator or not re.fullmatch(r"[A-Za-z_]\w*", name):
        raise argparse.ArgumentTypeError("expected NAME=FILE, with a name of letters, digits and '_'")
    return name, Path(value)


def _located(path: Path, project: Path) -> Path:
    """A relative path that is not found from the current folder is read from the project root instead."""
    if path.is_absolute() or path.is_file():
        return path
    inside = project / path
    return inside if inside.is_file() else path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a DataWeave script on sample inputs through MUnit.")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="project root (default: current directory)")
    parser.add_argument("--script", type=Path, help="a .dwl file to run")
    parser.add_argument("--config", type=Path, help="a Mule configuration file with the ee:transform to run")
    parser.add_argument("--doc-name", help="the doc:name of that ee:transform")
    parser.add_argument("--variable", help="with --config: run the script of this ee:set-variable, not the payload")
    parser.add_argument("--input", type=Path, action="append", required=True, help="a sample payload (repeatable)")
    parser.add_argument("--input-type", help="the media type of every input (default: from the file extension)")
    parser.add_argument("--var", type=_variable, action="append", default=[], metavar="NAME=FILE")
    parser.add_argument("--attributes", type=Path, help="a JSON object used as the message attributes")
    parser.add_argument(
        "--maven",
        help=(
            "Maven executable (default: ./mvnw, then mvn on PATH; when that mvn is missing or 3.10 or later, "
            "the newest Maven 3.9 in ~/.m2/wrapper/dists or SDKMAN)"
        ),
    )
    parser.add_argument("--offline", action="store_true", help="run Maven in offline mode (-o)")
    add_timeout(parser)
    parser.add_argument("--property", action="append", type=_property, default=[], metavar="KEY=VALUE")
    parser.add_argument("--output-dir", type=Path, help="also write each full output to DIR/case-N.txt")
    args = parser.parse_args(argv)
    project: Path = args.project.resolve()
    if not (project / "pom.xml").is_file():
        parser.error(f"--project: no pom.xml in {project}")
    if bool(args.script) == bool(args.config) or bool(args.config) != bool(args.doc_name):
        parser.error("give --script, or --config with --doc-name")
    if args.variable and not args.config:
        parser.error("--variable needs --config and --doc-name")
    args.input = [_located(path, project) for path in args.input]
    args.var = [(name, _located(path, project)) for name, path in args.var]
    args.script, args.config, args.attributes = (
        _located(path, project) if path else path for path in (args.script, args.config, args.attributes)
    )
    files = [*args.input, *(path for _, path in args.var), *([args.attributes] if args.attributes else [])]
    missing = [str(path) for path in files if not path.is_file()]
    if missing:
        parser.error(f"not a file: {', '.join(missing)}")
    if RESERVED_PROPERTIES & {key for key, _ in args.property}:
        parser.error("--property cannot set what this script controls")
    if args.output_dir and args.output_dir.exists() and not args.output_dir.is_dir():
        parser.error(f"--output-dir: not a folder: {args.output_dir}")
    try:
        if args.script:
            if not args.script.is_file():
                parser.error(f"--script: not a file: {args.script}")
            script = _script(args.script, "--script")
        else:
            script = transform_script(args.config, args.doc_name, project, args.variable)
    except UsageError as err:
        parser.error(str(err))
    inputs = [(path, media_type(path, args.input_type)) for path in args.input]
    try:
        result = run(
            project,
            select_maven(project, args.maven),
            script,
            inputs,
            variables=args.var,
            attributes=args.attributes,
            offline=args.offline,
            properties=dict(args.property),
            timeout=args.timeout,
            output_dir=args.output_dir.resolve() if args.output_dir else None,
        )
    except MavenEnvironmentError as err:
        result = {
            "check": CHECK,
            "status": "environment",
            "cases": [],
            "error": None,
            "maven": None,
            "log": err.log,
            "findings": [_cap(str(err))],
        }
    # A console with another encoding, such as cp1252 on Windows, cannot print every character of the output.
    plain = (sys.stdout.encoding or "").lower().replace("-", "").replace("_", "") != "utf8"
    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=plain) + "\n")
    return {"ok": 0, "error": 1, "environment": 3}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
