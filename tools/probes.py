"""Run the probes in probes/ and compare each result with what its probe.json expects.

Usage:
    python3 tools/probes.py [NAME ...] [--maven MVN] [--runtime VERSION] [--munit VERSION] [--json]

A probe is a small Mule application in probes/NAME with a probe.json:

- ``check``: ``munit`` runs shared/scripts/munit_run.py, ``validate`` runs shared/scripts/mule_validate.py;
- ``options``: more options for that script, such as ``--check-all-flows``;
- ``status``: the status the script must report (``passed`` when every MUnit assertion holds);
- ``findings``: texts that must each appear in the message or file of one of the script's findings;
- ``needs`` (optional): host:port of a service the probe needs, such as a Kafka broker. When nothing answers there,
  the probe is "not run";
- ``description`` and ``claims``: what the probe checks and which files state it.

Each probe runs offline in a temporary copy, so no build output stays in the repository. Maven must find every
artifact in the local repository, including the Mule EE runtime for a probe that needs it. CI never runs probes.

--runtime and --munit run the probes on other versions: they replace the ``app.runtime`` and
``munit.version`` properties in the copy of each probe's pom.xml. A probe whose pom.xml lacks the property
keeps its own version. The expected results stay the same, so a mismatch shows a behaviour that changed.

A probe whose script reports ``environment`` (for example an artifact missing from the local repository) is
"not run", not a mismatch. Output: one line per probe, or JSON with --json. Exit codes: 0 no probe differed,
1 a probe did not match, 2 usage error, 3 no probe ran, for example because --maven names no executable. Standard
library only.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PROBES = ROOT / "probes"
SCRIPTS = {"munit": "munit_run.py", "validate": "mule_validate.py"}
TIMEOUT = 1800  # seconds for one probe; the first EE start can be slow


class ProbeError(Exception):
    """A probe folder or its probe.json cannot be used."""


def load(folder: Path) -> dict[str, Any]:
    try:
        spec = json.loads((folder / "probe.json").read_text(encoding="utf-8"))
    except OSError as err:
        raise ProbeError(f"{folder.name}: no probe.json") from err
    except ValueError as err:
        raise ProbeError(f"{folder.name}: probe.json is not valid JSON") from err
    if not isinstance(spec, dict) or spec.get("check") not in SCRIPTS or not isinstance(spec.get("status"), str):
        raise ProbeError(f"{folder.name}: probe.json needs check (munit or validate) and status")
    needs = spec.get("needs")
    if needs is not None and not (isinstance(needs, str) and re.fullmatch(r"[^\s:]+:[0-9]{1,5}", needs)):
        raise ProbeError(f"{folder.name}: needs must be host:port")
    return spec


def command(spec: dict[str, Any], project: Path, maven: str | None) -> list[str]:
    script = ROOT / "shared" / "scripts" / SCRIPTS[spec["check"]]
    return [
        sys.executable,
        str(script),
        "--project",
        str(project),
        "--offline",
        *(["--maven", maven] if maven else []),
        *[str(option) for option in spec.get("options") or []],
    ]


def compare(spec: dict[str, Any], result: dict[str, Any]) -> list[str]:
    """What differs between the expected and the reported result; empty when they match."""
    problems = []
    if result.get("status") != spec["status"]:
        problems.append(f"status {result.get('status')}, expected {spec['status']}")
    findings = result.get("findings") or []
    if problems:  # a failure that comes only sometimes cannot be explained later without its message
        errors = [finding for finding in findings if finding.get("severity") != "warning"]
        problems += [" ".join(str(finding.get("message", "")).split())[:500] for finding in errors[:3]]
    texts = [f"{finding.get('message', '')} {finding.get('file') or ''}" for finding in findings]
    problems += [
        f"no finding names {text!r}" for text in spec.get("findings") or [] if not any(text in t for t in texts)
    ]
    return problems


def run_probe(folder: Path, maven: str | None, versions: dict[str, str] | None = None) -> dict[str, Any]:
    spec = load(folder)
    if spec.get("needs") and not reachable(spec["needs"]):
        problems = [f"nothing answers on {spec['needs']}"]
        return {"probe": folder.name, "matched": None, "status": None, "problems": problems}
    with tempfile.TemporaryDirectory(prefix="mule-probe-") as temp:
        project = Path(temp) / folder.name
        shutil.copytree(folder, project, ignore=shutil.ignore_patterns("target", "probe.json"))
        set_versions(project / "pom.xml", versions or {})
        stdout = run_script(command(spec, project, maven))
    if stdout is None:
        return {"probe": folder.name, "matched": False, "status": None, "problems": [f"no result after {TIMEOUT} s"]}
    try:
        result = json.loads(stdout)
    except ValueError:
        return {"probe": folder.name, "matched": False, "status": None, "problems": ["the script printed no JSON"]}
    if result.get("status") == "environment" and spec["status"] != "environment":
        # Not a different behaviour: this machine could not run the probe, for example an artifact is missing offline.
        reasons = [str(finding.get("message", ""))[:200] for finding in result.get("findings") or []]
        return {"probe": folder.name, "matched": None, "status": "environment", "problems": reasons}
    problems = compare(spec, result)
    return {"probe": folder.name, "matched": not problems, "status": result.get("status"), "problems": problems}


def reachable(address: str) -> bool:
    """Whether something accepts connections on host:port."""
    host, _, port = address.rpartition(":")
    try:
        with socket.create_connection((host, int(port)), timeout=1):
            return True
    except (OSError, OverflowError):  # OverflowError: a port above 65535
        return False


def set_versions(pom: Path, versions: dict[str, str]) -> None:
    """Replace the given properties, such as app.runtime, in a probe's pom.xml; a missing property stays absent."""
    if not versions:
        return
    text = pom.read_text(encoding="utf-8")
    for name, value in versions.items():
        text = re.sub(rf"<{re.escape(name)}>[^<]*</{re.escape(name)}>", f"<{name}>{value}</{name}>", text)
    pom.write_text(text, encoding="utf-8")


