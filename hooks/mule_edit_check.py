"""Hook before and after an edit in a Mule 4 application: tell the agent which mule_lint findings are new.

Before the first edit of a session it saves the findings of the application, after each edit it compares. When the
schemas of the connectors are there (mule_schema.py), it also checks the edited files against them. Claude Code
and GitHub Copilot CLI send the same event names and "Edit" or "Write" as the tool, but the input differs: an object
with file_path (Claude Code) or path (Copilot), or, for Copilot's apply_patch, the text of the patch.

Copilot denies the edit when a hook before it fails, so the script always ends with 0 and is silent on every problem
of its own. MULE_AGENT_SKILLS_EDIT_CHECK=off switches it off.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mule_lint import Finding

SWITCH = "MULE_AGENT_SKILLS_EDIT_CHECK"
SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "mule-flows" / "scripts"
SUFFIXES = {".xml", ".dwl", ".yaml", ".yml", ".properties"}  # with pom.xml and mule-conventions.yaml
MAIN = ("src", "main", "mule")
# These rules run only when every configuration and property file can be read.
NEED_ALL_FILES = {"config-ref", "property", "autodiscovery-flow", "cache-invalidate-strategy"}
# These rules follow a config-ref, so they find nothing while its target does not exist.
FOLLOW_CONFIG_REF = {"http-timeout", "credentials-redirect", "kafka-poll-timeout"}
MAX_FINDINGS = 10
MAX_MESSAGE = 700
MAX_TEXT = 4000
SCHEMA_SECONDS = 6  # the hook itself has 10
KEPT_SECONDS = 7 * 24 * 3600

# The lines of an apply_patch text that name a file. The lines of the content start with "+", "-", " " or "@@".
_PATCH_FILE = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.MULTILINE)


def edited_files(data: dict[str, Any]) -> list[Path]:
    """The files that the edit adds, changes, deletes or renames (old and new name), without duplicates."""
    tool_input = data.get("tool_input")
    if isinstance(tool_input, str):
        names = _PATCH_FILE.findall(tool_input)
    elif isinstance(tool_input, dict):
        name = tool_input.get("file_path") or tool_input.get("path")
        names = [name] if isinstance(name, str) else []
    else:
        names = []
    return list(dict.fromkeys(_folder(data) / name for name in names))


def _folder(data: dict[str, Any]) -> Path:
    cwd = data.get("cwd")
    return Path(cwd) if isinstance(cwd, str) else Path()


def _application(file: Path) -> Path | None:
    """The Mule application of a file that the lint reads. Its src/main/mule may not exist before the first edit."""
    if file.suffix.lower() not in SUFFIXES and file.name != "mule-artifact.json":
        return None
    parts = file.parts
    inside = [i for i in range(1, len(parts) - len(MAIN)) if parts[i : i + len(MAIN)] == MAIN]
    app = Path(*parts[: inside[-1]]) if inside else None
    app = app or next((folder for folder in file.parents if folder.joinpath(*MAIN).is_dir()), None)
    if app is None or any(folder.name == "target" and (folder.parent / "pom.xml").is_file() for folder in file.parents):
        return None  # build output
    return app


def _states() -> Path | None:
    """The folder of the saved states, readable only by this user."""
    data = os.environ.get("CLAUDE_PLUGIN_DATA")
    user = os.getuid() if hasattr(os, "getuid") else None
    folder = Path(data) / "edit-check" if data else Path(tempfile.gettempdir()) / f"mule-agent-skills-{user or 'user'}"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    status = folder.lstat()
    private = user is None or (status.st_uid == user and not status.st_mode & 0o077)
    return folder if private and folder.is_dir() and not folder.is_symlink() else None


def _state_file(states: Path, session: str, app: Path) -> Path:
    return states / (hashlib.sha256(f"{session}\0{app}".encode()).hexdigest() + ".json")


def _load(path: Path) -> dict[str, Any] | None:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    known = isinstance(state, dict) and state.keys() == {"complete", "broken", "dangling", "findings", "schema"}
    return state if known else None


def _save(path: Path, state: dict[str, Any], *, replace: bool) -> None:
    """Write a temporary file and rename it: hooks of parallel edits can read and write the same state."""
    handle, name = tempfile.mkstemp(prefix=path.stem, suffix=".tmp", dir=path.parent)  # only for this user
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        json.dump(state, file)
    if replace or not path.exists():
        for wait in (0.02, 0.1, 0.3, 0.0):
            try:
                os.replace(name, path)
                return
            except PermissionError:  # noqa: PERF203  # Windows, while another hook has the file open
                time.sleep(wait)
    os.unlink(name)


def _delete_old(states: Path) -> None:
    for path in states.iterdir():
        if re.fullmatch(r"[0-9a-f]{64}(?:\.json|\w*\.tmp)", path.name) and not path.is_symlink():
            try:
                if path.stat().st_mtime < time.time() - KEPT_SECONDS:
                    path.unlink()
            except OSError:
                continue  # another hook deleted it


def _key(rule: str | None, subject: str) -> str:
    return f"{rule} {hashlib.sha256(subject.encode('utf-8', 'surrogatepass')).hexdigest()[:16]}"


class Check:
    """The findings of an application now. places: (file, rule and hash of the subject) -> the lines."""

    def __init__(self, app: Path) -> None:
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import mule_lint  # only for a file of a Mule application

        self.app, self.lint = app, mule_lint
        self.findings, self.complete = mule_lint.find_problems(app)
        # A test suite that cannot be read stops no rule for the application.
        self.broken = sorted(
            {f.file for f in self.findings if f.rule == "xml" and f.file and not f.file.startswith("src/test/")}
        )
        self.places: dict[tuple[str, str], list[int | None]] = {}
        for finding in self.findings:
            for file, subject, line in finding.keys:
                self.places.setdefault((file, _key(finding.rule, subject)), []).append(line)
        targets = {f"{file} {target}" for f in self.findings if f.rule == "config-ref" for file, target, _ in f.keys}
        self.dangling = sorted(_key("config-ref", target) for target in targets)
        # What the schemas refuse: told holds the errors of each checked file, waiting the edited files that were not
        # checked yet, because the schemas were not there.
        self.schema: dict[str, Any] = {"told": {}, "waiting": []}

    def state(self) -> dict[str, Any]:
        """What to save: rules, hashes and counts, no text of the application."""
        saved: dict[str, dict[str, int]] = {}
        for (file, key), lines in self.places.items():
            saved.setdefault(file, {})[key] = len(lines)
        return {
            "complete": self.complete,
            "broken": self.broken,
            "dangling": self.dangling,
            "findings": saved,
            "schema": self.schema,
        }

    def next_state(self, before: dict[str, Any]) -> dict[str, Any]:
        """The state after this check. Findings can be missing only because their rules had nothing to check: every
        rule while fewer files can be read than before, the rules that follow a config-ref while more targets are
        missing than before. Those findings stay, with the marks of the last better check."""
        now = self.state()
        less, dangling = self._reads_less(before), bool(set(self.dangling) - set(before["dangling"]))
        if less or dangling:
            for file, keys in before["findings"].items():
                for key, count in keys.items():
                    if less or key.split()[0] in FOLLOW_CONFIG_REF:
                        known = now["findings"].setdefault(file, {})
                        known[key] = max(count, known.get(key, 0))
        if less:
            now.update(complete=before["complete"], broken=before["broken"])
        if dangling:
            now["dangling"] = before["dangling"]
        return now

    def check_schemas(self, before: dict[str, Any] | None, edited: set[str], shown_app: str) -> list[tuple[bool, str]]:
        """(True, text) of each error against the schemas that was not told yet, in the edited files and in those that
        still wait for the schemas."""
        import mule_schema

        old = before["schema"] if before else self.schema
        self.schema = {"told": dict(old["told"]), "waiting": list(old["waiting"])}
        waiting = {file for file in edited | set(old["waiting"]) if _has_schema(file) and (self.app / file).is_file()}
        if not waiting:
            return []
        self.schema["waiting"] = sorted(waiting)
        incomplete = bool(mule_schema.missing(self.app))
        if incomplete:
            prepare_schemas(self.app)
        try:
            found = mule_schema.check(self.app, [self.app / file for file in sorted(waiting)], SCHEMA_SECONDS)
        except (mule_schema.SchemaError, OSError):
            return []
        if found is None:
            return []
        if not incomplete:  # else check these files again when every schema is there
            self.schema["waiting"] = []
        lint = {(f.file, f.line) for f in self.findings if f.rule in ("schema", "xml")}  # its advice is better
        shown = []
        for file in sorted(waiting):
            errors = [(line, text) for path, line, text in found if path == self.app / file]
            told = Counter(old["told"].get(file, []))
            # An error that the lint also reports on that line can hide another one, so it does not count as told.
            errors = [(line, text) for line, text in errors if (file, line) not in lint]
            self.schema["told"][file] = [_key("schema", text) for _, text in errors]
            for line, text in errors:
                key = _key("schema", text)
                told[key] -= 1
                if told[key] < 0:
                    shown.append((True, f"error {shown_app}{file}:{line} [schema] {text[:MAX_MESSAGE]}"))
        return shown

    def _reads_less(self, before: dict[str, Any]) -> bool:
        """Fewer files than before."""
        return bool(set(self.broken) - set(before["broken"])) or (before["complete"] and not self.complete)

    def _reads_more(self, before: dict[str, Any]) -> bool:
        """More files than before, so some rules can run for the first time."""
        more = set(before["broken"]) - set(self.broken) or (self.complete and not before["complete"])
        return bool(more) and not self._reads_less(before)

    def report(self, before: dict[str, Any] | None, edited: set[str], shown_app: str) -> list[tuple[bool, str]]:
        """(is an error, text) of each finding that the state before does not have. Without a state, and for a file
        that still cannot be read after its edit, only the finding that says so."""
        # A finding of a file that is gone, such as a renamed one, is not new in another file.
        gone: Counter[str] = Counter()
        for file, keys in (before["findings"] if before else {}).items():
            if file and "!/" not in file and not (self.app / file).is_file():
                gone.update(keys)
        first_time = before is not None and self._reads_more(before)
        shown = []
        done: set[tuple[str, str]] = set()
        for finding in self.findings:
            new: dict[tuple[str, str], tuple[str, int]] = {}  # place: its subject, the count before
            for file, subject, _ in finding.keys:
                place = (file, _key(finding.rule, subject))
                if before is None or place in done:
                    continue
                old = first_time and finding.rule in NEED_ALL_FILES
                if old and ((file or finding.file) not in edited or (not file and len(finding.keys) > 1)):
                    continue  # this rule could not run before, so the finding may be older than the edit
                count = before["findings"].get(file, {}).get(place[1], 0)
                moved = min(gone[place[1]], max(0, len(self.places[place]) - count))
                gone[place[1]] -= moved
                if len(self.places[place]) > count + moved:
                    new[place] = subject, count
            if new or finding.unreadable in edited:
                done |= set(new)
                shown.append((finding, new))
        for finding, _ in shown:
            if len(finding.message) > MAX_MESSAGE:
                finding.message = finding.message[:MAX_MESSAGE] + "..."
        self.lint.point_to_references([finding for finding, _ in shown])
        return [(finding.severity == "error", self._text(finding, new, shown_app)) for finding, new in shown]

    def _text(self, finding: Finding, new: dict[tuple[str, str], tuple[str, int]], shown_app: str) -> str:
        where = [
            f"{shown_app}{place[0]}:{','.join(str(line) for line in self.places[place])}" for place in new if place[0]
        ]
        first = f"{shown_app}{finding.file}" + (f":{finding.line}" if finding.line else "")
        if not where or finding.line is None:
            where = [first]
        listed = " ".join(where[:3]) + (" ..." if len(where) > 3 else "")
        note = ""
        if len({subject for _, subject, _ in finding.keys}) > 1:  # one finding for many names: which are new
            names = [subject for subject, _ in new.values()]
            note = f"New: {', '.join(names[:10])}{' ...' if len(names) > 10 else ''}. "
        elif len(new) == 1 and next(iter(new.values()))[1]:
            [(place, (_, count))] = new.items()
            note = f"({len(self.places[place])} places in this file, {count} before) "
        return f"{finding.severity} {listed} [{finding.rule}] {note}{finding.message}"


def _has_schema(file: str) -> bool:
    return file.endswith(".xml") and file.startswith(("src/main/mule/", "src/test/munit/"))


def prepare_schemas(app: Path) -> None:
    """Generate the schemas of the application in a process that outlives the hook."""
    options: dict[str, Any] = {"start_new_session": True}
    if os.name == "nt":
        options = {"creationflags": 0x00000008 | 0x00000200}  # DETACHED_PROCESS, CREATE_NEW_PROCESS_GROUP
    with contextlib.suppress(OSError):
        subprocess.Popen(  # noqa: S603  # the plugin's own script with the Python of this hook
            [sys.executable, str(SCRIPTS / "mule_schema.py"), "prepare", "--project", str(app)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **options,
        )


def _message(found: list[tuple[bool, str]]) -> str:
    """The text for the agent: errors first, at most MAX_FINDINGS findings and MAX_TEXT characters."""
    if not found:
        return ""
    one = len(found) == 1
    lines = [
        f"mule_lint: {len(found)} new finding{'' if one else 's'} since the last check. "
        f"Fix {'it' if one else 'them'}, unless your next edit does."
    ]
    ordered = [text for _, text in sorted(found, key=lambda item: not item[0])]
    for text in ordered[:MAX_FINDINGS]:
        if sum(map(len, lines)) + len(lines) + len(text) > MAX_TEXT - 60:
            break
        lines.append(text)
    left = len(ordered) - len(lines) + 1
    if left:
        lines.append(f"and {left} more: run mule_lint.py and mule_schema.py check to see them.")
    return "\n".join(lines)


def check_edit(data: dict[str, Any]) -> str:
    """Save the state before the first edit, or compare after an edit; return the text for the agent."""
    event, session = data.get("hook_event_name"), data.get("session_id")
    if event not in ("PreToolUse", "PostToolUse") or not session or not isinstance(session, str):
        return ""
    apps: dict[Path, set[str]] = {}  # application: its edited files
    above: list[Path] = []  # a conventions file above the applications
    for file in (path.resolve() for path in edited_files(data)):
        app = _application(file)
        if app:
            apps.setdefault(app, set()).add(file.relative_to(app).as_posix())
        elif file.name == "mule-conventions.yaml":
            above.append(file.parent)
    states = _states() if apps or above else None
    if states is None:
        return ""
    if event == "PreToolUse":
        for app in apps:
            path = _state_file(states, session, app)
            if not path.exists():
                exists = app.joinpath(*MAIN).is_dir()
                state = (
                    Check(app).state()
                    if exists
                    else {
                        "complete": True,
                        "broken": [],
                        "dangling": [],
                        "findings": {},
                        "schema": {"told": {}, "waiting": []},
                    }
                )
                _save(path, state, replace=False)
                _delete_old(states)
        return ""
    for folder in above:  # only the applications of this session: checking every one would take too long
        for child in (path.resolve() for path in folder.iterdir()):
            if child.joinpath(*MAIN).is_dir() and _state_file(states, session, child).exists():
                apps.setdefault(child, set())
    cwd = _folder(data).resolve()
    found = []
    for app, edited in apps.items():
        if not app.joinpath(*MAIN).is_dir():
            continue  # the edit deleted the last configuration file
        path = _state_file(states, session, app)
        before, check = _load(path), Check(app)
        shown_app = "" if app == cwd else (app.relative_to(cwd) if cwd in app.parents else app).as_posix() + "/"
        refused = check.check_schemas(before, edited, shown_app)
        _save(path, check.next_state(before) if before else check.state(), replace=True)
        found += check.report(before, edited, shown_app) + refused
    return _message(found)


def main() -> int:
    try:
        text = "" if os.environ.get(SWITCH, "").strip().lower() == "off" else check_edit(json.load(sys.stdin.buffer))
        if text:
            output = {
                "additionalContext": text,  # Copilot CLI
                "hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text},  # Claude Code
            }
            sys.stdout.write(json.dumps(output) + "\n")
    except (Exception, SystemExit):  # noqa: S110  # SystemExit: a Python that is too old for mule_lint
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
