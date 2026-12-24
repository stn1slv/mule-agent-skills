"""The XML examples in the skills parse, and probes run the DataWeave examples, so an agent can copy them."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

CORE = "http://www.mulesoft.org/schema/mule/core"
ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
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


def fenced(page: str, language: str) -> list[str]:
    return re.findall(rf"^ *```{language}\n(.*?)^ *```", page, re.DOTALL | re.MULTILINE)


def test_a_probe_runs_every_dataweave_example():
    """`make probes` runs these files on Mule; here their text must be the text of the page."""
    scripts = [path.read_text(encoding="utf-8") for path in ROOT.glob("probes/*/src/main/resources/**/*.dwl")]
    probed = {re.sub(r"/\*\*.*?\*/\n", "", script, flags=re.DOTALL).strip() for script in scripts}
    pages = {path.name: path.read_text(encoding="utf-8") for path in SKILLS.rglob("*.md")}
    blocks = [(name, block.strip()) for name, page in pages.items() for block in fenced(page, "dataweave")]
    assert len(blocks) >= 7
    assert not [where for where in blocks if where[1] not in probed]


def test_the_probe_expects_the_outputs_that_the_page_shows():
    page = (SKILLS / "mule-dataweave" / "references" / "language.md").read_text(encoding="utf-8")
    shown = [fenced(page, "json")[0], *re.findall(r"^Output: `(\{.*?\})`", page, re.MULTILINE)]
    folder = ROOT / "probes" / "dataweave-examples" / "src" / "test" / "resources" / "examples"
    names = ("payload", "shape", "modules", "project-module")
    expected = [json.loads((folder / f"{name}.json").read_text(encoding="utf-8")) for name in names]
    assert [json.loads(text) for text in shown] == expected


def test_no_skill_is_cut_after_a_compaction():
    """Measured with Claude Code 2.1.358: after /compact it keeps the first 20,000 characters of a loaded skill."""
    lengths = {path.parent.name: len(path.read_text(encoding="utf-8")) for path in SKILLS.glob("*/SKILL.md")}
    assert len(lengths) == 5
    assert not {name: length for name, length in lengths.items() if length > 19_000}
