"""The input in tests/fixtures/hooks was recorded on 2026-12-23 with Claude Code 2.1.357 and Copilot CLI 1.0.129."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures" / "hooks"
MULE = Path("/work/orders-api/src/main/mule")

_spec = importlib.util.spec_from_file_location("mule_edit_check", ROOT / "hooks" / "mule_edit_check.py")
assert _spec is not None
assert _spec.loader is not None
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def recorded(name: str) -> dict[str, Any]:
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


@pytest.mark.parametrize(
    ("name", "files"),
    [
        ("claude-pre-edit", ["orders.xml"]),
        ("claude-post-write", ["new.xml"]),
        ("copilot-pre-edit", ["orders.xml"]),
        ("copilot-post-create", ["new.xml"]),
        # one patch adds, changes, deletes and renames: both names of the renamed file count
        ("copilot-post-patch", ["new.xml", "orders.xml", "invoices.xml", "returns.xml", "refunds.xml"]),
        ("copilot-pre-patch-rename", ["stock.xml", "store.xml"]),
    ],
)
def test_recorded_input_names_every_file(name, files):
    assert hook.edited_files(recorded(name)) == [MULE / file for file in files]


def test_patch_content_that_looks_like_a_file_line_is_not_a_file():
    patch = "*** Begin Patch\n*** Add File: docs/a b.md\n+*** Add File: other.xml\n+text\n*** End Patch\n"
    assert hook.edited_files({"cwd": "/work", "tool_input": patch}) == [Path("/work/docs/a b.md")]


def test_patch_with_windows_line_ends():
    patch = "*** Begin Patch\r\n*** Update File: src/a.xml\r\n@@\r\n-a\r\n+b\r\n*** End Patch\r\n"
    assert hook.edited_files({"cwd": "/work", "tool_input": patch}) == [Path("/work/src/a.xml")]


@pytest.mark.parametrize(
    "data", [{}, {"tool_input": None}, {"tool_input": []}, {"tool_input": {"path": 7}}, {"tool_input": "no patch"}]
)
def test_input_without_a_file_gives_nothing(data):
    assert hook.edited_files(data) == []
