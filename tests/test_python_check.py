from __future__ import annotations

import ast
import runpy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / "shared" / "scripts" / "_python_check.py"
ENTRY_SCRIPTS = sorted(
    path
    for folder in (ROOT / "shared" / "scripts", *sorted((ROOT / "skills").glob("*/scripts")))
    for path in folder.glob("*.py")
    if 'if __name__ == "__main__":' in path.read_text(encoding="utf-8")
)


def test_an_old_python_stops_with_a_clear_message(monkeypatch, capsys):
    monkeypatch.setattr(sys, "version_info", (3, 8, 18, "final", 0))
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(GUARD))
    assert stop.value.code == 3
    assert "needs Python 3.9 or later, but python3 is Python 3.8" in capsys.readouterr().err


def test_a_current_python_passes():
    runpy.run_path(str(GUARD))


@pytest.mark.parametrize("script", ENTRY_SCRIPTS, ids=lambda path: path.name)
def test_every_check_script_imports_the_check_before_anything_else(script):
    imports = [
        node
        for node in ast.parse(script.read_text(encoding="utf-8")).body
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    names = [node.names[0].name if isinstance(node, ast.Import) else node.module or "" for node in imports]
    local = {path.stem for path in (ROOT / "shared" / "scripts").glob("*.py")} | {
        path.stem for path in script.parent.glob("*.py")
    }
    own = [name for name in names if name in local]
    assert own, f"{script.name} imports no own module"
    assert names[:2] == ["__future__", "_python_check"]  # nothing, not even the standard library, runs before it


def test_the_entry_scripts_are_found():
    assert {path.name for path in ENTRY_SCRIPTS} >= {
        "conventions.py",
        "mule_lint.py",
        "mule_validate.py",
        "munit_run.py",
        "dw_run.py",
        "project_check.py",
    }
