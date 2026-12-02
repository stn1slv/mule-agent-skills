from pathlib import Path

import mini_yaml
import pytest
import yaml

DEFAULT_PROFILE = Path(__file__).resolve().parent.parent / "shared" / "assets" / "conventions-default.yaml"

SUPPORTED = {
    "flat mapping": "a: 1\nb: two\n",
    "nested mapping": 'http:\n  port: "8081"\n  host: 0.0.0.0\n',
    "dotted keys": "http.port: 8081\nmule.env: dev\n",
    "comments": "# header\na: 1 # trailing\n\n  # indented\nb: 'x # not a comment'\n",
    "empty value": "a:\nb: 2\n",
    "quoted keys": "\"a key\": 1\n'b': 2\n",
    "double-quoted escapes": 'a: "line\\nnext \\"q\\" \\u00e9 \\x41 \\\\"\n',
    "single-quoted escape": "a: 'it''s'\n",
    "values stay text": "a: 4.10\nb: no\nc: ~\nd: 0x1F\ne: true\n",
    "url and colon": "url: http://host:8081/path\n",
    "hash inside plain": "a: value#not-comment\n",
    "block sequence": 'items:\n  - one\n  - "two"\n  - 3\n',
    "sequence at key level": "items:\n- one\n- two\nnext: x\n",
    "sequence of mappings": "rules:\n  - id: A-1\n    severity: must\n  - id: A-2\n    severity: off\n",
    "nested sequence": "a:\n  - - x\n    - y\n  - z\n",
    "empty sequence item": "a:\n  -\n  - b\n",
    "flow sequence": "a: [\"x\", 'y', z, 1]\nb: []\n",
    "flow sequence comment": "a: [x, y] # c\n",
    "document start": "---\na: 1\n",
    "top-level sequence": "- a\n- b\n",
    "empty document": "# only a comment\n",
    "placeholder value": "file: ${mule.env}.yaml\n",
    "deep nesting": "a:\n  b:\n    c:\n      d: e\n  f: g\n",
    "byte order mark": "\ufeffa: 1\n",
    "dash inside plain value": "a: -1\nb: x-y\n",
    "no-break spaces are kept": "a: \u00a0value\u00a0\nb\u00a0: c\n",
    "negative number in flow sequence": "a: [-1, x-y]\n",
    "lone dash in flow sequence": "a: [-]\n",
    "spaces before colon after quoted keys": '"http.port" : "8081"\n\'b\'  : 2\n',
}

UNSUPPORTED = {
    "flow mapping": "a: {b: 1}\n",
    "anchor": "a: &x 1\n",
    "alias": "a: *x\n",
    "tag": "a: !!str 1\n",
    "block scalar": "a: |\n  text\n",
    "folded scalar": "a: >\n  text\n",
    "multi-line quoted": 'a: "one\n  two"\n',
    "multi-line flow": "a: [x,\n  y]\n",
    "nested flow": "a: [[x]]\n",
    "tab indentation": "a:\n\tb: 1\n",
    "duplicate key": "a: 1\na: 2\n",
    "two documents": "a: 1\n---\nb: 2\n",
    "bad indentation": "a: 1\n  b: 2\n",
    "colon in plain value": "a: b: c\n",
    "missing colon": "a\n",
    "text after quote": 'a: "x" y\n',
    "unknown escape": 'a: "\\q"\n',
    "unterminated quote": 'a: "x\n',
    "sequence after entries": "a: 1\n- b\n",
    "tab before comment": "a: b\t# c\n",
    "tab after dash": "-\t\n",
    "tab inside value": "a: x\ty\n",
    "lone dash value": "a: -\n",
    "value starting with comma": "a: ,x\n",
    "value starting with bracket": "- ]\n",
    "key starting with colon": ":x: 1\n",
    "comment inside flow sequence": "a: [ #1]\n",
    "document start with trailing space": "--- \na: 1\n",
    "two leading document markers": "---\n---\na: b\n",
    "document markers around a comment": "---\n# c\n---\na: b\n",
    "NUL character": "a: value\x00\n",
    "control character in quotes": 'a: "a\x01b"\n',
    "vertical tab": "a: 1\x0bb: 2\n",
    "question mark in flow item": "a: [a?]\n",
    "key starting with closing brace": "}: value\n",
    "sequence item key starting with closing brace": "- }: value\n",
    "escape beyond Unicode range": 'a: "\\U00110000"\n',
    "sequence entry inside flow sequence": "a: [- a]\n",
}


@pytest.mark.parametrize("text", SUPPORTED.values(), ids=SUPPORTED.keys())
def test_supported_input_matches_pyyaml_base_loader(text):
    expected = yaml.load(text, Loader=yaml.BaseLoader)  # noqa: S506  # BaseLoader builds only str, list and dict
    assert mini_yaml.loads(text) == ({} if expected is None else expected)


@pytest.mark.parametrize("text", UNSUPPORTED.values(), ids=UNSUPPORTED.keys())
def test_unsupported_input_is_rejected_with_line_number(text):
    with pytest.raises(mini_yaml.YamlSubsetError, match=r"^line \d+: "):
        mini_yaml.loads(text)


def test_default_profile_matches_pyyaml_base_loader():
    text = DEFAULT_PROFILE.read_text(encoding="utf-8")
    assert mini_yaml.loads(text) == yaml.load(text, Loader=yaml.BaseLoader)  # noqa: S506


def test_error_reports_the_failing_line():
    with pytest.raises(mini_yaml.YamlSubsetError) as info:
        mini_yaml.loads("a: 1\nb: 2\nc: {d: 1}\n")
    assert info.value.line == 3


@pytest.mark.parametrize("text", ["a: 1\rb: \x01\r", "a: 1\x85b: \x01\n", "a: 1\u2028b: \x01\n"])
def test_control_character_error_counts_every_line_break(text):
    with pytest.raises(mini_yaml.YamlSubsetError) as info:
        mini_yaml.loads(text)
    assert info.value.line == 2
