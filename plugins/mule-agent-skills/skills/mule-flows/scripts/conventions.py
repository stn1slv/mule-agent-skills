"""Print the effective MuleSoft conventions for a project as JSON.

Usage:
    python3 conventions.py [--project DIR]

The default profile sits next to this script in ../assets/conventions-default.yaml.
A mule-conventions.yaml file in the project root extends or replaces it. When the
project root has none, the file in its parent folder counts, so one file can serve
all applications of a folder that holds several; the search goes no higher. The
output names the file used and the settings and rules that came from it, because
the team file wins over patterns found in the project, and those win over the
default profile. Some of these patterns are read here, for the settings that the
team file does not set. "detected" names each one with its evidence:

- deployment.target: the deployment section of the mule-maven-plugin in pom.xml,
  or in another POM file of the project, such as a deployment POM of a CI pipeline;
- structure.global-config-file: the file with most connector configurations;
- logging.component: what most log lines of the flows go through, when that is not
  the core logger;
- testing.suite-suffix and testing.processor-match: what most suites and mocks use.

Every section of the team file may have guides: a list of documents of the team,
as paths below the folder of the team file. "guides" gives their full paths, and
"warnings" names each one that is missing. It also names a file mule-conventions.yml,
which is not read, and a rule whose id differs from one of the default profile only in
its zeros (ERR-1 and ERR-01), or that is switched off without a text and does not exist.
When a guide lies outside the project, an agent may not be allowed to open it:
"guides_note" then says what to do.

Exit codes: 0 success, 2 usage error (including a missing project directory),
3 invalid conventions file.
"""

from __future__ import annotations

import os  # isort: skip
import sys  # isort: skip

# python3 -I or -P leaves the script's own folder off sys.path, and the scripts import each other from it.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _python_check  # noqa: F401  # isort: skip  # before the other imports: a clear message on Python < 3.9

import argparse
import collections
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path, PureWindowsPath
from typing import Any, Callable

import mini_yaml

TEAM_FILE = "mule-conventions.yaml"
WRONG_TEAM_FILE = "mule-conventions.yml"
# The deployment sections of the mule-maven-plugin and the deployment.target each one means.
DEPLOYMENT_SECTIONS = {
    "cloudHubDeployment": "cloudhub",
    "cloudhub2Deployment": "cloudhub2",
    "runtimeFabricDeployment": "runtime-fabric",
    "armDeployment": "hybrid",
    "standaloneDeployment": "standalone",
}
TARGETS = tuple(DEPLOYMENT_SECTIONS.values())
# Folders that hold build output or copies, not the project's own POM files.
NOT_PROJECT_FOLDERS = {"target", ".git", "node_modules", ".mule", ".tooling-project", "bin"}
DEFAULT_FILE = Path(__file__).resolve().parent.parent / "assets" / "conventions-default.yaml"
SUITE_DIR = "src/test/munit"
CORE = "{http://www.mulesoft.org/schema/mule/core}"
MUNIT_TEST = "{http://www.mulesoft.org/schema/mule/munit}test"
# The end of a suite's file name, with every word that says "test": orders-test-suite.xml ends in -test-suite.xml.
SUITE_SUFFIX = re.compile(r"(?:[-_.](?:munit|tests?|suite))+\.xml$")
# The words of a flow name in kebab, snake or camel case: catalog and login do not hold the word log.
NAME_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
LOG_WORDS = {"log", "logs", "logger", "logging"}
GUIDE_TYPES = (".md", ".txt", ".adoc", ".rst")
SEVERITIES = ("must", "should", "may", "off")
RULE_ID = re.compile(r"[A-Z][A-Z0-9]*-[A-Za-z0-9-]+")
ERROR_NAMESPACE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")


class ConventionsError(Exception):
    """Raised when a conventions file is missing, unreadable or invalid."""


