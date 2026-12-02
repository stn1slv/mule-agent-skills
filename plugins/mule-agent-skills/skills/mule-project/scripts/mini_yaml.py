"""Parse the YAML subset used by Mule property files and mule-conventions.yaml.

Supported:
    - block mappings and block sequences, indented with spaces
    - single-line plain, single-quoted and double-quoted scalars
    - single-line flow sequences of scalars, for example ``[a, "b"]``
    - comments and one optional leading ``---``

Not supported: tab characters (use spaces, or \\t in a double-quoted string),
flow mappings, anchors and aliases, tags, block and multi-line scalars, and
more than one document.

Every scalar is returned as a string, as PyYAML's BaseLoader does, so ``4.10``
stays ``"4.10"`` and ``no`` stays ``"no"``. Type conversion belongs to the caller.
Anything outside the subset raises YamlSubsetError with the line number; the
parser never guesses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Union

Node = Union[str, list["Node"], dict[str, "Node"]]

_UNSUPPORTED_START = {
    "{": "flow mappings",
    "&": "anchors",
    "*": "aliases",
    "!": "tags",
    "|": "block scalars",
    ">": "block scalars",
    "%": "directives",
    "@": "reserved indicators",
    "`": "reserved indicators",
    "?": "complex keys",
}
_ESCAPES = {
    "0": "\0",
    "a": "\a",
    "b": "\b",
    "t": "\t",
    "\t": "\t",
    "n": "\n",
    "v": "\v",
    "f": "\f",
    "r": "\r",
    "e": "\x1b",
    " ": " ",
    '"': '"',
    "/": "/",
    "\\": "\\",
    "N": "\x85",
    "_": "\xa0",
    "L": chr(0x2028),
    "P": chr(0x2029),
}
_HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}
_FLOW_PLAIN_FORBIDDEN = re.compile(r"[\[\]{},?]")
# Characters YAML 1.1 allows in a stream (the PyYAML reader uses the same set).
_NON_PRINTABLE = re.compile("[^\x09\x0a\x0d\x20-\x7e\x85\xa0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


class YamlSubsetError(ValueError):
    """Raised when the input is not valid YAML or falls outside the supported subset."""

    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line


@dataclass
class _Line:
    number: int
    indent: int
    text: str


def loads(text: str) -> Node:
    """Parse a YAML document. An empty document, or a lone ``---``, returns an empty mapping."""
    lines = _logical_lines(text)
    if not lines:
        return {}
    node, end = _parse_block(lines, 0, lines[0].indent)
    if end < len(lines):
        raise YamlSubsetError(lines[end].number, "unexpected indentation")
    return node


def _logical_lines(text: str) -> list[_Line]:
    lines: list[_Line] = []
    text = text.removeprefix("\ufeff")
    bad = _NON_PRINTABLE.search(text)
    if bad:
        # Count lines the same way as the loop below, which uses splitlines().
        number = len((text[: bad.start()] + "x").splitlines())
        raise YamlSubsetError(number, f"control character U+{ord(bad.group(0)):04X} is not allowed")
    marker_seen = False
    for number, raw in enumerate(text.splitlines(), start=1):
        if "\t" in raw:
            raise YamlSubsetError(number, "tab characters are not supported; use spaces or a \\t escape")
        body = raw.rstrip(" ")
        stripped = body.lstrip(" ")
        if not stripped or stripped.startswith("#"):
            continue
        if stripped == "---" or stripped.startswith("--- "):
            if lines or marker_seen or raw != "---":
                raise YamlSubsetError(number, "multiple documents are not supported")
            marker_seen = True
            continue
        if stripped == "...":
            raise YamlSubsetError(number, "document end markers are not supported")
        lines.append(_Line(number, len(body) - len(stripped), stripped))
    return lines


def _is_sequence_item(text: str) -> bool:
    return text == "-" or text.startswith("- ")


def _parse_block(lines: list[_Line], i: int, indent: int) -> tuple[Node, int]:
    if _is_sequence_item(lines[i].text):
        return _parse_sequence(lines, i, indent)
    return _parse_mapping(lines, i, indent)


def _parse_mapping(lines: list[_Line], i: int, indent: int) -> tuple[dict[str, Node], int]:
    result: dict[str, Node] = {}
    while i < len(lines) and lines[i].indent == indent:
        line = lines[i]
        if _is_sequence_item(line.text):
            raise YamlSubsetError(line.number, "a sequence item cannot follow mapping entries at the same level")
        key, rest = _split_key(line.text, line.number)
        if key in result:
            raise YamlSubsetError(line.number, f"duplicate key '{key}'")
        i += 1
        if rest:
            result[key] = _parse_inline(rest, line.number)
        elif i < len(lines) and lines[i].indent > indent:
            result[key], i = _parse_block(lines, i, lines[i].indent)
        elif i < len(lines) and lines[i].indent == indent and _is_sequence_item(lines[i].text):
            result[key], i = _parse_sequence(lines, i, indent)
        else:
            result[key] = ""
        if i < len(lines) and lines[i].indent > indent:
            raise YamlSubsetError(lines[i].number, "unexpected indentation")
    return result, i


def _parse_sequence(lines: list[_Line], i: int, indent: int) -> tuple[list[Node], int]:
    result: list[Node] = []
    while i < len(lines) and lines[i].indent == indent and _is_sequence_item(lines[i].text):
        line = lines[i]
        item = line.text[1:].lstrip(" ")
        if not item or item.startswith("#"):
            i += 1
            if i < len(lines) and lines[i].indent > indent:
                node, i = _parse_block(lines, i, lines[i].indent)
                result.append(node)
            else:
                result.append("")
            continue
        if _is_sequence_item(item) or _is_mapping_entry(item):
            # Re-read the rest of the item line as the first line of a nested block.
            lines[i] = _Line(line.number, indent + len(line.text) - len(item), item)
            node, i = _parse_block(lines, i, lines[i].indent)
            result.append(node)
            continue
        result.append(_parse_inline(item, line.number))
        i += 1
        if i < len(lines) and lines[i].indent > indent:
            raise YamlSubsetError(lines[i].number, "unexpected indentation")
    return result, i


def _is_mapping_entry(text: str) -> bool:
    try:
        _split_key(text, 0)
    except YamlSubsetError:
        return False
    return True


def _split_key(text: str, number: int) -> tuple[str, str]:
    """Split ``key: value`` into the key and the raw value text (comment still attached)."""
    if text[0] in "\"'":
        key, end = _parse_quoted(text, 0, number)
        rest = text[end:].lstrip(" ")
        if rest == ":" or rest.startswith(": "):
            return key, _strip_comment_only(rest[1:].strip(" "))
        raise YamlSubsetError(number, "expected ':' after a quoted key")
    if text[0] in _UNSUPPORTED_START or text[0] in "[]},#:" or text[:2] == "- ":
        raise YamlSubsetError(number, f"unsupported key starting with '{text[0]}'")
    comment = text.find(" #")
    head = text if comment < 0 else text[:comment]
    colon = head.find(": ")
    if colon < 0:
        if not head.endswith(":"):
            raise YamlSubsetError(number, "expected 'key: value'")
        colon = len(head) - 1
    key = head[:colon].rstrip(" ")
    if not key:
        raise YamlSubsetError(number, "empty key")
    return key, _strip_comment_only(text[colon + 1 :].strip(" "))


def _strip_comment_only(value: str) -> str:
    return "" if value.startswith("#") else value


def _parse_inline(text: str, number: int) -> Node:
    first = text[0]
    if first in "\"'":
        value, end = _parse_quoted(text, 0, number)
        _expect_end(text[end:], number)
        return value
    if first == "[":
        return _parse_flow_sequence(text, number)
    if first in _UNSUPPORTED_START:
        raise YamlSubsetError(number, f"{_UNSUPPORTED_START[first]} are not supported")
    if text[0] in "]},#" or text in ("-", "?", ":") or text[:2] in ("- ", "? ", ": "):
        raise YamlSubsetError(number, f"a plain value cannot start with '{text[0]}'")
    comment = text.find(" #")
    value = (text if comment < 0 else text[:comment]).rstrip(" ")
    if ": " in value or value.endswith(":"):
        raise YamlSubsetError(number, "mapping values are not allowed in a plain scalar")
    return value


def _expect_end(rest: str, number: int) -> None:
    if not rest.strip(" "):
        return
    if rest[0] != " " or not rest.strip(" ").startswith("#"):
        raise YamlSubsetError(number, f"unexpected text after the value: '{rest.strip(' ')}'")


def _parse_quoted(text: str, start: int, number: int) -> tuple[str, int]:
    quote = text[start]
    out: list[str] = []
    i = start + 1
    while i < len(text):
        ch = text[i]
        if quote == "'":
            if ch == "'":
                if text[i + 1 : i + 2] == "'":
                    out.append("'")
                    i += 2
                    continue
                return "".join(out), i + 1
            out.append(ch)
            i += 1
            continue
        if ch == '"':
            return "".join(out), i + 1
        if ch == "\\":
            i = _read_escape(text, i + 1, number, out)
            continue
        out.append(ch)
        i += 1
    raise YamlSubsetError(number, "unterminated quoted scalar (multi-line strings are not supported)")


def _read_escape(text: str, i: int, number: int, out: list[str]) -> int:
    if i >= len(text):
        raise YamlSubsetError(number, "unterminated escape sequence")
    code = text[i]
    if code in _ESCAPES:
        out.append(_ESCAPES[code])
        return i + 1
    if code in _HEX_ESCAPES:
        width = _HEX_ESCAPES[code]
        digits = text[i + 1 : i + 1 + width]
        if len(digits) != width or not all(c in "0123456789abcdefABCDEF" for c in digits):
            raise YamlSubsetError(number, f"invalid escape '\\{code}{digits}'")
        code_point = int(digits, 16)
        if code_point > 0x10FFFF or 0xD800 <= code_point <= 0xDFFF:
            raise YamlSubsetError(number, f"escape '\\{code}{digits}' is not a valid character")
        out.append(chr(code_point))
        return i + 1 + width
    raise YamlSubsetError(number, f"unknown escape '\\{code}'")


def _parse_flow_sequence(text: str, number: int) -> list[Node]:
    items: list[Node] = []
    i = 1
    expect_item = True
    while i < len(text):
        ch = text[i]
        if ch == " ":
            i += 1
        elif ch == "]":
            _expect_end(text[i + 1 :], number)
            return items
        elif ch == ",":
            if expect_item:
                raise YamlSubsetError(number, "empty entry in flow sequence")
            expect_item = True
            i += 1
        elif not expect_item:
            raise YamlSubsetError(number, "expected ',' or ']' in flow sequence")
        elif ch in "\"'":
            value, i = _parse_quoted(text, i, number)
            items.append(value)
            expect_item = False
        elif ch in "[{":
            raise YamlSubsetError(number, "nested flow collections are not supported")
        else:
            end = i
            while end < len(text) and text[end] not in ",]":
                end += 1
            value = text[i:end].strip(" ")
            if (
                not value
                or _FLOW_PLAIN_FORBIDDEN.search(value)
                or ": " in value
                or " #" in value
                or value.endswith(":")
                or value[0] in _UNSUPPORTED_START
                or value[0] in "#:"
                or value.startswith("- ")
            ):
                raise YamlSubsetError(number, f"unsupported flow sequence item '{value}'")
            items.append(value)
            expect_item = False
            i = end
    raise YamlSubsetError(number, "unterminated flow sequence (multi-line flow sequences are not supported)")