def run_script(arguments: list[str]) -> str | None:
    """The script's standard output, or None when it ran out of time; then Maven and Mule are stopped too."""
    process = subprocess.Popen(  # noqa: S603  # our own scripts with fixed options
        arguments, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True
    )
    try:
        stdout, _ = process.communicate(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        return None
    return stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the probes and compare them with probe.json.")
    parser.add_argument("names", nargs="*", help="probe folders to run (default: all)")
    parser.add_argument("--maven", help="Maven executable for the scripts (default: their own choice)")
    parser.add_argument("--runtime", help="Mule runtime version for the probes (the app.runtime property)")
    parser.add_argument("--munit", help="MUnit version for the probes (the munit.version property)")
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)
    if args.maven and not shutil.which(args.maven):
        sys.stderr.write(f"error: --maven: no executable {args.maven}, so no probe can run\n")
        return 3
    folders = sorted(p for p in PROBES.iterdir() if (p / "probe.json").is_file()) if not args.names else []
    for name in args.names:
        folder = PROBES / name
        if not (folder / "probe.json").is_file():
            parser.error(f"no probe named {name}")
        folders.append(folder)
    try:
        versions = {k: v for k, v in (("app.runtime", args.runtime), ("munit.version", args.munit)) if v}
        if any(not re.fullmatch(r"[0-9A-Za-z.\-]+", value) for value in versions.values()):
            parser.error("--runtime and --munit take a version such as 4.11.4")
        reports = [run_probe(folder, args.maven, versions) for folder in folders]
    except ProbeError as err:
        parser.error(str(err))
    if args.json:
        sys.stdout.write(json.dumps(reports, indent=2) + "\n")
    else:
        for report in reports:
            mark = {True: "match", False: "DIFFERS", None: "not run"}[report["matched"]]
            detail = f": {'; '.join(report['problems'])}" if report["problems"] else ""
            sys.stdout.write(f"{mark} {report['probe']} ({report.get('status')}){detail}\n")
    if any(report["matched"] is False for report in reports):
        return 1
    return 0 if any(report["matched"] for report in reports) else 3


if __name__ == "__main__":
    sys.exit(main())
