"""The rules and codes that the scripts report stand in the skills, with the severity that the code gives them."""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINT = ROOT / "shared" / "scripts" / "mule_lint.py"
CHECK = ROOT / "skills" / "mule-project" / "scripts" / "project_check.py"
LADDER = ROOT / "skills" / "mule-flows" / "references" / "check-ladder.md"
FLOWS = ROOT / "skills" / "mule-flows" / "SKILL.md"
CODE = re.compile(r"[a-z]+(?:-[a-z0-9]+)+|artifact")


def findings(script: Path) -> list[ast.Call]:
    tree = ast.parse(script.read_text(encoding="utf-8"))
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Finding"]


def lint_rules() -> dict[str, set[str]]:
    """Every rule of the lint with its severities; a severity that the code computes counts as both."""
    rules: dict[str, set[str]] = defaultdict(set)
    for call in findings(LINT):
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


def test_the_flows_skill_names_every_lint_rule():
    text = FLOWS.read_text(encoding="utf-8")
    assert not [rule for rule in lint_rules() if rule != "xml" and f"`{rule}`" not in text]


def test_the_project_skill_names_every_code():
    codes = {
        arg.value
        for call in findings(CHECK)
        for arg in call.args[1:2]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and CODE.fullmatch(arg.value)
    }
    assert len(codes) > 20
    folder = ROOT / "skills" / "mule-project"
    text = "\n".join(p.read_text(encoding="utf-8") for p in [folder / "SKILL.md", *folder.glob("references/*.md")])
    assert not sorted(code for code in codes if f"`{code}`" not in text)
