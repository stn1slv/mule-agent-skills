"""Run the MUnit tests of a Mule 4 application and print the result as JSON.

Usage:
    python3 munit_run.py [--project DIR] [--maven PATH] [--offline] [--check-all-flows]
                         [--test SUITE_OR_TEST] [--property KEY=VALUE ...] [--timeout SECONDS]

Runs ``mvn test`` in the project, without changing any of its source files. MUnit needs
the MuleSoft Enterprise repository credentials in Maven's settings.xml.

- ``--check-all-flows`` passes ``-Dmunit.disable.lazy.initialization=true``.
  MUnit then initialises every flow and global element at startup, not only the
  ones a test runs, so a missing property or a DataWeave syntax error in a flow
  that no test calls stops the run. It does not run those flows: an unknown
  DataWeave module or function is still found only by a test that runs it. It
  also starts unused HTTP listeners and TLS contexts, so a port in use or a
  missing test keystore stops the run too; those are reported as "environment".
  MUnit 3.4.0 and 3.7.5 cannot start every flow when more than one suite runs (measured on
  Mule 4.9.9: "expected single matching bean" for MunitModule). So with two or
  more active suites and no ``--test``, the script first starts every flow with
  the first suite only; if the application starts, a normal run of all suites
  gives the results and the coverage. ``startup_check`` in the output names the
  suite and whether the application started.
- ``--test`` passes ``-Dmunit.test`` (a suite file name pattern, optionally
  followed by ``#`` and the exact test name: a pattern there ran no test with
  MUnit 3.4.0 and 3.7.5, although the MUnit documentation says it accepts
  regular expressions).
- ``--property`` passes ``-DKEY=VALUE`` to Maven and MUnit, for values the tests
  need, such as the environment name. Values are masked in the Maven command
  of the output, and in messages when they are 4 or more characters long.

- ``--timeout`` stops Maven, and the Java process that runs the tests, after this
  time (default: 900 seconds). The output so far stays in the log file.

The script switches off what skips tests silently (``skipTests``,
``skipMunitTests``, ``maven.test.skip``) and makes MUnit fail when no test
runs. A project can still skip MUnit with a literal setting in pom.xml; the
result is then not "passed", because "passed" needs positive evidence: Maven
exit code 0 and an MUnit summary from this run with at least one test.

Output: {"check", "status", "check_all_flows", "tests", "coverage", "maven", "log", "findings"},
and "startup_check" after a start check with one suite. "log" names the file with
Maven's full output of the run whose results are shown, target/munit-run.log, with
the --property values masked; it is null when it could not be written. Search
it for the application's own log lines.
status: "passed", "failed" (a test failed, the application could not start or
Maven failed for a reason in the project, such as a MUnit version that cannot
create the runtime), or "environment" (Maven, the credentials, a port in use,
missing TLS material or a runtime missing from the local repository in an
offline run: not a defect of the application). "tests" holds the MUnit counts,
or null when MUnit did not run.
Findings point at the test suite or the configuration file when Mule reports a
location; otherwise file and line are null. More than three tests that failed with
the same message are one finding, which names them. A "warning" finding does not change
the status: it names a test whose ``munit:validation`` never runs because the
test also sets ``expectedErrorType``, or a ``mock-when``, ``spy`` or
``verify-call`` (only one that passes with zero calls, such as ``times="0"``)
whose attributes match no processor of its type in the application, the test
suites and the files they import: MUnit ignores such a matcher without an
error (measured with MUnit 3.7.5; matching is exact). When an import cannot be
read, matchers of a flow are not judged and the message names the import. It
also names a test switched off with ``ignore="true"`` and a test that checks
nothing: no assertion that can fail, ``verify-call``, ``fail`` or expected error, in
the test or in a flow of the test files that it calls.

When all tests pass but the project's coverage limit fails the build, the
finding says so. "coverage" is null unless the project's pom.xml switches MUnit
coverage on (``<runCoverage>true</runCoverage>``; this script never changes the
pom), and null with a warning when the tests ran on the Mule Kernel, which
measures no coverage. It then holds the application coverage from MUnit's summary, the limits
that failed, and the flows with processors no test ran, with their lines.
Those flows come from ``coverage-report.data``, an internal file of the MUnit
Maven plugin (read as written by 3.4.0); when the file is missing, old or in
another shape, "uncovered" is null and the rest stays. With ``--test`` the
numbers count only the selected tests. Known limits: one Maven module per run (no multi-module
builds); with ``redirectTestOutputToFile`` the startup cause is not in Maven's
output, so the finding is less precise; MUnit itself writes the -D values into
its reports under the build directory, which this script never prints.

Two runs at the same time in one project would mix their reports, so the second one
stops with "environment" while the first one runs.

Exit codes: 0 passed, 1 failed, 2 usage error, 3 environment problem.
"""

from __future__ import annotations

import os  # isort: skip
import sys  # isort: skip

# python3 -I or -P leaves the script's own folder off sys.path, and the scripts import each other from it.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _python_check  # noqa: F401  # isort: skip  # before the other imports: a clear message on Python < 3.9

import argparse
import contextlib
import json
import re
import xml.etree.ElementTree as ET
import xml.parsers.expat
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from typing import Any

import mule_lint
import project_files
from mule_config import fixed_text
from mule_validate import (
    FORCED_PROPERTIES,
    MESSAGE_LIMIT,
    TIMEOUT_SECONDS,
    Finding,
    MavenEnvironmentError,
    _cap,
    _run,
    add_timeout,
    classify_failure,
    maven_version,
    parse_output,
    select_maven,
)

