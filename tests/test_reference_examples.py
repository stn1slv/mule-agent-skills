"""The XML examples in the skills parse, so an agent that copies one gets valid XML."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

CORE = "http://www.mulesoft.org/schema/mule/core"
SKILLS = Path(__file__).resolve().parent.parent / "skills"
BLOCK = re.compile(r"^ *```xml\n(.*?)^ *```", re.DOTALL | re.MULTILINE)  # also inside a list
# A whole file: its first element, after an XML declaration and comments, is an unprefixed mule or project.
DOCUMENT = re.compile(r"\s*(?:<\?xml.*?\?>\s*)?(?:<!--.*?-->\s*)*<(?:mule|project)[\s/>]", re.DOTALL)
PREFIX = re.compile(r"</?([A-Za-z][\w-]*):|\s([A-Za-z][\w-]*):[\w.-]+\s*=")


def examples() -> list[tuple[str, str]]:
    found = []
    for md in sorted(SKILLS.rglob("*.md")):
        text = md.read_text(encoding="utf-8")
        for match in BLOCK.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            found.append((f"{md.relative_to(SKILLS)}:{line}", match.group(1)))
    return found


@pytest.mark.parametrize(("where", "block"), examples(), ids=[where for where, _ in examples()])
def test_an_xml_example_parses(where, block):
    check_example(block)


def check_example(block: str) -> None:
    if DOCUMENT.match(block):
        # A whole file: every prefix it uses must be declared in it. The XML is the repository's own.
        ET.fromstring(block.strip())  # noqa: S314
        return
    prefixes = {a or b for a, b in PREFIX.findall(block)} - {"xmlns", "xml"}
    declared = " ".join(f'xmlns:{prefix}="urn:{prefix}"' for prefix in sorted(prefixes))
    # A part of a file: only well-formed. This checks no Mule element, schema or order.
    ET.fromstring(f"<fragment {declared}>{block}</fragment>")  # noqa: S314


@pytest.mark.parametrize(
    "block",
    [
        f'<!-- a comment -->\n<mule xmlns="{CORE}">\n  <logger doc:name="Log"/>\n</mule>\n',
        f'<?xml version="1.0"?>\n<mule xmlns="{CORE}"><logger doc:name="Log"/></mule>\n',
        '<logger message="a" <set-payload/>\n',
    ],
)
def test_the_checker_rejects_a_broken_example(block):
    with pytest.raises(ET.ParseError):
        check_example(block)


@pytest.mark.parametrize("block", ['<logger doc:name = "Log"/>\n', '<mule:flow name="example"/>\n'])
def test_the_checker_accepts_a_valid_fragment(block):
    check_example(block)


def test_the_examples_are_found():
    assert len(examples()) > 30
