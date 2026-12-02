"""Fail when a repository file contains a private identifier.

The repository will become public, so client names, internal host names and
personal data must never enter it. The terms live outside the repository, one
per line ('#' starts a comment), in the file named by MULESOFT_SKILLS_DENYLIST
or in ~/.config/mulesoft-skills/denylist.txt.

The check covers the whole git work tree, from wherever it runs: the paths and
contents of tracked files and of untracked files that are not ignored, the
targets of symbolic links. Every file is read as UTF-8. A file that starts with
a UTF-16 or UTF-32 byte order mark is also decoded with every encoding that
mark fits (FF FE 00 00 fits both UTF-32-LE and UTF-16-LE). Any other file is
also decoded as UTF-16 and UTF-32 in both byte orders and at every alignment,
because it may be text without a byte order mark, which need not contain NUL
bytes, or a binary with embedded strings. Those extra views can, rarely, report
a term that is not really there; the check prefers a false alarm to a miss.
It does not cover commit messages or history. Terms match as whole words,
ignoring case. Without a list the check passes with a notice, so public CI can
run it.

Exit codes: 0 clean or no list, 1 private identifiers found, 2 not a git work tree.
"""

from __future__ import annotations

import codecs
import os
import re
import subprocess  # runs git only, with fixed arguments
import sys
from pathlib import Path

DENYLIST_ENV = "MULESOFT_SKILLS_DENYLIST"
DEFAULT_DENYLIST = Path("~/.config/mulesoft-skills/denylist.txt")
# Longest byte order marks first, because the UTF-32-LE mark starts with the UTF-16-LE one.
BYTE_ORDER_MARKS = (
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)
WIDE_ENCODINGS = (("utf-16-le", 2), ("utf-16-be", 2), ("utf-32-le", 4), ("utf-32-be", 4))


def denylist_path() -> Path:
    return Path(os.environ.get(DENYLIST_ENV, str(DEFAULT_DENYLIST))).expanduser()


def read_terms(path: Path) -> list[str]:
    terms = []
    for line in path.read_text(encoding="utf-8").splitlines():
        term = line.split("#", 1)[0].strip()
        if term:
            terms.append(term)
    return terms


def pattern_for(terms: list[str]) -> re.Pattern[str]:
    alternatives = "|".join(re.escape(term) for term in sorted(terms, key=len, reverse=True))
    # A word is a run of letters and digits in any script; "_" and punctuation separate words.
    return re.compile(rf"(?<![^\W_])(?:{alternatives})(?![^\W_])", re.IGNORECASE)


def _git(cwd: Path, *args: str) -> bytes:
    return subprocess.run(  # noqa: S603  # fixed git arguments, no shell
        ["git", *args],  # noqa: S607
        cwd=cwd,
        capture_output=True,
        check=True,
    ).stdout


def work_tree_root(cwd: Path) -> Path:
    # Remove only the line terminator: a trailing space can be part of the path.
    return Path(_git(cwd, "rev-parse", "--show-toplevel").decode("utf-8").removesuffix("\n"))


def repository_files(root: Path) -> list[str]:
    output = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return sorted({name for name in output.decode("utf-8").split("\0") if name})


def find_hits(root: Path, pattern: re.Pattern[str]) -> list[str]:
    hits = []
    for name in repository_files(root):
        match = pattern.search(name)
        if match:
            hits.append(f"{name}: path contains '{match.group(0)}'")
        path = root / name
        if path.is_symlink():
            # Git stores the link target as the content of a symbolic link.
            match = pattern.search(os.readlink(path))
            if match:
                hits.append(f"{name}: link target contains '{match.group(0)}'")
            continue
        if not path.is_file():
            continue
        data = path.read_bytes()
        for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), start=1):
            match = pattern.search(line)
            if match:
                hits.append(f"{name}:{number}: contains '{match.group(0)}'")
        for encoding, text in wide_views(data):
            match = pattern.search(text)
            if match:
                hits.append(f"{name}: {encoding} text contains '{match.group(0)}'")
                break
    return hits


def wide_views(data: bytes) -> list[tuple[str, str]]:
    """Return the UTF-16 and UTF-32 readings of a file that the UTF-8 view cannot show."""
    marked = [
        (encoding, data[len(mark) :].decode(encoding, errors="replace"))
        for mark, encoding in BYTE_ORDER_MARKS
        if data.startswith(mark)
    ]
    if marked:
        return marked
    views = []
    for encoding, width in WIDE_ENCODINGS:
        for offset in range(width):
            chunk = data[offset:]
            chunk = chunk[: len(chunk) - len(chunk) % width]
            views.append((encoding, chunk.decode(encoding, errors="replace")))
    return views


def main() -> int:
    path = denylist_path()
    if not path.is_file():
        sys.stderr.write(f"notice: no private identifier list at {path}; check skipped\n")
        return 0
    terms = read_terms(path)
    if not terms:
        sys.stderr.write(f"notice: {path} holds no terms; check skipped\n")
        return 0
    try:
        hits = find_hits(work_tree_root(Path.cwd()), pattern_for(terms))
    except (subprocess.CalledProcessError, FileNotFoundError) as err:
        sys.stderr.write(f"error: cannot list repository files with git ({err})\n")
        return 2
    for hit in hits:
        sys.stderr.write(f"{hit}\n")
    if hits:
        sys.stderr.write(f"error: {len(hits)} private identifier(s) found\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