CHECK = "munit-run"
# Properties this script sets itself; a --property must not change them.
RESERVED_PROPERTIES = frozenset(
    {
        "munit.disable.lazy.initialization",
        "munit.test",
        "skipTests",
        "skipMunitTests",
        "maven.test.skip",
        "munit.failIfNoTests",
        "skipAST",
        "skipASTValidation",
        "skipValidation",
    }
)
EAGER = "-Dmunit.disable.lazy.initialization=true"
NO_SKIP = ("-DskipTests=false", "-DskipMunitTests=false", "-Dmaven.test.skip=false", "-Dmunit.failIfNoTests=true")
MASK = "****"
MASK_MIN_LENGTH = 4
REPORT_GLOB = "*/surefire-reports/TEST-munit.*.xml"
GOAL_RAN = re.compile(r"--- (?:munit|munit-maven-plugin):\S+:test ")
# A parameterization follows the file name, and its name can hold spaces: "orders-suite.xml[new order]".
SUITE_RESULT = re.compile(
    r"^\[INFO\]\s+>> (?P<suite>\S.*?) test result: Tests: (?P<tests>\d+), Errors: (?P<errors>\d+), "
    r"Failures: (?P<failures>\d+), Skipped: (?P<skipped>\d+)",
    re.MULTILINE,
)
# "(No tests run) <<< ERROR": the application did not start; without the error mark every test was ignored.
SUITE_NOT_RUN = re.compile(r"^\[INFO\]\s+>> (?P<suite>\S.*?) \(No tests run\)(?P<error> <<< ERROR)?", re.MULTILINE)
# MUnit found no suite for -Dmunit.test (measured: a bare file name for a suite in a subfolder).
NO_TESTS = re.compile(r"No tests were executed!")
MUNIT_RUNTIME = re.compile(r"^\[INFO\] Running MULE\w* with version (?P<version>\S+)", re.MULTILINE)
OLDEST_MULE = (4, 9)  # the oldest version that the skills are made for
JAVA_17_MULE = (4, 6)  # the first version that runs on Java 17 (MuleSoft documentation, Java support)
NO_SUITES = re.compile(r"No tests suites were found!")
COVERAGE_BELOW = re.compile(r"^\[ERROR\]\s+\* (?P<message>.*coverage is below defined limit.*)$", re.MULTILINE)
COVERAGE_SUMMARY = re.compile(r"^\[INFO\]\s+MUnit Coverage Summary\s*$", re.MULTILINE)
# The JVM's locale decides the decimal mark.
APPLICATION_COVERAGE = re.compile(r"^\[INFO\]\s+\* Application Coverage: (?P<percent>\d+(?:[.,]\d+)?)%", re.MULTILINE)
COVERAGE_DATA_GLOB = "*/munit-reports/coverage-report.data"
CUT_VALUE = ' (cut; the whole value is in the file that "log" names)'
# Measured with MUnit 3.7.5 on Mule 4.9.22: the build passed although the application had a coverage limit of 100.
COVERAGE_SKIPPED = re.compile(r"^\[WARNING\]\s+Coverage is a EE only feature", re.MULTILINE)
COVERAGE_SKIPPED_MESSAGE = (
    "pom.xml switches MUnit coverage on, but the tests ran on the Mule Kernel, where MUnit measures no coverage and "
    "checks no limit: the build passes below the limit too. The build chooses the Kernel for an application without an "
    'ee: element. To measure coverage, set "requiredProduct": "MULE_EE" in mule-artifact.json; see '
    "references/coverage.md of the mule-munit skill."
)
MAX_UNCOVERED_FLOWS = 25
SAME_PROBLEM = 3  # more tests than this with the same message give one finding
MAX_NAMES = 10
MAX_PROBLEMS = 30  # different messages of failed tests in one result
MAX_UNCOVERED_LINES = 20
TEST_FAILED = re.compile(r"^\[INFO\]\s+--- (?P<test>.+?) <<< (?:FAILED|ERROR)\s*$", re.MULTILINE)
# Printed when the application could not be deployed, also when each suite then reports its tests as errors.
RUN_NOT_STARTED = re.compile(r"^\[ERROR\] Run failed to start:", re.MULTILINE)
# MUnit 3.4.0 and 3.7.5 cannot start every flow with more than one suite in the same run.
SEVERAL_SUITES_EAGER = re.compile(
    r"No qualifying bean of type '[\w.]*MunitModule' available: expected single matching bean"
)
MUNIT_NS = "{http://www.mulesoft.org/schema/mule/munit}"
TOOLS_NS = "{http://www.mulesoft.org/schema/mule/munit-tools}"
MATCHERS = ("mock-when", "spy", "verify-call")
# A configuration or test suite that fails its schema; Mule prints each error as a SAX line after this one.
PARSE_FAILED = re.compile(r"There (?:was|were) '\d+' errors? while parsing the given file '(?P<file>[^']+)'")
SCHEMA_ERROR = re.compile(
    r"SAXParseException; lineNumber: (?P<line>\d+); columnNumber: (?P<column>\d+); (?P<message>.+)$", re.MULTILINE
)
# A configuration or test suite that is not well-formed XML: MUnit cannot build the application at all.
NOT_WELL_FORMED = re.compile(
    r"Fail to create application structure: .*?SAXParseException; systemId: (?:file:)?(?P<path>[^;]+); "
    r"lineNumber: (?P<line>\d+); columnNumber: (?P<column>\d+); (?P<message>.+?)(?: -> \[Help \d+\])?$",
    re.MULTILINE,
)
# Mule's default layout prints "<time> [<thread>] ERROR <logger> - <message>"; a project's own log4j2.xml often
# prints "ERROR <date> <time> [<thread>] [event: ...] <logger>: <message>" (the Anypoint Studio pattern). Accept
# both, but only timestamps and [...] fields around ERROR, so a line that quotes such text does not match.
_LOG_FIELD = r"(?:[\d:.,+TZ-]+|\[[^\]\n]*\])"
STARTUP_ERROR = re.compile(
    rf"^(?:{_LOG_FIELD}[ \t]+)*ERROR[ \t]+(?:{_LOG_FIELD}[ \t]+)*"
    r"org\.mule\.runtime\.module\.deployment\.\S*?DefaultMuleApplication(?: -|:) (?P<message>.+)$",
    re.MULTILINE,
)
# MUnit 3.7.5 prints "<ISO time> <thread> ERROR <message>" without the logger, also with mule-maven-plugin 4.10.3
# (measured on Mule 4.9.9 and 4.9.22). The deployer logs on these two threads; the records that only say the
# deployment failed or what was shut down follow the cause.
MUNIT37_STARTUP_ERROR = re.compile(
    r"^\d{4}-\d\d-\d\dT[\d:.]+Z[ \t]+(?:Embedded|ArtifactDeployer\.start\.\d+)[ \t]+ERROR[ \t]+"
    r"(?P<message>(?!Failed to deploy artifact |Thread '|Failed to shut down registry |Uncaught throwable in task )"
    r".+)$",
    re.MULTILINE,
)
# Batch is only in the Enterprise Edition (MuleSoft documentation). MUnit takes the runtime product from the
# requiredProduct that the build writes into the packaged mule-artifact.json; mule-maven-plugin 4.10.3 wrote MULE_EE
# for an application with an ee: element and MULE otherwise, and on the Mule Kernel an application with batch:job
# could not load its schema (measured with MUnit 3.4.0 and 3.7.5 on Mule 4.9.9 and 4.9.22). The Kernel could not load
# the schema of api-gateway:autodiscovery either, and "requiredProduct": "MULE_EE" made it start (measured with
# MUnit 3.7.5 on Mule 4.9.22).
EE_SCHEMA = re.compile(
    r"Can't resolve (?P<url>http://www\.mulesoft\.org/schema/mule/(?P<module>batch|api-gateway)/\S+?\.xsd)"
)
KERNEL_PRODUCT = re.compile(r"Running MULE_CE |Product: MULE_CE,")
PARAM_ERROR = re.compile(r"Exception (?:thrown for param \S+ @|processing component request for) ")
EXCEPTION_LINE = re.compile(r"^(?:[\w$]+\.)+[\w$]*(?:Exception|Error): (?P<text>\S.*)$")
DEPLOYER_LOGGER = re.compile(r"org\.mule\.runtime\.module\.deployment\.\S*?DefaultMuleApplication$")
# Mule lists every configuration problem of a failed start in one exception, one "[file.xml:N]: text" per line.
# A problem with several places lists them all: "[suite.xml:10; suite.xml:11]: ..." (measured on Mule 4.9.22).
_PLACES = r"[^\]\s:;]+\.xml:\d+(?:; [^\]\s:;]+\.xml:\d+)*"
CONFIG_PROBLEM = re.compile(rf"^\[{_PLACES}\]: \S")
# Problems Mule lists with the real error although they do not stop the start (measured on Mule 4.9.9).
KNOWN_WARNINGS = ("Connection is not secure. Should use `HTTPS`",)
# The test error MUnit reports for a suite whose application could not be deployed.
DEPLOYMENT_TEST_ERROR = re.compile(r"ended with an error: (?:[\w$]+\.)*DeploymentException: ")
NOT_STARTED_UNKNOWN = (
    "The application did not start, and this script could not read the cause from the log; search the Maven "
    "output for ConfigurationException or Caused by."
)
# minMuleVersion in mule-artifact.json above the runtime: the deployer refuses the application (measured on 4.9.9;
# 4.9.22 says "newer" instead of "newest").
RUNTIME_TOO_OLD = re.compile(
    r"(?:Artifact \S+ )?requires a newe(?:st|r) runtime version\. Artifact required version is (?P<wanted>\S+) "
    r"and Mule Runtime version is (?P<runtime>\S+?)\.?$",
    re.MULTILINE,
)
# The exception text that log4j prints after the log line, in any layout: the cause when no log line is readable.
PLAIN_CONFIG_ERROR = re.compile(
    r"^(?:Caused by: )?(?:[\w.$]+: )*?(?P<message>(?:[\w.$]+\.)?ConfigurationException: \[" + _PLACES + r"\]: .+)$",
    re.MULTILINE,
)
# The same for a problem without a place, such as a missing property, with a project's log pattern that holds only the
# message (measured with MUnit 3.7.5 on Mule 4.9.22).
PLAIN_DEPLOYMENT_ERROR = re.compile(
    r"^(?:[\w$]+\.)+DeploymentInitException: (?:(?:[\w$]+\.)*[A-Z][\w$]*(?:Exception|Error): )?(?P<message>\S.*)$",
    re.MULTILINE,
)
# The first place of a problem: its file and line.
CONFIG_LOCATION = re.compile(r"\[(?P<file>[^\]\s:;]+\.xml):(?P<line>\d+)(?:; [^\]\s:;]+\.xml:\d+)*\]")
TEST_LOCATION = re.compile(r"at file: \[(?P<file>[^\]]+)\], line: \[(?P<line>\d+)\]")
# DataWeave cannot write a single value as XML or CSV (measured on Mule 4.9.9 and 4.9.22). In the log of a handled
# error, the element with its file and line follows the message.
WRITER_ERROR = re.compile(
    r"Trying to output non-whitespace characters outside main element tree|CSV Structure should be either"
)
LOGGED_WRITER_ERROR = re.compile(
    rf'^Message +: "?(?P<error>{WRITER_ERROR.pattern})[^\n]*\n(?:(?!Element ).*\n){{0,8}}'
    r"Element +: \S+ @ [^:\s]+:(?P<place>\S+:\d+)",
    re.MULTILINE,
)
FAILED_TEST = re.compile(
    r"Test '(?P<name>.*?)' in \S+?\.xml(?:\[[^\n]*?\])? (?P<problem>(?:failed|ended with an error): .*)", re.DOTALL
)
NO_CALL = re.compile(r"On (?P<processor>[\w:.-]+)\. Expected \d+ but got 0 calls")
# Attributes of a matcher that are text, so their type is right (measured with MUnit 3.7.5)
TEXT_ATTRIBUTES = {"doc:name", "doc:id", "name", "config-ref", "method", "path", "topic"}
SKIPPED = re.compile(
    r"Run of \S+ skipped\. Property \[\w+\] was set to true|Skipping execution of munit because it has already been run"
    r"|MUnit will not run, no MUnit suites found|No MUnit test suite files found"
)
# MUnit could not build or start the runtime that runs the tests, so every suite ends with this error.
CONTAINER_ERROR = re.compile(
    r"^\[ERROR\] An error occurred: \S*IllegalStateException: Cannot (?P<step>create|start) embedded container",
    re.MULTILINE,
)
# A runtime artifact Maven could not resolve; in an offline run, one that was never downloaded.
OFFLINE_MODE = "in offline mode"
NOT_DOWNLOADED = re.compile(r"The following artifacts could not be resolved: (?P<artifact>\S+?) \(absent\)")
CONTAINER_NOT_CREATED = (
    'MUnit could not create the runtime that runs the tests ("Cannot create embedded container"), so every test '
    "ended with this error. The Maven output names the cause under Caused by. A known cause is a Java module error "
    "when the MUnit version does not support the runtime: MUnit 3.4.0 failed this way with Mule 4.9.12 to 4.9.24 "
    "(measured on Java 17). Do not change the runtime version for this: report the conflict and propose a MUnit "
    "version that runs on it. references/pom-and-artifact.md of the mule-project skill lists the measured pairs."
)
# The exact runtime messages of failures that come from the machine or from missing test TLS material. They must
# start the text, after the names of the exceptions that carry them: anything later can quote application source.
TEST_ENVIRONMENT = re.compile(
    r"(?:[\w.$]+(?:Exception|Error): )*"
    r"(?:Could not start HTTP server for '[^']*' on port \d+: Address already in use"
    r"|KeyStore must be configured for server side SSL in configuration '[^']*')"
)