def _text(value: mini_yaml.Node, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise ConventionsError(f"{where}: expected a non-empty text value")
    return value


def _integer(value: mini_yaml.Node, where: str) -> int:
    text = _text(value, where)
    # The digit limit also keeps int() below the conversion limit of newer Python versions.
    if not re.fullmatch(r"-?[0-9]{1,9}", text):
        raise ConventionsError(f"{where}: expected a whole number of at most 9 digits, got '{text[:20]}'")
    return int(text)


def _within(low: int, high: int | None = None) -> Callable[[mini_yaml.Node, str], int]:
    def convert(value: mini_yaml.Node, where: str) -> int:
        number = _integer(value, where)
        if number < low or (high is not None and number > high):
            limits = f"of {low} or more" if high is None else f"from {low} to {high}"
            raise ConventionsError(f"{where}: expected a number {limits}, got {number}")
        return number

    return convert


def _boolean(value: mini_yaml.Node, where: str) -> bool:
    text = _text(value, where)
    if text not in ("true", "false"):
        raise ConventionsError(f"{where}: expected true or false, got '{text}'")
    return text == "true"


def _text_map(value: mini_yaml.Node, where: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ConventionsError(f"{where}: expected a mapping")
    return {key: _text(item, f"{where}.{key}") for key, item in value.items()}


def _namespace(value: mini_yaml.Node, where: str) -> str:
    text = _text(value, where)
    if not ERROR_NAMESPACE.fullmatch(text):
        raise ConventionsError(f"{where}: '{text}' is not an error namespace such as APP or ORDERS")
    return text


def _namespaces(value: mini_yaml.Node, where: str) -> str | list[str]:
    """One error namespace, or a list of them."""
    if not isinstance(value, list):
        return _namespace(value, where)
    if not value:
        raise ConventionsError(f"{where}: expected a namespace or a list of namespaces")
    return [_namespace(item, f"{where}[{index}]") for index, item in enumerate(value)]


def _choice(*options: str) -> Callable[[mini_yaml.Node, str], str]:
    def convert(value: mini_yaml.Node, where: str) -> str:
        text = _text(value, where)
        if text not in options:
            raise ConventionsError(f"{where}: expected one of {', '.join(options)}, got '{text}'")
        return text

    return convert


Converter = Callable[[mini_yaml.Node, str], Any]

# The formal schema: every section and setting a conventions file may contain.
SCHEMA: dict[str, dict[str, Converter]] = {
    "runtime": {"mule": _text, "java": _within(1)},
    "naming": {"layer-tokens": _text_map},
    "structure": {
        "properties-format": _choice("yaml", "properties"),
        "properties-file": _text,
        "global-config-file": _text,
    },
    "configuration": {
        "secrets-provider": _choice(
            "secure-configuration-properties", "azure-key-vault", "hashicorp-vault", "aws-secrets-manager", "other"
        )
    },
    "api": {"router": _choice("apikit", "none")},
    "errors": {
        "global-handler-file": _text,
        "custom-namespace": _namespaces,
        "strategy": _choice("propagate-in-sub-flows", "handle-locally"),
        "response-body": _text,
    },
    "logging": {"component": _text, "correlation-id-outbound": _choice("always", "auto", "never")},
    "resilience": {"http-timeout": _choice("from-properties", "literal", "default")},
    "messaging": {"vm-queues": _boolean, "kafka-producer-ack": _choice("ALL", "LEADER_ONLY", "NONE")},
    "deployment": {"target": _choice(*TARGETS)},
    "testing": {
        "suite-dir": _text,
        "suite-suffix": _text,
        "test-name": _text,
        "testdata-dir": _text,
        "processor-match": _choice("doc:name", "doc:id"),
        "coverage-application": _within(0, 100),
        "coverage-fail-build": _boolean,
        "tags": _text_map,
        "secrets": _choice("test-properties", "provider"),
    },
}


def _rules(value: mini_yaml.Node, where: str) -> list[dict[str, str]]:
    if not isinstance(value, list):
        raise ConventionsError(f"{where}: expected a list of rules")
    rules = []
    for index, item in enumerate(value):
        at = f"{where}[{index}]"
        if not isinstance(item, dict):
            raise ConventionsError(f"{at}: expected a rule with id, severity and text")
        unknown = set(item) - {"id", "severity", "text"}
        if unknown:
            raise ConventionsError(f"{at}: unknown field(s) {', '.join(sorted(unknown))}")
        rule_id = _text(item.get("id", ""), f"{at}.id")
        if not RULE_ID.fullmatch(rule_id):
            raise ConventionsError(f"{at}.id: '{rule_id}' must look like ABC-01")
        severity = _choice(*SEVERITIES)(item.get("severity", ""), f"{at}.severity")
        # A rule that is switched off needs no text.
        text = "" if severity == "off" and "text" not in item else _text(item.get("text", ""), f"{at}.text")
        rules.append({"id": rule_id, "severity": severity, "text": text})
    return rules


def _guides(value: mini_yaml.Node, where: str) -> list[str]:
    """Paths of text documents, written relative to the folder of the team file."""
    if not isinstance(value, list) or not value:
        raise ConventionsError(f"{where}: expected a list of paths")
    guides = [_text(item, f"{where}[{index}]") for index, item in enumerate(value)]
    for index, guide in enumerate(guides):
        # PureWindowsPath sees a drive and a leading slash or backslash on every platform.
        if PureWindowsPath(guide).anchor or guide.startswith("~"):
            raise ConventionsError(f"{where}[{index}]: '{guide}' must be relative to the folder of this file")
        if not guide.lower().endswith(GUIDE_TYPES):
            raise ConventionsError(f"{where}[{index}]: '{guide}' is not a text document ({', '.join(GUIDE_TYPES)})")
    return guides


def find_guides(conventions: dict[str, Any], folder: Path) -> tuple[dict[str, list[str]], list[str]]:
    """Take the guides out of the conventions: ({section: full paths}, warnings about missing files).

    A guide must lie below the folder of the team file, also after links are resolved: a team file of a cloned
    repository must not lead the agent to files elsewhere on the machine.
    """
    found: dict[str, list[str]] = {}
    warnings = []
    root = folder.resolve()
    for section in SCHEMA:
        for guide in conventions.get(section, {}).pop("guides", []):
            try:
                path = (root / guide).resolve()
            except (OSError, RuntimeError, ValueError):  # a link that leads to itself, up to Python 3.12
                path = root / guide
            if not path.name.lower().endswith(GUIDE_TYPES):
                raise ConventionsError(f"{section}.guides: '{guide}' leads to {path.name}, which is no text document")
            if root not in path.parents:
                raise ConventionsError(f"{section}.guides: '{guide}' is outside the folder of the team file ({root})")
            if path.is_file():
                found.setdefault(section, []).append(str(path))
            else:
                warnings.append(f"{section}.guides: {guide} is missing in {root}")
    return found, warnings


def parse(document: mini_yaml.Node, source: str, *, team: bool) -> dict[str, Any]:
    """Validate a parsed conventions document against SCHEMA and convert its values."""
    if not isinstance(document, dict):
        raise ConventionsError(f"{source}: expected a mapping at the top level")
    allowed = {"version", *SCHEMA} | ({"extends"} if team else set())
    unknown = set(document) - allowed
    if unknown:
        raise ConventionsError(f"{source}: unknown section(s) {', '.join(sorted(unknown))}")
    if document.get("version") != "1":
        raise ConventionsError(f"{source}: 'version: 1' is required")
    result: dict[str, Any] = {"version": 1}
    if team:
        result["extends"] = _choice("default", "none")(document.get("extends", "default"), f"{source}: extends")
    for section, value in document.items():
        if section in ("version", "extends"):
            continue
        if not isinstance(value, dict):
            raise ConventionsError(f"{source}: {section}: expected a mapping")
        converted: dict[str, Any] = {}
        for key, item in value.items():
            where = f"{source}: {section}.{key}"
            if key == "rules":
                converted[key] = _rules(item, where)
            elif key == "guides" and team:
                converted[key] = _guides(item, where)
            elif key in SCHEMA[section]:
                converted[key] = SCHEMA[section][key](item, where)
            else:
                raise ConventionsError(f"{where}: unknown setting")
        result[section] = converted
    _check_unique_ids(result, source)
    return result


def _check_unique_ids(conventions: dict[str, Any], source: str) -> None:
    seen: set[str] = set()
    for section in SCHEMA:
        for rule in conventions.get(section, {}).get("rules", []):
            if rule["id"] in seen:
                raise ConventionsError(f"{source}: rule id {rule['id']} is used more than once")
            seen.add(rule["id"])


def load_file(path: Path, *, team: bool) -> dict[str, Any]:
    """Read and validate one conventions file."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as err:
        raise ConventionsError(f"{path}: cannot read the file ({err.strerror})") from err
    except UnicodeDecodeError as err:
        raise ConventionsError(f"{path}: the file is not valid UTF-8 (byte {err.start})") from err
    try:
        document = mini_yaml.loads(text)
    except mini_yaml.YamlSubsetError as err:
        raise ConventionsError(f"{path}: {err}") from err
    return parse(document, str(path), team=team)


def merge(default: dict[str, Any], team: dict[str, Any]) -> tuple[dict[str, Any], list[str], list[str]]:
    """Apply a team file to the default profile.

    Returns the effective conventions, the keys the team file set
    ("section.setting" or a rule id) and the rule ids disabled with severity "off".
    """
    base: dict[str, Any] = {"version": 1} if team["extends"] == "none" else json.loads(json.dumps(default))
    team_keys: list[str] = []
    disabled: list[str] = []
    for section in SCHEMA:
        overrides = team.get(section)
        if overrides is None:
            continue
        target = base.setdefault(section, {})
        for key, value in overrides.items():
            if key == "rules":
                continue
            if isinstance(value, dict):
                # Maps such as naming.layer-tokens merge key by key.
                target[key] = {**target.get(key, {}), **value}
                team_keys.extend(f"{section}.{key}.{name}" for name in value)
            else:
                target[key] = value
                team_keys.append(f"{section}.{key}")
        for rule in overrides.get("rules", []):
            _apply_rule(base, section, rule)
            team_keys.append(rule["id"])
    for section in SCHEMA:
        rules = base.get(section, {}).get("rules")
        if rules is None:
            continue
        disabled.extend(rule["id"] for rule in rules if rule["severity"] == "off")
        base[section]["rules"] = [rule for rule in rules if rule["severity"] != "off"]
    return base, team_keys, disabled


def _apply_rule(base: dict[str, Any], section: str, rule: dict[str, str]) -> None:
    for other in SCHEMA:
        rules = base.get(other, {}).get("rules", [])
        for index, existing in enumerate(rules):
            if existing["id"] != rule["id"]:
                continue
            if other != section:
                raise ConventionsError(f"rule {rule['id']} belongs to section '{other}', not '{section}'")
            rules[index] = rule
            return
    base[section].setdefault("rules", []).append(rule)


def _rule_warnings(default: dict[str, Any], team: dict[str, Any]) -> list[str]:
    """Rules of the team file that probably mean another rule: ERR-1 beside ERR-01, or an unknown one that is off."""
    known = {rule["id"] for section in SCHEMA for rule in default.get(section, {}).get("rules", [])}
    plain = {_without_zeros(rule_id): rule_id for rule_id in known}
    warnings = []
    for section in SCHEMA:
        for rule in team.get(section, {}).get("rules", []):
            rule_id = rule["id"]
            if rule_id in known:
                continue
            near = plain.get(_without_zeros(rule_id))
            if near:
                warnings.append(
                    f"{section}.rules: {rule_id} is not a rule of the default profile, so it does not change {near}. "
                    f"To change that rule, write {near}"
                )
            elif rule["severity"] == "off" and not rule["text"]:  # with a text it can be a rule of the team
                warnings.append(f"{section}.rules: {rule_id} is off, but no rule has this id")
    return warnings


def _without_zeros(rule_id: str) -> str:
    return re.sub(r"(?<![0-9])0+(?=[0-9])", "", rule_id).upper()


def _name_warnings(project: Path) -> list[str]:
    """A team file with the ending .yml, in a folder where find_team_file looks and finds nothing."""
    root = project.resolve()
    for folder in (root, root.parent):
        if (folder / TEAM_FILE).is_file():
            break
        if (folder / WRONG_TEAM_FILE).is_file():
            return [f"{folder / WRONG_TEAM_FILE} is not read: rename it to {TEAM_FILE}"]
    return []


def find_team_file(project: Path) -> Path | None:
    """The team file of the project root, or else of its parent folder; None when neither has one.

    The search stops one level up: a file two or more folders above the project is not used. Symbolic links are
    resolved first, so the parent is the folder that holds the project's real folder; this is what --project .
    gives too. A team file in the project replaces the one in the parent folder; the two are not merged.
    """
    root = project.resolve()
    for folder in (root, root.parent):
        if (folder / TEAM_FILE).is_file():
            return folder / TEAM_FILE
    return None


def project_poms(project: Path) -> list[Path]:
    """pom.xml and the other POM files of the project, such as a deployment POM that a CI pipeline uses."""
    others = sorted(
        path
        for path in project.rglob("*pom*.xml")
        if path != project / "pom.xml" and not NOT_PROJECT_FOLDERS.intersection(path.relative_to(project).parts[:-1])
    )
    return [project / "pom.xml", *others]


def deployment_targets(project: Path) -> list[tuple[str, str]]:
    """(deployment.target, POM file relative to the project) for each deployment section of the mule-maven-plugin."""
    found = []
    for pom in project_poms(project):
        root = _parse(pom)
        if root is None:
            continue
        for element in root.iter():
            name = element.tag.rpartition("}")[2] if isinstance(element.tag, str) else ""
            if name in DEPLOYMENT_SECTIONS:
                found.append((DEPLOYMENT_SECTIONS[name], pom.relative_to(project).as_posix()))
    return found


def _parse(path: Path) -> ET.Element | None:
    """The root of an XML file, or None when it cannot be read or parsed: the lint reports such a file."""
    try:
        return ET.parse(path).getroot()  # noqa: S314  # a file of the project, read only
    except (OSError, ET.ParseError, ValueError, LookupError):
        return None


def _documents(folder: Path) -> list[tuple[Path, ET.Element]]:
    """The XML files below a folder that can be parsed."""
    return [(path, root) for path in sorted(folder.rglob("*.xml")) if (root := _parse(path)) is not None]


def _tags(root: ET.Element) -> list[tuple[ET.Element, str]]:
    """Each element with its local name, without comments."""
    return [(e, e.tag.rpartition("}")[2]) for e in root.iter() if isinstance(e.tag, str)]


def _most(counts: collections.Counter[str]) -> str:
    """The value that has more than half of the counts, or an empty text."""
    value, count = counts.most_common(1)[0] if counts else ("", 0)
    return value if count * 2 > sum(counts.values()) else ""


def _global_config_file(folder: Path, configs: list[tuple[Path, ET.Element]]) -> tuple[str, str] | None:
    """The file with most connector configurations, unless it holds flows too, as a path below the folder of flows."""
    counts: collections.Counter[str] = collections.Counter()
    with_flows = set()
    for path, root in configs:
        file = path.relative_to(folder).as_posix()
        for element in root:
            if not isinstance(element.tag, str):
                continue
            if element.tag in (CORE + "flow", CORE + "sub-flow"):
                with_flows.add(file)
            elif not element.tag.startswith(CORE) and element.tag.endswith("config"):
                counts[file] += 1
    name = _most(counts)
    if not name or name in with_flows:
        return None
    return name, f"{counts[name]} of {sum(counts.values())} connector configurations"


def _names_logging(name: str) -> bool:
    """Whether the name of a flow holds one of the words log, logs, logger or logging."""
    return "#[" not in name and bool(LOG_WORDS.intersection(word.lower() for word in NAME_WORD.findall(name)))


def _logging_component(configs: list[tuple[Path, ET.Element]]) -> tuple[str, str] | None:
    """How most log lines of the flows are written, when not with the core logger: a flow-ref to a logging sub-flow, or
    the logger element of a module. A logger inside such a sub-flow is its implementation and does not count."""
    calls: collections.Counter[str] = collections.Counter()
    for _, root in configs:
        for element in root.iter(CORE + "flow-ref"):
            name = element.get("name", "")
            if _names_logging(name):
                calls[name] += 1
    counts = collections.Counter({"flow-ref": sum(calls.values())})
    for path, root in configs:
        prefixes = _prefixes(path)
        for flow in root:
            if flow.get("name") in calls or (flow.tag == CORE + "sub-flow" and _names_logging(flow.get("name", ""))):
                continue
            for element, name in _tags(flow):
                if element.tag == CORE + "logger":
                    counts["core-logger"] += 1
                elif name == "logger":
                    prefix = prefixes.get(element.tag[1:].partition("}")[0], "")
                    counts[f"{prefix}:logger" if prefix else "logger of a module"] += 1
    component = _most(counts)
    if component in ("", "core-logger"):
        return None
    evidence = f"{counts[component]} of {sum(counts.values())} log calls"
    if component == "flow-ref":
        evidence += ", to " + ", ".join(f"{name} ({count})" for name, count in calls.most_common(12))
        evidence += f" and {len(calls) - 12} more" if len(calls) > 12 else ""
    return component, evidence


def _prefixes(path: Path) -> dict[str, str]:
    """The prefix of each namespace that the file declares; the default namespace has none."""
    declared = re.findall(
        r"""xmlns:([\w.-]+)\s*=\s*["']([^"']+)["']""", path.read_text(encoding="utf-8", errors="replace")
    )
    return {uri: prefix for prefix, uri in declared}


def _testing(suites: list[tuple[Path, ET.Element]]) -> dict[str, tuple[str, str]]:
    """The file suffix of most suites, and the attribute that most of their mocks match on."""
    suffixes: collections.Counter[str] = collections.Counter()
    attributes: collections.Counter[str] = collections.Counter()
    for path, root in suites:
        if next(root.iter(MUNIT_TEST), None) is None:
            continue
        match = SUITE_SUFFIX.search(path.name)
        suffixes[match.group(0) if match else path.name] += 1
        attributes.update(
            value
            for element, name in _tags(root)
            if name == "with-attribute" and (value := element.get("attributeName", "")) in ("doc:name", "doc:id")
        )
    found = {}
    suffix, attribute = _most(suffixes), _most(attributes)
    if SUITE_SUFFIX.fullmatch(suffix):
        found["testing.suite-suffix"] = (suffix, f"{suffixes[suffix]} of {sum(suffixes.values())} suites")
    if attribute:
        found["testing.processor-match"] = (
            attribute,
            f"{attributes[attribute]} of {sum(attributes.values())} matchers",
        )
    return found


def patterns(project: Path, suite_dir: str) -> dict[str, tuple[str, str]]:
    """{setting: (value, evidence)} for each setting that the files of the application show with a clear majority."""
    found: dict[str, tuple[str, str]] = {}
    if targets := deployment_targets(project):
        found["deployment.target"] = targets[0]
    folder = project / "src" / "main" / "mule"
    configs = _documents(folder)
    if file := _global_config_file(folder, configs):
        found["structure.global-config-file"] = file
    if component := _logging_component(configs):
        found["logging.component"] = component
    found.update(_testing(_documents(project / suite_dir)))
    return found


def _guides_note(guides: dict[str, list[str]], project: Path) -> dict[str, str]:
    """What to do with a guide outside the project, where a coding agent often needs a permission to read."""
    root = project.resolve()
    outside = [guide for paths in guides.values() for guide in paths if root not in Path(guide).parents]
    if not outside:
        return {}
    return {
        "guides_note": "Read every file in guides before you write, also the ones outside the project folder: "
        f"{', '.join(dict.fromkeys(outside))}. They hold rules that this output does not show. If you are refused, ask "
        "the user for access. If nobody can answer, go on without the file and do not read it in another way. Your "
        "final answer must then begin with this line: Not read, so its rules were not applied: <path>"
    }


def effective(project: Path, default_file: Path | None = None) -> dict[str, Any]:
    """Return the effective conventions for a project directory, with their origin."""
    team_path = find_team_file(project)
    team = load_file(team_path, team=True) if team_path else {"version": 1, "extends": "default"}
    # A team file with "extends: none" must work even when the default profile is unavailable.
    default = {"version": 1} if team["extends"] == "none" else load_file(default_file or DEFAULT_FILE, team=False)
    conventions, team_keys, disabled = merge(default, team)
    guides, warnings = find_guides(conventions, team_path.parent) if team_path else ({}, [])
    if team["extends"] != "none":  # else the team file has all of the rules
        warnings += _rule_warnings(default, team)
    warnings += _name_warnings(project)
    detected: dict[str, str] = {}
    for setting, (value, evidence) in patterns(
        project, conventions.get("testing", {}).get("suite-dir", SUITE_DIR)
    ).items():
        section, _, key = setting.partition(".")
        if setting not in team_keys:
            conventions.setdefault(section, {})[key] = value
            detected[setting] = evidence
    return {
        "team_file": str(team_path) if team_path else None,
        "guides": guides,
        **_guides_note(guides, project),
        "warnings": warnings,
        "team_keys": team_keys,
        "detected": detected,
        "disabled_rules": disabled,
        "conventions": conventions,
    }


def team_file_problem(project: Path) -> tuple[str, str | None] | None:
    """Why the team file cannot be used, as the text of a finding, and the file when it stands in the project; None when
    it is right or missing."""
    try:
        effective(project)
    except ConventionsError as err:
        team_file = find_team_file(project)
        in_project = team_file is None or team_file.parent == project.resolve()
        shown = TEAM_FILE if in_project else f"../{TEAM_FILE}"
        problem = str(err).removeprefix(f"{team_file}").lstrip(": ").rstrip(".")
        message = (
            f"The team's {shown} is not valid, so none of its settings was used here: {problem}. "
            "conventions.py of the mule-flows skill shows the effective conventions once the file is right."
        )
        return message, TEAM_FILE if in_project else None
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the effective MuleSoft conventions as JSON.")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="project root (default: current directory)")
    args = parser.parse_args(argv)
    if not args.project.is_dir():
        parser.error(f"--project: {args.project} is not a directory")
    try:
        result = effective(args.project)
    except ConventionsError as err:
        sys.stderr.write(f"error: {err}\n")
        return 3
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
