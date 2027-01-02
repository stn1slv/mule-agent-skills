"""The rules and codes that the scripts report stand in the skills, with the severity that the code gives them."""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from pathlib import Path

from mule_lint import RULE_REFERENCES

ROOT = Path(__file__).resolve().parent.parent
LINT = [ROOT / "shared" / "scripts" / name for name in ("mule_lint.py", "mule_config.py", "mule_rules.py")]
PROJECT = ROOT / "skills" / "mule-project"
CHECK = PROJECT / "scripts" / "project_check.py"
LADDER = ROOT / "skills" / "mule-flows" / "references" / "check-ladder.md"
FLOWS = ROOT / "skills" / "mule-flows" / "SKILL.md"
PROVIDERS = ("akv", "hcv", "asm")
CODE = re.compile(r"[a-z]+(?:-[a-z0-9]+)+|artifact")


def findings(script: Path) -> list[ast.Call]:
    tree = ast.parse(script.read_text(encoding="utf-8"))
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Finding"]


def lint_rules() -> dict[str, set[str]]:
    """Every rule of the lint with its severities; a severity that the code computes counts as both."""
    rules: dict[str, set[str]] = defaultdict(set)
    for call in [call for script in LINT for call in findings(script)]:
        named = [k.value for k in call.keywords if k.arg == "rule"] or call.args[6:7]
        assert named, f"line {call.lineno}: a finding without a rule"
        rule, severity = named[0], call.args[1]
        assert isinstance(rule, ast.Constant), f"line {call.lineno}: the rule is not a fixed text"
        rules[str(rule.value)] |= {str(severity.value)} if isinstance(severity, ast.Constant) else {"error", "warning"}
    return dict(rules)


def ladder_rules() -> dict[str, set[str]]:
    listed = re.findall(r"^- `([a-z-]+)` \(([^)]*)\)", LADDER.read_text(encoding="utf-8"), re.MULTILINE)
    return {rule: set(re.findall(r"error|warning", text)) for rule, text in listed if re.search("error|warning", text)}


def test_the_check_ladder_lists_every_lint_rule_with_its_severity():
    assert ladder_rules() == lint_rules()


def names(pattern: str, path: Path) -> set[str]:
    """The names in backticks in the one part of the file that the pattern finds."""
    (part,) = re.findall(pattern, path.read_text(encoding="utf-8"), re.MULTILINE)
    return {name for name in re.findall(r"`([^`]+)`", part) if CODE.fullmatch(name)}


def test_the_flows_skill_lists_every_error_rule_and_the_frequent_warnings():
    """The rare warnings stand only in check-ladder.md, because the skill has a limit of characters."""
    rules = {rule: severities for rule, severities in lint_rules().items() if rule != "xml"}
    errors = names(r"breaks an error rule \(([^)]*)\)", FLOWS) | {"schema"}
    warnings = names(r"Warnings \(such as ([^)]*)\)", FLOWS)
    assert errors == {rule for rule, severities in rules.items() if "error" in severities}
    assert warnings
    assert warnings <= {rule for rule, severities in rules.items() if "warning" in severities}


def test_every_lint_rule_with_a_reference_exists_and_its_file_too():
    assert set(RULE_REFERENCES) <= set(lint_rules())
    files = [ROOT / "skills" / skill / "references" / name for skill, name in RULE_REFERENCES.values()]
    assert not [str(path) for path in files if not path.is_file()]


def project_codes() -> dict[str, set[str]]:
    """Every code of project_check.py with its severities; a code that starts with {rule} counts for each provider."""
    codes: dict[str, set[str]] = defaultdict(set)
    for call in findings(CHECK):
        severity, code = call.args[:2]
        found = {severity.value} if isinstance(severity, ast.Constant) else {"error", "warning"}
        if isinstance(code, ast.Constant):
            every = [str(code.value)]
        else:
            assert isinstance(code, ast.JoinedStr), f"line {call.lineno}: the code is not a text"
            ending = code.values[-1]
            assert isinstance(ending, ast.Constant), f"line {call.lineno}: the code has no fixed ending"
            every = [provider + str(ending.value) for provider in PROVIDERS]
        for name in every:
            codes[name] |= {str(value) for value in found}
    return dict(codes)


def test_the_project_skill_lists_every_code_under_its_severities():
    codes = {code: found for code, found in project_codes().items() if not code.startswith(PROVIDERS)}
    errors = names(r"^- errors: (.*)$", PROJECT / "SKILL.md")
    warnings = names(r"^- warnings: (.*)$", PROJECT / "SKILL.md") - {"global-property"}  # an element, not a code
    assert errors == {code for code, found in codes.items() if "error" in found}
    assert warnings == {code for code, found in codes.items() if "warning" in found}


def test_the_references_name_every_code_of_a_secret_manager():
    text = "\n".join(path.read_text(encoding="utf-8") for path in PROJECT.glob("references/*.md"))
    listed = set(re.findall(r"`((?:akv|hcv|asm)-[a-z-]+)`", text))
    assert listed == {code for code in project_codes() if code.startswith(PROVIDERS)}