def _test_location(project: Path, suite: str | None, message: str) -> tuple[str | None, int | None]:
    """Locate a problem: the test line MUnit names, else the configuration file Mule names, else the suite file.

    An assertion failure always names its test line. Its expected and actual values can contain any text,
    including text that looks like a configuration location, so the test line must win.
    """
    located = TEST_LOCATION.search(message)
    configs = [] if located else list(CONFIG_LOCATION.finditer(message))
    # Mule can list a known warning first, such as "Connection is not secure" for an HTTP configuration; point
    # at the first real problem (measured: a namespace error in a suite came second).
    real = [match for match in configs if not message[match.end() :].lstrip(": ").startswith(KNOWN_WARNINGS)]
    config = (real or configs)[0] if configs else None
    source = _source_file(project, config.group("file")) if config else None
    if config and source:  # a configuration file or a suite, also in a subfolder
        return source, int(config.group("line"))
    name = (located.group("file") if located else suite or "").partition("[")[0]
    if not name:
        return None, None
    tests = project / "src" / "test" / "munit"
    matches = sorted(tests.rglob(Path(name).name)) if tests.is_dir() else []
    file = matches[0].relative_to(project).as_posix() if len(matches) == 1 else None
    return file, int(located.group("line")) if located and file else None


def _suite_file(classname: str) -> str:
    """Turn a report class name such as MULE_EE.4.9.9.app-suite into the suite file name app-suite.xml. The name of a
    parameterization stays behind it, as in MUnit's own output: app-suite.xml[new order]."""
    match = re.match(r"^[A-Z_]+\.\d+(?:\.\d+)*\.(.+)$", classname, re.DOTALL)
    name, bracket, parameterization = (match.group(1) if match else classname).partition("[")
    return f"{name}.xml{bracket}{parameterization}"


def _suite(project: Path, name: str) -> ET.Element | None:
    """The suite with this file name, when there is exactly one that can be read."""
    paths = list((project / "src" / "test" / "munit").rglob(name.partition("[")[0]))
    try:
        return ET.parse(paths[0]).getroot() if len(paths) == 1 else None  # noqa: S314  # a suite of this project
    except project_files.XML_ERRORS:
        return None


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None  # for example a link to a missing file


def _report_times(project: Path, pattern: str = REPORT_GLOB) -> dict[Path, float]:
    """Return the modification time of every MUnit report; unreadable entries are left out."""
    times = {report: _mtime(report) for report in project.glob(pattern)}
    return {report: time for report, time in times.items() if time is not None}


def _uncovered(project: Path, before: dict[Path, float]) -> tuple[list[dict[str, Any]], bool] | None:
    """Flows with processors no test ran, from the coverage data this run wrote; None when there is none to read.

    The data file is internal to the MUnit Maven plugin, so any other shape gives None instead of a guess.
    """
    fresh = [
        data
        for data, time in _report_times(project, COVERAGE_DATA_GLOB).items()
        if data not in before or time > before[data]
    ]
    if len(fresh) != 1:
        return None
    try:
        resources = json.loads(fresh[0].read_text(encoding="utf-8"))["resources"]
        flows: list[dict[str, Any]] = []
        for resource in resources:
            name = str(resource["name"])
            file = _source_file(project, name) or name
            for flow in resource["flows"]:
                covered = {str(location["path"]) for location in flow["coveredLocations"]}
                missed = [location for location in flow["locations"] if str(location["path"]) not in covered]
                if not missed:
                    continue
                lines = sorted({int(location["lineNumber"]) for location in missed})
                flows.append(
                    {
                        "file": file,
                        "flow": str(flow["name"]),
                        "processors": len(flow["locations"]),
                        "not_run": len(missed),
                        "lines": lines[:MAX_UNCOVERED_LINES],
                    }
                )
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return flows[:MAX_UNCOVERED_FLOWS], len(flows) > MAX_UNCOVERED_FLOWS


def coverage(output: str, project: Path, before: dict[Path, float], test: str | None) -> dict[str, Any] | None:
    """The coverage of this run, or None when MUnit printed no coverage summary (coverage switched off)."""
    if not COVERAGE_SUMMARY.search(output):
        return None
    application = APPLICATION_COVERAGE.search(output)
    uncovered = _uncovered(project, before)
    return {
        "application_percent": float(application.group("percent").replace(",", ".")) if application else None,
        "below_limit": [match.group("message").strip() for match in COVERAGE_BELOW.finditer(output)],
        "uncovered": None if uncovered is None else uncovered[0],
        "uncovered_truncated": False if uncovered is None else uncovered[1],
        "selected_tests_only": test is not None,
    }


def _report_root(report: Path, before: dict[Path, float]) -> ET.Element | None:
    """Parse a report written by this run (new, or newer than before it); None for an old or broken one.

    File times are compared with file times, not with the clock: some file systems store a coarser time.
    """
    try:
        if report in before and report.stat().st_mtime <= before[report]:
            return None  # a report from an earlier run
        return ET.parse(report).getroot()  # noqa: S314  # written by MUnit for this project
    except project_files.XML_ERRORS:
        return None


def _compared_values(lines: list[str]) -> str | None:
    """The expected and the actual value of a failed assertion, each on one line, without the stack trace.

    MUnit prints an object or an array over many lines, and a line feed inside a text as \\n (measured with 3.7.5 for
    assert-equals and assert-that), so joining the lines changes no value.
    """
    end = next((i for i, line in enumerate(lines) if line.startswith("\tat ")), len(lines))
    expected = next((i for i, line in enumerate(lines[:end]) if line.startswith("Expected:")), end)
    actual = next((i for i, line in enumerate(lines[:end]) if i > expected and line.strip().startswith("but:")), end)
    if actual == end:
        return None
    parts = [lines[expected:actual], lines[actual:end]]
    return "\n".join([*lines[:expected], *(" ".join(line.strip() for line in part) for part in parts)])


def _test_log(log: str, suite: str, test: str) -> str:
    """The part of Maven's output that MUnit printed while one test ran; empty when it is not certain which part."""
    _, header, rest = log.partition(f"=== Running suite: {suite} ")
    own = rest.partition("\n=== Running suite: ")[0] if header else log
    # MUnit cuts a long name so that the line has 80 characters (measured with 3.7.5).
    name = re.escape(test[:63])
    parts = re.findall(
        rf"^\+ Running test: {name} *\+$(.*?)(?=^\+ Running test: |^= Tests run: |\Z)",
        own,
        re.MULTILINE | re.DOTALL,
    )
    return parts[0] if len(parts) == 1 else ""


def _writer_cause(text: str, log: str) -> str:
    """Why an expression failed that selects a value from an XML or CSV payload. When the application handled the
    error, only the log of the test names it."""
    handled = None if WRITER_ERROR.search(text) else LOGGED_WRITER_ERROR.search(log)
    if not handled and not WRITER_ERROR.search(text):
        return ""
    start = (
        f"\nPossible cause: while this test ran, Mule logged an error at {handled['place']}: {handled['error']}. "
        if handled
        else "\nCause: "
    )
    return (
        f"{start}The expression writes a value as XML or CSV that this format cannot hold. An expression without an "
        "output directive uses the media type of its input: then start it with output application/java ---, such as "
        "#[output application/java --- payload.order.id]. When XML or CSV is what you want, XML needs one root "
        "element, and CSV an object or a list of objects."
    )


def _count_cause(text: str, suite: ET.Element | None, test: str | None) -> str:
    """Why a verify-call can count no call although the processor ran: an attribute has another type."""
    counted = NO_CALL.search(text)
    if not counted or suite is None:
        return ""
    names = [
        str(attribute.get("attributeName"))
        for case in suite.iter(f"{MUNIT_NS}test")
        if case.get("name") == test
        for call in case.iter(f"{TOOLS_NS}verify-call")
        if call.get("processor") == counted["processor"] and not _passes_unmatched("verify-call", dict(call.attrib))
        for attribute in call.iter(f"{TOOLS_NS}with-attribute")
        if attribute.get("attributeName") not in TEXT_ATTRIBUTES
    ]
    if not names:
        return ""
    return (
        f"\nPossible cause: the verify-call also compares {', '.join(dict.fromkeys(names))}. MUnit compares the type "
        "too, so a call with the same value in another type is not counted. For example, emailId of the Email "
        "connector needs #[7 as Number {class: 'java.lang.Long'}], and the key and the message of kafka:publish never "
        "match. See references/mocking.md of the mule-munit skill."
    )


def _grouped(findings: list[Finding], log: str | None) -> list[Finding]:
    """One finding for many tests that failed with the same message, and at most MAX_PROBLEMS findings: one broken
    connection can fail every test."""
    groups: dict[str, list[tuple[str, Finding]]] = {}
    for finding in findings:
        match = FAILED_TEST.match(finding.message)
        # The line of the test is part of the text of a failed assertion.
        key = TEST_LOCATION.sub("", match["problem"]) if match else finding.message
        groups.setdefault(key, []).append((match["name"] if match else "", finding))
    found = []
    for group in groups.values():
        if len(group) <= SAME_PROBLEM or not group[0][0]:
            found += [finding for _, finding in group]
            continue
        first, others = group[0][1], [name for name, _ in group[1:]]
        more = f" and {len(others) - MAX_NAMES} more" if len(others) > MAX_NAMES else ""
        first.message += f"\n{len(others)} more tests have the same problem: {', '.join(others[:MAX_NAMES])}{more}."
        found.append(first)
    if len(found) > MAX_PROBLEMS:
        rest = len(found) - MAX_PROBLEMS
        where = f"; {log} has all of them" if log else ""
        found = [
            *found[:MAX_PROBLEMS],
            Finding(CHECK, "error", f"{rest} more problems of failed tests are not shown{where}. Fix these first."),
        ]
    return found


def read_reports(
    project: Path, before: dict[Path, float], properties: dict[str, str], log: str = ""
) -> list[tuple[Finding, bool]]:
    """Return a finding per failed or broken test in this run's MUnit reports, and whether its cause is the machine.
    log: Maven's output, with the property values masked.

    Only a test error can come from the machine (for example a port in use); an assertion failure never does,
    even when its expected or actual value mentions such a message.
    """
    findings = []
    for report in sorted(project.glob(REPORT_GLOB)):
        root = _report_root(report, before)
        if root is None:
            continue
        for case in root.iter("testcase"):
            problem = case.find("failure")
            if problem is None:
                problem = case.find("error")
            if problem is None:
                continue
            text = (problem.text or problem.get("message") or "").replace("&#10;", "\n").replace("&#9;", "\t")
            error = problem.tag == "error"
            suite = _suite_file(case.get("classname", ""))
            file, line = _test_location(project, suite, text)
            kind = "ended with an error" if error else "failed"
            lines = _masked(text, properties).strip().splitlines()
            compared = None if error else _compared_values(lines)
            first = compared or "\n".join(lines[:4])
            if file and line and not TEST_LOCATION.search(text):
                # The location skips known warnings; keep the located problem in the shown text.
                marks = (f"{Path(file).name}:{line}]", f"{Path(file).name}:{line};")
                located = next((entry for entry in lines if any(mark in entry for mark in marks)), None)
                if located and located != lines[0]:
                    # Put the located problem first: Mule can list warnings, such as an HTTP connection without
                    # HTTPS, before the problem that stopped the start.
                    first = "\n".join([located, *(entry for entry in lines[:4] if entry != located)])
            built = not (error and BEAN_ERROR in text)
            causes = [] if built else [entry for entry in text.splitlines() if entry.startswith("Caused by: ")]
            if causes:
                # Mule could not build the test; the outer Spring message names only the bean, the cause is last.
                cause = _masked(causes[-1].removeprefix("Caused by: "), properties)
                first = f"{cause} (the test could not be built: {_cap(first.splitlines()[0], 300)})"
            message = f"Test '{case.get('name')}' in {suite} {kind}: {first}"
            if compared and len(message) > MESSAGE_LIMIT:
                message = _cap(message, MESSAGE_LIMIT - len(CUT_VALUE)) + CUT_VALUE
            environment = error and bool(TEST_ENVIRONMENT.match(text.strip()))
            name = case.get("name", "")
            cause = _count_cause(text, _suite(project, suite), name) + _writer_cause(text, _test_log(log, suite, name))
            findings.append((Finding(CHECK, "error", _cap(message) + cause, file, line), environment))
    return findings


def summary(output: str) -> dict[str, int] | None:
    """Return the MUnit counts of this run, or None when MUnit printed no result."""
    totals = {"tests": 0, "errors": 0, "failures": 0, "skipped": 0, "suites_not_run": 0}
    results = list(SUITE_RESULT.finditer(output))
    not_run = list(SUITE_NOT_RUN.finditer(output))
    if not results and not not_run:
        return None
    for result in results:
        for key in ("tests", "errors", "failures", "skipped"):
            totals[key] += int(result.group(key))
    totals["suites_not_run"] = sum(1 for match in not_run if match.group("error"))
    return totals


def _startup_problems(output: str, *, fallback: bool = False) -> tuple[str, list[str]] | None:
    """Return the exception prefix and the problems of a failed start, from a text or a JSON log line.

    Mule lists every configuration problem in one exception, the first after the exception name and the others
    on the next lines as "[file.xml:N]: text". fallback: also read the plain exception text that log4j prints
    after the log line whatever its layout; only for a run that is known not to have started.
    """
    match = STARTUP_ERROR.search(output)
    lines = [match.group("message").strip(), *output[match.end() :].lstrip("\r\n").splitlines()] if match else None
    if lines is None:
        lines = _json_startup_lines(output)
    if lines is None and fallback:
        # MUnit 3.7.5 logs without the logger name, so its pattern can match other records of the deployer
        # threads; read it only for a run that did not start.
        match = MUNIT37_STARTUP_ERROR.search(output)
        lines = [match.group("message").strip(), *output[match.end() :].lstrip("\r\n").splitlines()] if match else None
        if lines and len(lines) > 1 and PARAM_ERROR.match(lines[0]):
            # This record names the place; the exception line below it names the cause (measured with MUnit
            # 3.7.5 on Mule 4.9.22 for a missing property and for protocol="${...}" with the value http).
            cause = EXCEPTION_LINE.match(lines[1])
            if cause and cause.group("text") not in lines[0]:
                lines[0] = f"{lines[0].rstrip('.:')}: {cause.group('text')}"
    if lines is None and fallback:
        plain = PLAIN_CONFIG_ERROR.search(output)
        if plain:
            lines = [plain.group("message").strip(), *output[plain.end() :].lstrip("\r\n").splitlines()]
    if lines is None and fallback:
        plain = PLAIN_DEPLOYMENT_ERROR.search(output)
        lines = [plain.group("message").strip()] if plain else None
    if not lines:
        return None
    first = lines[0]
    location = CONFIG_LOCATION.search(first)
    if not location:
        return "", [first]
    problems = [first[location.start() :].rstrip(" :")]
    for line in lines[1:]:
        if not CONFIG_PROBLEM.match(line):
            break
        if line.strip().rstrip(" :") not in problems:
            problems.append(line.strip().rstrip(" :"))
    return first[: location.start()], problems


def _container_problem(output: str, offline: bool) -> tuple[Finding, bool] | None:
    """The finding for a test runtime that could not be created or started, and whether the machine is the cause.

    A runtime artifact that Maven could not resolve comes first: MUnit then prints "Cannot create" or "Cannot start"
    (measured offline: 3.4.0 printed the first, 3.7.0 and 3.7.5 the second), and neither means a version conflict.
    """
    match = CONTAINER_ERROR.search(output)
    if not match:
        return None
    missing = NOT_DOWNLOADED.search(output)
    if missing and offline and OFFLINE_MODE in output:
        message = (
            f"MUnit could not {match['step']} the runtime that runs the tests: {missing['artifact']} is not in the "
            "local Maven repository, and the run is offline. Run once without --offline, which needs access to the "
            "Maven repositories; do not change the runtime version in pom.xml for this."
        )
        return Finding(CHECK, "error", message), True
    if missing:
        # Measured online with a runtime version that does not exist (4.9.999, MUnit 3.4.0 and 3.7.5: "Cannot create").
        # No access to the repository that holds the runtime was not measured.
        message = (
            f"MUnit could not {match['step']} the runtime that runs the tests: Maven could not resolve "
            f"{missing['artifact']}. Check that the runtime version in pom.xml exists, and that Maven can reach the "
            "repositories that hold the Mule runtime (settings, mirrors, credentials)."
        )
        return Finding(CHECK, "error", message, "pom.xml"), False
    if match["step"] == "create":
        return Finding(CHECK, "error", CONTAINER_NOT_CREATED, "pom.xml"), False
    message = (
        'MUnit could not start the runtime that runs the tests ("Cannot start embedded container"), so every test '
        "ended with this error; search the Maven output for Caused by."
    )
    return Finding(CHECK, "error", message), False


def _ee_schema_finding(output: str, url: str, module: str) -> Finding:
    kernel = " MUnit ran the Mule Kernel (MULE_CE)." if KERNEL_PRODUCT.search(output) else ""
    only = (
        "Batch is only in the Enterprise Edition (MuleSoft documentation)."
        if module == "batch"
        else "The Mule Kernel could not load it (measured on Mule 4.9.22), and the Enterprise Edition could."
    )
    message = (
        f"The application did not start: Mule could not load the {module} schema {url}. {only}{kernel} MUnit "
        "takes the runtime product from the requiredProduct that the build writes into the packaged "
        "mule-artifact.json: with mule-maven-plugin 4.10.3 it was MULE_EE for an application with an ee: element "
        "such as ee:transform, and MULE otherwise. Set "
        '"requiredProduct": "MULE_EE" in mule-artifact.json, or <runtimeProduct>MULE_EE</runtimeProduct> in the '
        "munit-maven-plugin configuration; when pom.xml already sets runtimeProduct, change it there."
    )
    return Finding(CHECK, "error", _cap(message), "mule-artifact.json")


def _runtime_too_old(output: str, project: Path | None = None) -> Finding | None:
    match = RUNTIME_TOO_OLD.search(output)
    if not match:
        return None
    declared = _min_mule_version(project) if project is not None else None
    if declared is not None and declared != match["wanted"]:
        # Another artifact asks for the newer runtime, not this application's mule-artifact.json.
        return Finding(CHECK, "error", _cap(f"The application did not start: {match.group(0).strip()}"))
    message = (
        f"The application did not start: minMuleVersion {match['wanted']} in mule-artifact.json is higher than the "
        f"runtime {match['runtime']} that MUnit uses. Lower minMuleVersion to {match['runtime']} or below."
    )
    return Finding(CHECK, "error", message, "mule-artifact.json")


def _old_runtime(output: str) -> tuple[Finding, str] | None:
    """The finding and the status for a run without a test on a Mule version before 4.9, which names no cause."""
    match = MUNIT_RUNTIME.search(output)
    runtime = project_files.version_numbers(match["version"]) if match else None
    if match is None or runtime is None or runtime >= OLDEST_MULE:
        return None
    message = f"MUnit ran no test on Mule {match['version']} and named no cause. "
    if runtime < JAVA_17_MULE:
        message += (
            "Mule runs on Java 17 only from 4.6 on (MuleSoft documentation); measured: Mule 4.4.0 with MUnit 3.4.0 on "
            "Java 17 ended like this. "
        )
    message += (
        "These skills are made for Mule 4.9 LTS and later. Tell the user that the tests did not run. Do not change the "
        "Mule version unless the user asks for it."
    )
    return Finding(CHECK, "error", message, "pom.xml"), "environment" if runtime < JAVA_17_MULE else "failed"


def _min_mule_version(project: Path) -> str | None:
    with contextlib.suppress(OSError, ValueError, AttributeError):
        value = json.loads((project / "mule-artifact.json").read_text(encoding="utf-8")).get("minMuleVersion")
        return value if isinstance(value, str) else None
    return None


def _json_startup_lines(output: str) -> list[str] | None:
    """Return the message lines of the deployer's ERROR record when the project logs one JSON object per line.

    The field names are those of the log4j JSON templates (JsonLayout, EcsLayout, GcpLayout, Logstash) and of
    a JSON PatternLayout with "level", "logger" and "message".
    """
    for line in output.splitlines():
        line = line.strip()
        if not (line.startswith("{") and "DefaultMuleApplication" in line):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict):
            continue
        level = next((record[key] for key in ("level", "log.level", "severity") if key in record), "")
        logger = next(
            (record[key] for key in ("logger", "loggerName", "logger_name", "log.logger") if key in record), ""
        )
        message = record.get("message")
        text = message.strip() if isinstance(message, str) else ""
        if str(level).upper() == "ERROR" and DEPLOYER_LOGGER.search(str(logger)) and text:
            return text.splitlines()
    return None


def _startup_findings(
    output: str, project: Path, properties: dict[str, str], *, fallback: bool = False
) -> tuple[list[Finding], bool]:
    """Return the startup failure as findings, one per problem Mule lists, and whether it comes from the test
    environment. A problem Mule lists although it does not stop the start is a warning."""
    # These two read the whole output, so take them only when the run shows that it did not start.
    counts = summary(output)
    stopped = counts is None or counts["suites_not_run"] > 0 or bool(RUN_NOT_STARTED.search(output))
    too_old = _runtime_too_old(output, project) if stopped else None
    if too_old:
        return [too_old], False
    enterprise = EE_SCHEMA.search(output) if stopped else None
    if enterprise:
        return [_ee_schema_finding(output, enterprise["url"], enterprise["module"])], False
    found = _startup_problems(output, fallback=fallback)
    if found is None:
        return [], False
    prefix, problems = found
    if len(problems) > 1:
        real = [problem for problem in problems if problem.split("]: ", 1)[-1] not in KNOWN_WARNINGS]
        warnings = [problem for problem in problems if problem not in real] if real else []
        problems = real + warnings if real else problems
    else:
        warnings = []
    message = prefix + problems[0]
    environment = bool(TEST_ENVIRONMENT.match(message)) and not CONFIG_LOCATION.search(message)
    advice = (
        " This comes from the test environment, not from the application: free the port or give the test a "
        "different one through a property, or provide test TLS material."
        if environment
        else ""
    )
    if SEVERAL_SUITES_EAGER.search(output):
        environment = False
        advice = (
            " MUnit cannot start every flow with more than one suite in one run: select a single suite with --test,"
            " or run without --test so that this script checks the start with one suite."
        )
    if PARSE_FAILED.search(message):
        schema = _schema_findings(output, project, properties)
        if schema:
            return schema, False
    findings = []
    for index, problem in enumerate(problems):
        location = CONFIG_LOCATION.search(problem)
        file = (_source_file(project, location.group("file")) or location.group("file")) if location else None
        line = int(location.group("line")) if location else None
        if problem in warnings:
            text = f"Mule listed this warning with the startup error; it does not stop the start: {problem}"
            findings.append(Finding(CHECK, "warning", _cap(_masked(text, properties)), file, line))
        else:
            text = f"The application did not start: {_masked(prefix + problem, properties).rstrip('.')}."
            findings.append(Finding(CHECK, "error", _cap(text + (advice if index == 0 else "")), file, line))
    return findings, environment


def _schema_findings(
    output: str, project: Path, properties: dict[str, str], *, left_out: bool = False
) -> list[Finding]:
    """One finding per schema error, read from the SAX lines whatever the log layout is.

    left_out: other suites ran, so only the suite that breaks its schema did not.
    """
    return [
        Finding(
            CHECK,
            "error",
            _cap(
                f"{name} breaks its schema, so its tests did not run: {_masked(error, properties)}"
                if left_out
                else f"The application did not start: {name} breaks its schema: {_masked(error, properties)}"
            ),
            _source_file(project, name),
            row,
            column,
        )
        for name, row, column, error in _schema_errors(output)
    ]


def _schema_errors(output: str) -> list[tuple[str, int, int, str]]:
    """Each schema error with its file, once: the SAX lines right after Mule names the file that failed."""
    current = None
    found: dict[tuple[str, int, int, str], None] = {}
    for line in output.splitlines():
        parse = PARSE_FAILED.search(line)
        error = SCHEMA_ERROR.search(line)
        if parse:
            current = parse.group("file")
        elif error and current:
            found[(current, int(error.group("line")), int(error.group("column")), error.group("message"))] = None
        elif line.strip() != "Full list:":
            current = None  # the list of that file ended
    return list(found)


def _not_well_formed(output: str, project: Path) -> Finding | None:
    """The file that is not well-formed XML, with its line, when MUnit stopped on one."""
    match = NOT_WELL_FORMED.search(output)
    if not match:
        return None
    path = Path(match.group("path"))
    try:
        file: str | None = path.resolve().relative_to(project.resolve()).as_posix()
    except ValueError:
        file = _source_file(project, path.name)
    message = f"{file or path.name} is not well-formed XML: {match.group('message').strip()}"
    return Finding(CHECK, "error", _cap(message), file, int(match.group("line")), int(match.group("column")))


def _source_file(project: Path, name: str) -> str | None:
    """The configuration or suite file of that name, when exactly one exists."""
    if Path(name).is_absolute():
        try:
            return Path(name).resolve().relative_to(project.resolve()).as_posix() if Path(name).is_file() else None
        except ValueError:
            return None  # a file outside the project
    roots = (project / "src" / "main" / "mule", project / "src" / "test" / "munit")
    folders = [folder for folder in roots if folder.is_dir()]
    exact = [folder / name for folder in folders if (folder / name).is_file()]
    matches = exact or [path for folder in folders for path in folder.rglob(Path(name).name)]
    return matches[0].relative_to(project).as_posix() if len(matches) == 1 else None


def _masked(text: str, properties: dict[str, str]) -> str:
    """Hide property values: always as -Dkey=value, elsewhere when 4 or more characters long."""
    # Longer values first, so that a shorter value cannot cut a longer one and leave part of it visible.
    for key, value in sorted(properties.items(), key=lambda item: len(item[1]), reverse=True):
        text = text.replace(f"-D{key}={value}", f"-D{key}={MASK}")
        if len(value) >= MASK_MIN_LENGTH:  # masking a short value such as "1" would garble the message
            text = text.replace(value, MASK)
    return text


def active_suites(project: Path) -> list[Path]:
    """Suites that are not ignored and have a test that is not ignored, in path order; unreadable files are skipped."""
    tests = project / "src" / "test" / "munit"
    found = []
    for path in sorted(tests.rglob("*.xml")) if tests.is_dir() else []:
        try:
            root = ET.parse(path).getroot()  # noqa: S314  # a test suite of this project
        except project_files.XML_ERRORS:
            continue
        if any(config.get("ignore") == "true" for config in root.iter(f"{MUNIT_NS}config")):
            continue  # the whole suite is switched off
        if any(test.get("ignore") != "true" for test in root.iter(f"{MUNIT_NS}test")):
            found.append(path)
    return found


CAN_FAIL_ONLY = {"assert", "assert-equals", "assert-that", "verify-call"}  # MUnit tools that do nothing else


def _dead_in_suite(path: Path) -> list[tuple[str, int, str]]:
    """(test name, line, "validation" or "assertion") for what never counts in a test with expectedErrorType: its
    munit:validation, and assertions at the end of munit:execution."""
    munit = MUNIT_NS.strip("{}")
    tools = TOOLS_NS.strip("{}")
    depth = 0
    current: tuple[str, int] | None = None  # name and depth of a test with expectedErrorType
    in_execution = calls = False  # calls: the execution started something of the application
    last: int | None = None  # line of the first assertion after which nothing else runs
    found: list[tuple[str, int, str]] = []
    parser = xml.parsers.expat.ParserCreate(namespace_separator=" ")

    def start(name: str, attrs: dict[str, str]) -> None:
        nonlocal depth, current, in_execution, calls, last
        if name == f"{munit} config" and attrs.get("ignore") == "true":
            found.append(("", -1, ""))  # the whole suite is switched off; dropped below
        if name == f"{munit} test":
            expected = attrs.get("expectedErrorType", "").strip()
            current = (attrs.get("name", "?"), depth) if expected and attrs.get("ignore") != "true" else None
        elif name == f"{munit} validation" and current and depth == current[1] + 1:
            found.append((current[0], parser.CurrentLineNumber, "validation"))
        elif name == f"{munit} execution" and current and depth == current[1] + 1:
            in_execution, calls, last = True, False, None
        elif in_execution and current and depth == current[1] + 2:
            space, _, local = name.rpartition(" ")
            if space == tools and local in CAN_FAIL_ONLY:
                last = last or parser.CurrentLineNumber
            elif local != "logger":
                last = None
                calls = calls or space not in (tools, munit)
        depth += 1

    def end(name: str) -> None:
        nonlocal depth, current, in_execution
        depth -= 1
        if in_execution and current and name == f"{munit} execution":
            in_execution = False
            if calls and last:
                found.append((current[0], last, "assertion"))
        if current and depth == current[1]:
            current = None

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        with path.open("rb") as handle:
            parser.ParseFile(handle)
    except project_files.XML_ERRORS:
        return []  # MUnit itself reports a suite that cannot be parsed
    return [] if ("", -1, "") in found else found


def dead_validations(project: Path) -> list[Finding]:
    """Checks that never count in a test with expectedErrorType: the test ends at the error, so they do not run. When
    no error came before them, the test fails without them, and with the type ANY the error of a failed assertion lets
    the test pass (measured with MUnit 3.7.5)."""
    tests_dir = project / "src" / "test" / "munit"
    what = {
        "validation": "so its munit:validation never runs: the test ends at the error",
        "assertion": "so the assertion after the call checks nothing: the test ends at the error, before the assertion",
    }
    return [
        Finding(
            CHECK,
            "warning",
            f"Test '{name}' sets expectedErrorType, {what[kind]}. To check what the error handler produced, catch the "
            "error inside the test instead.",
            path.relative_to(project).as_posix(),
            line,
        )
        for path in (sorted(tests_dir.rglob("*.xml")) if tests_dir.is_dir() else [])
        for name, line, kind in _dead_in_suite(path)
    ]


@contextlib.contextmanager
def _only_run(project: Path) -> Iterator[None]:
    """Hold a lock while Maven runs. The system frees it when this process ends, however it ends."""
    path = project / "target" / "munit-run.lock"
    try:
        path.parent.mkdir(exist_ok=True)
        handle = path.open("a+b")
    except OSError:  # Maven cannot write there either, and says so
        yield
        return
    with handle:
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            raise MavenEnvironmentError(
                "Another munit_run.py is running in this project, and two runs would mix their reports. Wait until it "
                "ends, then run the command again."
            ) from None
        except OSError:
            pass  # a file system without locks
        yield


def run_tests(
    project: Path,
    maven: list[str],
    *,
    offline: bool,
    check_all_flows: bool,
    test: str | None = None,
    properties: dict[str, str] | None = None,
    timeout: int = TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run MUnit and return the result as a JSON-ready dictionary.

    MUnit cannot start every flow when more than one suite runs. So with check_all_flows, no test selection
    and two or more active suites, a first run starts every flow with one suite only; when the application
    starts, a second, normal run of all suites gives the test results and the coverage.
    """
    properties = properties or {}
    reserved = sorted(RESERVED_PROPERTIES & set(properties))
    if reserved:
        raise ValueError(f"these properties are set by this script and cannot be passed: {', '.join(reserved)}")
    version = maven_version(maven, project, timeout, from_option=True)
    suites = active_suites(project) if check_all_flows and test is None else []
    if len(suites) < 2:
        result, _ = _run_once(project, maven, version, offline, check_all_flows, test, properties, timeout)
        return _with_warnings(result, project)
    # munit.test is a Java regular expression that must match the whole suite path relative to src/test/munit
    # (measured with MUnit 3.4.0: a bare file name does not find a suite in a subfolder); \Q...\E quotes it.
    first = suites[0]
    pattern = "\\Q" + first.relative_to(project / "src" / "test" / "munit").as_posix() + "\\E"
    probe, started = _run_once(project, maven, version, offline, True, pattern, properties, timeout)
    startup_check = {"suite": first.relative_to(project).as_posix(), "started": started}
    if not started:
        probe["startup_check"] = startup_check
        return _with_warnings(probe, project)
    result, _ = _run_once(project, maven, version, offline, False, None, properties, timeout)
    result["check_all_flows"] = True
    result["startup_check"] = startup_check
    return _with_warnings(result, project)


# munit-tools elements that check something: an assertion, a call count, a fail. A spy only checks with one of them
# inside.
CHECKING_TOOLS = (
    "assert-that",
    "assert-equals",
    "assert-expression",
    "assert",
    "verify-call",
    "fail",
    "run-custom",
)
EXPECTED_ERROR = ("expectedErrorType", "expectedException", "expectedErrorDescription")


FLOW_REF = "http://www.mulesoft.org/schema/mule/core flow-ref"


def _always_equal(element: str, attrs: dict[str, str]) -> bool:
    """An assert-equals of a value with itself, such as #[1] and #[1], or #[payload] twice. A function call can give
    another value each time."""
    actual, expected = (fixed_text(attrs.get(name, "")).strip() for name in ("actual", "expected"))
    return element == "assert-equals" and bool(actual) and actual == expected and "(" not in actual


def _checking_flows(project: Path) -> set[str]:
    """The flows of the test files that check something, also through another one: a test can call them."""
    tools = TOOLS_NS
    core = "{" + FLOW_REF.split()[0] + "}"
    calls: dict[str, set[str]] = {}
    checking: set[str] = set()
    folder = project / "src" / "test"
    for path in sorted(folder.rglob("*.xml")) if folder.is_dir() else []:
        try:
            root = ET.parse(path).getroot()  # noqa: S314  # a test file of this project
        except project_files.XML_ERRORS:
            continue
        for flow in root:
            if flow.tag not in (core + "flow", core + "sub-flow"):
                continue
            name = flow.get("name", "")
            calls.setdefault(name, set()).update(ref.get("name", "") for ref in flow.iter(core + "flow-ref"))
            if any(
                element.tag == tools + tool and not _always_equal(tool, dict(element.attrib))
                for tool in CHECKING_TOOLS
                for element in flow.iter(tools + tool)
            ):
                checking.add(name)
    while more := {name for name, called in calls.items() if name not in checking and called & checking}:
        checking |= more
    return checking


def _weak_tests_in_suite(path: Path, checking_flows: set[str]) -> list[tuple[str, str, int]]:
    """(problem, test name, line) for each test that is switched off ("ignored") or checks nothing ("empty", or "weak"
    when it holds an assertion that cannot fail or a spy without one), or
    ("suite", "", line) once when the whole suite is switched off. A flow-ref in munit:validation or in a spy counts
    as a check: it usually calls shared assertions. Elsewhere it counts when the flow is one of checking_flows."""
    munit, tools = MUNIT_NS.strip("{}"), TOOLS_NS.strip("{}")
    found: list[tuple[str, str, int]] = []
    # The open test: [name, line, depth, checks, ignored, number of open munit:validation and spy elements, holds a spy
    # or an assertion that cannot fail]
    current: list[Any] = []
    depth = 0
    parser = xml.parsers.expat.ParserCreate(namespace_separator=" ")

    def start(name: str, attrs: dict[str, str]) -> None:
        nonlocal depth
        depth += 1
        if name == f"{munit} config" and attrs.get("ignore") == "true":
            found.append(("suite", "", parser.CurrentLineNumber))
        if name == f"{munit} test":
            line = parser.CurrentLineNumber
            if attrs.get("ignore") == "true":
                found.append(("ignored", attrs.get("name", "?"), line))
            checks = any(attrs.get(key, "").strip() for key in EXPECTED_ERROR)
            current[:] = [attrs.get("name", "?"), line, depth, checks, attrs.get("ignore") == "true", 0, False]
        elif current and name.startswith(tools + " ") and name.rpartition(" ")[2] in CHECKING_TOOLS:
            same = _always_equal(name.rpartition(" ")[2], attrs)
            current[3], current[6] = current[3] or not same, current[6] or same
        elif current and name in (f"{munit} validation", f"{tools} spy"):
            current[5] += 1
            current[6] = current[6] or name.endswith(" spy")
        elif current and name == FLOW_REF:
            called = attrs.get("name", "")
            dynamic = "#[" in called or "${" in called
            current[3] = current[3] or bool(current[5] or called in checking_flows or (dynamic and checking_flows))

    def end(name: str) -> None:
        nonlocal depth
        if current and name in (f"{munit} validation", f"{tools} spy"):
            current[5] -= 1
        if current and depth == current[2] and name == f"{munit} test":
            test, line, _, checks, ignored, _, weak = current
            if not checks and not ignored:
                found.append(("weak" if weak else "empty", test, line))
            current.clear()
        depth -= 1

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        with path.open("rb") as handle:
            parser.ParseFile(handle)
    except project_files.XML_ERRORS:
        return []
    suite = [entry for entry in found if entry[0] == "suite"]
    return suite or found  # a switched-off suite: one warning for the suite, none for its tests


def weak_tests(project: Path) -> list[Finding]:
    """Tests that are switched off, and tests with nothing that can fail."""
    tests_dir = project / "src" / "test" / "munit"
    findings = []
    checking_flows = _checking_flows(project)
    for path in sorted(tests_dir.rglob("*.xml")) if tests_dir.is_dir() else []:
        for problem, test, line in _weak_tests_in_suite(path, checking_flows):
            if problem == "suite":
                message = (
                    'The suite is switched off with ignore="true" on munit:config, so none of its tests run. Fix the '
                    "tests or the flows instead (team rule TST-01 by default)."
                )
            elif problem == "ignored":
                message = (
                    f"Test '{test}' is switched off with ignore=\"true\", so it never runs and hides whatever it "
                    "would find. Fix the test or the flow instead (team rule TST-01 by default)."
                )
            else:
                missing = (
                    "no assertion, verify-call, spy or expected error"
                    if problem == "empty"
                    else "no check that can fail (a spy without an assertion inside, and an assert-equals of a value "
                    "with itself, check nothing)"
                )
                message = (
                    f"Test '{test}' checks nothing: it has {missing}, so it "
                    "passes whenever the flow ends without an error. Assert the result the test is about."
                )
            findings.append(Finding(CHECK, "warning", message, path.relative_to(project).as_posix(), line))
    return findings


def _matchers_in_suite(path: Path) -> list[tuple[str, str, dict[str, str], int]]:
    """(element, processor, attributes to match, line) for each mock-when, spy and verify-call that can pass without a
    matching call: a verify-call only with times="0", atLeast="0" or atMost. Tests and suites that are switched off
    and matchers with an expression value are left out."""
    tools = TOOLS_NS.strip("{}")
    munit = MUNIT_NS.strip("{}")
    found: list[tuple[str, str, dict[str, str], int]] = []
    open_matchers: list[list[Any]] = []  # [element, processor, attributes, line, usable]
    ignored = 0  # depth of an ignored test, 0 when none is open
    off = False  # the suite's munit:config is switched off
    depth = 0
    parser = xml.parsers.expat.ParserCreate(namespace_separator=" ")

    def start(name: str, attrs: dict[str, str]) -> None:
        nonlocal depth, ignored, off
        depth += 1
        if name == f"{munit} config" and attrs.get("ignore") == "true":
            off = True  # the whole suite is switched off
        if name == f"{munit} test" and attrs.get("ignore") == "true" and not ignored:
            ignored = depth
        local = name.rpartition(" ")[2]
        if name.startswith(tools + " ") and local in MATCHERS and "processor" in attrs:
            open_matchers.append(
                [
                    local,
                    attrs["processor"],
                    {},
                    parser.CurrentLineNumber,
                    _passes_unmatched(local, attrs) and not ignored,
                ]
            )
        elif name == f"{tools} with-attribute" and open_matchers:
            key, value = attrs.get("attributeName", ""), fixed_text(attrs.get("whereValue", "#[]"))
            if not key or "#[" in value or "${" in value or ":" in key.replace("doc:", "", 1):
                open_matchers[-1][4] = False  # an expression, a placeholder or another namespace: not compared here
            else:
                open_matchers[-1][2][key] = value

    def end(name: str) -> None:
        nonlocal depth, ignored
        if name.startswith(tools + " ") and name.rpartition(" ")[2] in MATCHERS and open_matchers:
            element, processor, attributes, line, usable = open_matchers.pop()
            if usable and attributes:
                found.append((element, processor, attributes, line))
        if depth == ignored:
            ignored = 0
        depth -= 1

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        with path.open("rb") as handle:
            parser.ParseFile(handle)
    except project_files.XML_ERRORS:
        return []
    return [] if off else found


def _passes_unmatched(element: str, attrs: dict[str, str]) -> bool:
    """A mock-when or spy that matches nothing does nothing; a verify-call then counts no call and passes only when
    its count allows zero: times="0", atLeast="0", or only atMost."""
    if element != "verify-call":
        return True
    if "times" in attrs:
        return attrs["times"].strip() == "0"
    if "atLeast" in attrs:
        return attrs["atLeast"].strip() == "0"
    return "atMost" in attrs


def stale_matchers(project: Path) -> list[Finding]:
    """A mock-when, spy or verify-call whose attributes match no processor of its type: MUnit ignores it without an
    error (measured with MUnit 3.7.5 on Mule 4.9.22), so the test does not check what it seems to."""
    tests_dir = project / "src" / "test" / "munit"
    suites = sorted(tests_dir.rglob("*.xml")) if tests_dir.is_dir() else []
    matchers = [(path, matcher) for path in suites for matcher in _matchers_in_suite(path)]
    if not matchers:
        return []
    elements, unreadable = mule_lint.application_elements(project)
    by_name: dict[str, list[dict[str, str]]] = {}
    for local, attributes in elements:
        by_name.setdefault(local, []).append(attributes)
    other = (
        f" It can still match a processor of an imported file that could not be read ({', '.join(unreadable[:3])})."
        if unreadable
        else ""
    )
    findings = []
    for path, (element, processor, attributes, line) in matchers:
        local = processor.rpartition(":")[2]
        if unreadable and local in ("flow-ref", "flow", "sub-flow"):
            continue  # an imported file that could not be read can define the flow
        if any(mule_lint.may_match(candidate, attributes) for candidate in by_name.get(local, [])):
            continue
        shown = ", ".join(f'{k}="{v}"' for k, v in attributes.items())
        effect = {
            "mock-when": "the real processor runs instead of the mock",
            "spy": "its processors never run",
            "verify-call": "it counts no call and passes without checking anything",
        }[element]
        findings.append(
            Finding(
                CHECK,
                "warning",
                f"munit-tools:{element} for {processor} with {shown} matches no {local} of the application, so "
                f"{effect} (measured with MUnit 3.7.5: such a matcher is ignored without an error). Every attribute "
                f"must match; check a renamed processor or a changed doc:id.{other}",
                path.relative_to(project).as_posix(),
                line,
            )
        )
    return findings


def mock_and_event_problems(project: Path) -> list[Finding]:
    """The rules event-before-spy, mock-target, mock-scope and test-variable of mule_lint.py: they explain a null value
    in a failed test, or a test that calls something else than it says."""
    elements, _ = mule_lint.application_elements(project)
    found = mule_lint.check_mocks_and_events(project, elements)
    mule_lint.point_to_references(found)
    return [Finding(CHECK, f.severity, f.message, f.file, f.line) for f in found]


def _with_warnings(result: dict[str, Any], project: Path) -> dict[str, Any]:
    """Add the static warnings about the suites; they do not change the status."""
    found = dead_validations(project) + stale_matchers(project) + mock_and_event_problems(project)
    found += weak_tests(project)
    result["findings"] += [asdict(finding) for finding in found]
    return result


LOG_FILE = "target/munit-run.log"
BEAN_ERROR = "org.springframework.beans.factory.BeanCreationException"


def start_problem(output: str, project: Path, properties: dict[str, str], *, offline: bool) -> tuple[list[str], bool]:
    """Why the runtime or the application did not start, for dw_run.py: the messages, and whether the machine is the
    cause. No message when Maven's output names no reason."""
    container = _container_problem(output, offline)
    if container:
        return [container[0].message], container[1]
    findings, environment = _startup_findings(output, project, properties, fallback=bool(GOAL_RAN.search(output)))
    return [_masked(f.message, properties) for f in findings if f.severity == "error"], environment


def _write_log(project: Path, masked: str, name: str = LOG_FILE) -> str | None:
    """Keep Maven's masked output in the build folder, so the application's log lines can be searched. Maven can stop
    before it makes that folder, for example at an error in pom.xml."""
    try:
        (project / name).parent.mkdir(exist_ok=True)
        (project / name).write_text(masked, encoding="utf-8")
    except OSError:
        return None
    return name


def _run_once(
    project: Path,
    maven: list[str],
    version: str | None,
    offline: bool,
    check_all_flows: bool,
    test: str | None,
    properties: dict[str, str],
    timeout: int,
) -> tuple[dict[str, Any], bool]:
    """Run Maven once; return the result and whether the application started."""
    options = [*(["-o"] if offline else []), *FORCED_PROPERTIES, *NO_SKIP, *([EAGER] if check_all_flows else [])]
    options += [f"-Dmunit.test={test}"] if test else []
    command = [*maven, "-B", *options, *(f"-D{key}={value}" for key, value in properties.items()), "test"]
    shown = [*maven, "-B", *options, *(f"-D{key}={MASK}" for key in properties), "test"]
    before = _report_times(project)
    before_coverage = _report_times(project, COVERAGE_DATA_GLOB)
    try:
        completed = _run(command, project, timeout)
    except MavenEnvironmentError as err:
        stopped = MavenEnvironmentError(_masked(str(err), properties))
        if err.output:
            stopped.log = _write_log(project, _masked(err.output, properties))
        raise stopped from err
    # Read the structure from Maven's own text: a value such as "test" would break its markers once masked.
    # Every message is masked before it is cut, so that a cut never keeps part of a value.
    output = completed.stdout + completed.stderr
    masked = _masked(output, properties)
    log = _write_log(project, masked)
    counts = summary(output) if GOAL_RAN.search(output) else None
    findings: list[Finding] = []
    status = "failed"
    startup, startup_environment = _startup_findings(output, project, properties)
    # The plain exception text, read only for a run that is known not to have started.
    fallback = ([], False) if startup else _startup_findings(output, project, properties, fallback=True)
    not_started = bool(startup) or bool(RUN_NOT_STARTED.search(output))
    if counts is None:
        located = parse_output(output, project)
        texts = parse_output(masked, project)
        if len(texts) == len(located):
            for finding, text in zip(located, texts):
                finding.message = text.message
        else:
            located = texts
        broken = _not_well_formed(output, project)
        if broken:
            findings = [broken]
        elif startup:
            # Some startup failures, such as a missing secure properties key, print no suite summary.
            findings = startup
            status = "environment" if startup_environment else "failed"
        elif _schema_findings(output, project, properties):
            # A log layout that STARTUP_ERROR does not know: the schema errors themselves still name the file.
            findings = _schema_findings(output, project, properties)
        elif [finding for finding in located if finding.severity == "error"]:
            findings = [Finding(CHECK, f.severity, f.message, f.file, f.line, f.column) for f in located]
        elif NO_SUITES.search(output):
            message = (
                f"MUnit found no suite for --test {test}. --test takes the suite's path below src/test/munit, such "
                "as api/orders-suite.xml: a bare file name did not find a suite in a subfolder (MUnit 3.4.0 and "
                "3.7.5), or no suite has this name."
                if test and not test.startswith("\\Q")
                else "MUnit found no test suite in src/test/munit, so nothing was checked."
            )
            findings = [Finding(CHECK, "error", message)]
        elif completed.returncode != 0 and GOAL_RAN.search(output) and fallback[0]:
            findings, startup_environment = fallback
            status = "environment" if startup_environment else "failed"
            not_started = True
        elif not test and NO_TESTS.search(output) and (old := _old_runtime(output)):
            findings, status = [old[0]], old[1]
        elif completed.returncode != 0:
            kind, _ = classify_failure(output, version)
            status = "environment" if kind == "environment" else "failed"
            findings = [
                Finding(CHECK, f.severity, f.message, f.file, f.line)
                for f in classify_failure(masked, version, project)[1]
            ]
        else:
            skipped = SKIPPED.search(output)
            reason = (
                skipped.group(0) if skipped else "the MUnit plugin did not run; check munit-maven-plugin in pom.xml"
            )
            status = "environment"
            findings = [Finding(CHECK, "error", f"No MUnit test ran, so nothing was checked: {reason}.")]
    else:
        reported = read_reports(project, before, properties, masked)
        findings = _grouped([finding for finding, _ in reported], log)
        container = _container_problem(output, offline)
        ran = counts["tests"] - counts["skipped"]
        if container and ran > 0 and not counts["failures"] and counts["errors"] == ran:
            # Every suite repeats the same error; one finding names the cause.
            findings = [container[0]]
            status = "environment" if container[1] else "failed"
            not_started = True
        elif counts["suites_not_run"] or RUN_NOT_STARTED.search(output):
            if not startup:
                startup, startup_environment = fallback
            if startup:
                # A test error for the failed deployment repeats the cause, often at a wrong location.
                findings = [finding for finding in findings if not DEPLOYMENT_TEST_ERROR.search(finding.message)]
            else:
                startup = [Finding(CHECK, "error", NOT_STARTED_UNKNOWN)]
            findings = startup + findings
            status = "environment" if startup_environment else "failed"
        elif (
            reported
            and all(environment for _, environment in reported)
            and not counts["failures"]
            and len(reported) >= counts["errors"]
        ):
            # Every problem is a test error caused by the machine, such as a listener on a port already in use.
            status = "environment"
        if not findings:
            # No reports (or reports switched off): name the failed tests from the console.
            findings = [
                Finding(CHECK, "error", f"Test '{name}' failed; see the MUnit output for details.")
                for name in TEST_FAILED.findall(output)
            ]
        if not findings and (counts["errors"] or counts["failures"]):
            problems = counts["errors"] + counts["failures"]
            findings = [Finding(CHECK, "error", f"{problems} tests failed; see the MUnit output for details.")]
        executed = counts["tests"] - counts["skipped"]
        clean = executed > 0 and not counts["errors"] and not counts["failures"]
        if completed.returncode == 0 and clean and not counts["suites_not_run"]:
            status = "passed"
        elif completed.returncode != 0 and clean and not counts["suites_not_run"] and not findings:
            below = [match.group("message").strip() for match in COVERAGE_BELOW.finditer(output)]
            if below:
                subset = " Only the tests selected with --test ran, which lowers coverage." if test else ""
                message = (
                    f"All {executed} tests passed, but the project fails the build on coverage: "
                    f'{"; ".join(below)}.{subset} See "coverage" for details, and references/coverage.md of the '
                    "mule-munit skill for what counts."
                )
                findings = [Finding(CHECK, "error", message)]
            else:
                kind, _ = classify_failure(output, version)
                status = "environment" if kind == "environment" else "failed"
                failure = classify_failure(masked, version, project)[1]
                findings = [Finding(CHECK, f.severity, f.message, f.file, f.line) for f in failure]
        elif executed <= 0 and not findings:
            hint = (
                " The part after # must be the exact test name: a pattern there ran no test with MUnit 3.4.0 and "
                "3.7.5, although the MUnit documentation says it accepts regular expressions."
                if test and "#" in test
                else ""
            )
            # A suite that breaks its schema also ends with zero tests; name the error when Mule printed one.
            findings = _schema_findings(output, project, properties) or [
                Finding(CHECK, "error", "MUnit ran no test (none found or all ignored), so nothing was checked." + hint)
            ]
    if counts is not None:
        # A suite that breaks its schema is left out while the other suites run, so its tests just vanish
        # from the counts. Report each schema error, whatever else the run says.
        known = {(f.file, f.line, f.column) for f in findings}
        # MUnit 3.7.5 counts one test error per suite when the application did not start, so tests "ran".
        left_out = counts["tests"] - counts["skipped"] > 0 and not RUN_NOT_STARTED.search(output)
        missing = [
            f
            for f in _schema_findings(output, project, properties, left_out=left_out)
            if (f.file, f.line, f.column) not in known
        ]
        if missing:
            findings = missing + findings
            status = "failed"
    if COVERAGE_SKIPPED.search(output):
        findings.append(Finding(CHECK, "warning", COVERAGE_SKIPPED_MESSAGE, "mule-artifact.json"))
    for finding in findings:
        finding.message = _masked(finding.message, properties)
    result = {
        "check": CHECK,
        "status": status,
        "check_all_flows": check_all_flows,
        "tests": None if counts is None else {k: v for k, v in counts.items() if k != "suites_not_run"},
        "coverage": None if counts is None else coverage(output, project, before_coverage, test),
        "maven": {"command": " ".join(shown), "version": version, "exit_code": completed.returncode},
        "log": log,
        "findings": [asdict(finding) for finding in findings],
    }
    # Started means proven: at least one test ran in an application that did not report a failed start.
    if counts is None:
        return result, False
    ran = counts["tests"] - counts["skipped"] > 0
    return result, ran and not not_started and not counts["suites_not_run"]


EXIT_CODES = {"passed": 0, "failed": 1, "environment": 3}


def _property(text: str) -> tuple[str, str]:
    key, separator, value = text.partition("=")
    if not separator or not re.fullmatch(r"[\w.-]+", key):
        # Never repeat the argument: its value can be a secret.
        raise argparse.ArgumentTypeError("expected KEY=VALUE, with a key of letters, digits, '.', '_' or '-'")
    if key in RESERVED_PROPERTIES:
        raise argparse.ArgumentTypeError(f"{key} is set by this script; use its own option instead")
    return key, value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the MUnit tests of a Mule 4 application.")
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
    parser.add_argument("--check-all-flows", action="store_true", help="initialise every flow, not only tested ones")
    parser.add_argument("--test", help="run only matching suites, or one test after # (munit.test)")
    parser.add_argument("--property", action="append", type=_property, default=[], metavar="KEY=VALUE")
    args = parser.parse_args(argv)
    project: Path = args.project.resolve()
    if not (project / "pom.xml").is_file():
        parser.error(f"--project: no pom.xml in {project}")
    try:
        with _only_run(project):
            result = run_tests(
                project,
                select_maven(project, args.maven),
                offline=args.offline,
                check_all_flows=args.check_all_flows,
                test=args.test,
                properties=dict(args.property),
                timeout=args.timeout,
            )
    except MavenEnvironmentError as err:
        result = {
            "check": CHECK,
            "status": "environment",
            "check_all_flows": args.check_all_flows,
            "tests": None,
            "coverage": None,
            "maven": None,
            "log": err.log,
            "findings": [asdict(Finding(CHECK, "error", _cap(str(err))))],
        }
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return EXIT_CODES[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
