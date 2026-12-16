"""Grade a candidate solution of an evaluation task and print the result as JSON.

Usage:
    python3 tools/eval_grade.py --task evals/tasks/ID --candidate DIR [--overlay] [--maven PATH]
    python3 tools/eval_grade.py --task evals/tasks/ID --self-test [--maven PATH]

The grader never trusts the candidate's build or tests. It builds a fresh
grading copy from the task's clean starter, takes from the candidate only the
application files under src/main (the API specification excepted), adds the
hidden MUnit suites and runs only those, offline. A candidate is a full
workspace by default; with --overlay it holds only the files it changes.

A candidate succeeds when the application builds (mule_validate is not
"errors"), every expected hidden test runs and passes, and no protected file
was changed. Lint findings are reported but do not decide the result.

--self-test grades the starter (must fail) and every solution listed in
task.json against its expected result, to prove that the hidden tests work.

Two optional task keys serve tasks about the project setup. "graded_files"
names root files that the grading copy takes from the candidate as well:
"pom.xml", "mule-artifact.json" or both, never a protected path. A candidate
build that fails then fails the grade, like a broken flow. "environments" is a
list of property sets, such as {"mule.env": "prod"}: the hidden tests run once
with each set, passed as -D options, which win over the pom and over
global-property elements, and every run must pass every expected test. The
result then also lists each run under "runs".

A task with "grading": "tests" asks the agent to write MUnit tests, so the
candidate's tests are graded instead. The grading copy takes from the candidate
only src/test/munit and src/test/resources; the application always comes from
the starter, which is correct. The candidate succeeds when (1) its tests run
and pass on that application with every flow started, at least "min_tests" of
them, none skipped and none disabled with ignore="true", with the coverage of
"min_coverage" when the task sets it, (2) its tests kill every mutant: a copy
of the application with one planted bug (task folder mutants/<name>/, an
overlay), killed when at least one test fails or ends in an error, and (3) no
protected file changed. A coverage limit alone never kills a mutant. A run that
ends as "environment" (Maven, a port in use) makes the grade "graded": false;
grade again instead of counting it. --self-test for such a task also checks
that every mutant passes the Maven validation and that the solution named in
"weak_solution" passes on the application but kills no mutant, which proves
that the mutants change behaviour rather than break the start.

Exit codes: 0 success (or a passing self-test), 1 failure, 2 usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import mule_lint
import mule_validate
import munit_run

GRADED_ROOTS = ("src/main/mule", "src/main/resources")
PROJECT_FILES = ("pom.xml", "mule-artifact.json")
SPEC_ROOT = "src/main/resources/api"
TEST_ROOTS = ("src/test/munit", "src/test/resources")
MUNIT = "{http://www.mulesoft.org/schema/mule/munit}"


def _digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _files(root: Path) -> dict[str, Path]:
    return {p.relative_to(root).as_posix(): p for p in sorted(root.rglob("*")) if p.is_file()} if root.is_dir() else {}


def changed_protected(task: dict[str, Any], task_dir: Path, candidate: Path) -> list[str]:
    """Return the protected paths whose content differs from the starter (full workspaces only)."""
    starter = task_dir / "starter"
    changed = []
    for protected in task["protected_paths"]:
        if protected.endswith("/"):
            before, after = _files(starter / protected), _files(candidate / protected)
            names = sorted(set(before) | set(after))
            changed += [protected + n for n in names if _digest(before.get(n, Path())) != _digest(after.get(n, Path()))]
        elif _digest(starter / protected) != _digest(candidate / protected):
            changed.append(protected)
    return changed


def _in_spec(relative: str) -> bool:
    """Whether a path relative to the project lies in the API specification folder (not merely starts like it)."""
    return Path(relative).parts[: len(Path(SPEC_ROOT).parts)] == Path(SPEC_ROOT).parts


def graded_files(task: dict[str, Any]) -> list[str]:
    """The root files a task grades from the candidate; a protected or unknown name is a task error."""
    names = list(task.get("graded_files", []))
    wrong = [n for n in names if n not in PROJECT_FILES or n in task["protected_paths"]]
    if wrong:
        raise ValueError(f"graded_files must name unprotected files of {', '.join(PROJECT_FILES)}: {', '.join(wrong)}")
    return names


def build_grading_copy(
    task_dir: Path, candidate: Path, target: Path, *, overlay: bool, project_files: list[str] | None = None
) -> None:
    """Starter + the candidate's application (and graded root) files + the hidden suites, in a fresh folder."""
    shutil.copytree(task_dir / "starter", target)
    for name in project_files or []:
        if (candidate / name).is_file():
            shutil.copy2(candidate / name, target / name)
        elif not overlay:
            (target / name).unlink(missing_ok=True)  # deleted by the candidate
    for root in GRADED_ROOTS:
        if not overlay:
            # A full workspace replaces the starter's files, so a file the candidate deleted is gone too.
            for name in _files(target / root):
                if not _in_spec(f"{root}/{name}"):
                    (target / root / name).unlink()
        for name, source in _files(candidate / root).items():
            destination = target / root / name
            if _in_spec(f"{root}/{name}"):
                continue  # the API specification always comes from the starter
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    shutil.copytree(task_dir / "hidden", target, dirs_exist_ok=True)


def build_tests_copy(task_dir: Path, candidate: Path, target: Path, *, overlay: bool, mutant: str | None) -> None:
    """Starter + the candidate's test files (+ one mutant of the application), in a fresh folder."""
    shutil.copytree(task_dir / "starter", target)
    for root in TEST_ROOTS:
        if not overlay:
            for name in _files(target / root):
                (target / root / name).unlink()
        for name, source in _files(candidate / root).items():
            destination = target / root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    if mutant is not None:
        shutil.copytree(task_dir / "mutants" / mutant, target, dirs_exist_ok=True)


def disabled_tests(project: Path) -> list[str]:
    """Suites and tests switched off with ignore="true"; a file that cannot be parsed fails the MUnit run anyway."""
    found: list[str] = []
    for path in sorted((project / "src" / "test" / "munit").rglob("*.xml")):
        try:
            root = ET.parse(path).getroot()  # noqa: S314  # the candidate's own test files, read only
        except (OSError, ET.ParseError):
            continue
        found.extend(
            f"{path.relative_to(project).as_posix()}: {element.get('name')}"
            for element in root.iter()
            if element.tag in (MUNIT + "config", MUNIT + "test") and element.get("ignore", "").strip().lower() == "true"
        )
    return found


def _killed(tests: dict[str, Any]) -> str:
    """Whether a mutant run shows a failing test: a coverage limit or a Maven problem never kills a mutant.

    A run without test results proves neither a kill nor a survival (the tests passed on the correct
    application, and the self-test proves that each mutant starts), so it is not graded and runs again.
    """
    counts = tests["tests"]
    if tests["status"] == "environment" or not counts or counts["tests"] - counts["skipped"] <= 0:
        return "environment"
    return "killed" if counts["failures"] + counts["errors"] > 0 else "survived"


def _coverage_ok(task: dict[str, Any], tests: dict[str, Any]) -> bool:
    if task.get("min_coverage") is None:
        return True
    coverage = tests.get("coverage")
    return bool(
        coverage
        and not coverage["selected_tests_only"]
        and not coverage["below_limit"]
        and coverage["application_percent"] is not None
        and coverage["application_percent"] >= task["min_coverage"]
    )


def grade_tests(
    task: dict[str, Any], task_dir: Path, candidate: Path, maven: list[str], *, overlay: bool
) -> dict[str, Any]:
    """Grade the candidate's MUnit tests: on the correct application, then on each mutant."""
    protected = [] if overlay else changed_protected(task, task_dir, candidate)
    mutants: dict[str, str] = dict.fromkeys(task["mutants"], "not run")
    with tempfile.TemporaryDirectory(prefix="mulesoft-eval-") as folder:
        work = Path(folder) / "app"
        build_tests_copy(task_dir, candidate, work, overlay=overlay, mutant=None)
        lint = mule_lint.lint(work)
        disabled = disabled_tests(work)
        try:
            validate = mule_validate.validate(work, maven, offline=True)
            tests = munit_run.run_tests(work, maven, offline=True, check_all_flows=True, test=None)
        except mule_validate.MavenEnvironmentError as err:
            validate = {"status": "environment", "complete": False}
            tests = {"status": "environment", "tests": None, "coverage": None, "findings": [{"message": str(err)}]}
        counts = tests["tests"] or {}
        executed = counts.get("tests", 0) - counts.get("skipped", 0)
        passed = (
            validate["status"] not in ("errors", "environment")
            and tests["status"] == "passed"
            and executed >= task["min_tests"]
            and not counts.get("skipped", 0)
            and not disabled
            and _coverage_ok(task, tests)
        )
        environment = "environment" in (validate["status"], tests["status"])
        if passed:
            for name in task["mutants"]:
                target = Path(folder) / f"mutant-{name}"
                build_tests_copy(task_dir, candidate, target, overlay=overlay, mutant=name)
                try:
                    run = munit_run.run_tests(target, maven, offline=True, check_all_flows=False, test=None)
                except mule_validate.MavenEnvironmentError:
                    run = {"status": "environment", "tests": None}
                mutants[name] = _killed(run)
    environment = environment or "environment" in mutants.values()
    killed = sum(1 for state in mutants.values() if state == "killed")
    return {
        "task": task["id"],
        "grading": "tests",
        "graded": not environment,
        "success": passed and killed == len(mutants) and not protected and not environment,
        "protected_changes": protected,
        "lint": {"status": lint["status"], "findings": [f["rule"] + ": " + f["message"] for f in lint["findings"]]},
        "validate": {"status": validate["status"], "complete": validate["complete"]},
        "tests": {
            "status": tests["status"],
            "counts": tests["tests"],
            "findings": [f["message"] for f in tests["findings"]],
        },
        "reference_passed": passed,
        "disabled_tests": disabled,
        "coverage": tests.get("coverage"),
        "mutants": mutants,
        "mutants_killed": killed,
        "mutants_total": len(mutants),
        # The count metric: mutants killed; none when the tests fail on the correct application or a protected file
        # changed.
        "score": {"passed": killed if passed and not environment and not protected else 0, "total": len(mutants)},
    }


def grade(task_dir: Path, candidate: Path, maven: list[str], *, overlay: bool) -> dict[str, Any]:
    task = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    if task.get("grading") == "tests":
        if "graded_files" in task or "environments" in task:
            raise ValueError("graded_files and environments apply to hidden-test tasks, not to grading: tests")
        return grade_tests(task, task_dir, candidate, maven, overlay=overlay)
    protected = [] if overlay else changed_protected(task, task_dir, candidate)
    environments: list[dict[str, str] | None] = list(task.get("environments") or [None])
    runs: list[dict[str, Any]] = []
    aborted: str | None = None
    with tempfile.TemporaryDirectory(prefix="mulesoft-eval-") as folder:
        work = Path(folder) / "app"
        build_grading_copy(task_dir, candidate, work, overlay=overlay, project_files=graded_files(task))
        lint = mule_lint.lint(work)
        try:
            validate = mule_validate.validate(work, maven, offline=True)
        except mule_validate.MavenEnvironmentError as err:
            # Maven could not run: record it as a failed grade with its cause, never as a crash.
            validate = {"status": "environment", "complete": False}
            aborted = str(err)
        try:
            for properties in [] if aborted else environments:
                # All flows start, as in a deployment: the grading copy supplies every property and local service,
                # so a flow the hidden tests never call still fails the grade when it cannot initialize.
                options: dict[str, Any] = {} if properties is None else {"properties": dict(properties)}
                pattern = task["hidden_test_prefix"] + ".*"
                runs.append(
                    munit_run.run_tests(work, maven, offline=True, check_all_flows=True, test=pattern, **options)
                )
        except mule_validate.MavenEnvironmentError as err:
            # Maven could not run: record it as a failed grade with its cause, never as a crash.
            runs.append({"status": "environment", "tests": None, "findings": [{"message": str(err)}]})
    passed = [_all_hidden_passed(task, run) for run in runs]
    success = (
        validate["status"] not in ("errors", "environment")
        and len(runs) == len(environments)
        and all(passed)
        and not protected
    )
    # The first run that failed explains the grade; when all passed, any run does. No run when validation aborted.
    tests = next(
        (run for run, ok in zip(runs, passed) if not ok),
        runs[-1] if runs else {"status": "environment", "tests": None, "findings": [{"message": aborted}]},
    )
    score = hidden_score(task, validate, runs, len(environments))
    result: dict[str, Any] = {
        "task": task["id"],
        # A machine problem (Maven, a port in use) says nothing about the candidate: grade again, do not count.
        "graded": "environment" not in (validate["status"], *(run["status"] for run in runs)),
        "success": success,
        "score": {"passed": 0, "total": score["total"]} if protected else score,
        "protected_changes": protected,
        "lint": {"status": lint["status"], "findings": [f["rule"] + ": " + f["message"] for f in lint["findings"]]},
        "validate": {"status": validate["status"], "complete": validate["complete"]},
        "tests": {
            "status": tests["status"],
            "counts": tests["tests"],
            "findings": [f["message"] for f in tests["findings"]],
        },
    }
    if task.get("environments"):
        result["runs"] = [
            {
                "mule.env": (properties or {}).get("mule.env"),
                "properties": sorted(properties or {}),
                "status": run["status"],
                "counts": run["tests"],
                "passed": ok,
            }
            for properties, run, ok in zip(environments, runs, passed)
        ]
    return result


def hidden_score(
    task: dict[str, Any], validate: dict[str, Any], runs: list[dict[str, Any]], environments: int
) -> dict[str, int]:
    """The count metric of a hidden-test task: hidden tests that passed, over every property set.

    A build that fails validation scores 0. A run that did not report counts, such as an application that did not
    start, adds 0. The total is expected_hidden_tests times the number of property sets.
    """
    total = task["expected_hidden_tests"] * environments
    if validate["status"] in ("errors", "environment"):
        return {"passed": 0, "total": total}
    passed = 0
    for run in runs:
        counts = run.get("tests") or {}
        ran = counts.get("tests", 0) - counts.get("errors", 0) - counts.get("failures", 0) - counts.get("skipped", 0)
        passed += min(max(ran, 0), task["expected_hidden_tests"])
    return {"passed": passed, "total": total}


def _all_hidden_passed(task: dict[str, Any], run: dict[str, Any]) -> bool:
    counts = run["tests"] or {}
    executed = counts.get("tests", 0) - counts.get("skipped", 0)
    return bool(run["status"] == "passed" and executed == task["expected_hidden_tests"])


def self_test(task_dir: Path, maven: list[str]) -> dict[str, Any]:
    task = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    expected = {"starter": "fail", **task["solutions"]}
    results = {}
    for name, outcome in expected.items():
        candidate = task_dir / "starter" if name == "starter" else task_dir / "solutions" / name
        result = grade(task_dir, candidate, maven, overlay=name != "starter")
        results[name] = {
            "expected": outcome,
            "success": result["success"],
            # A machine problem proves nothing, except for a starter with no tests, which MUnit reports that way.
            "ok": result["success"] == (outcome == "pass") and (name == "starter" or result.get("graded", True)),
        }
        if name == task.get("weak_solution"):
            # The weak suite passes on the application, so a mutant it kills breaks the start, not the behaviour.
            results[name]["ok"] = results[name]["ok"] and result["reference_passed"] and result["mutants_killed"] == 0
        if not results[name]["ok"]:
            results[name]["detail"] = result
    if task.get("grading") == "tests":
        if task.get("weak_solution") not in task["solutions"]:
            results["weak_solution"] = {"ok": False, "detail": "name a solution in weak_solution"}
        for name in task["mutants"]:
            with tempfile.TemporaryDirectory(prefix="mulesoft-eval-") as folder:
                work = Path(folder) / "app"
                build_tests_copy(task_dir, task_dir / "starter", work, overlay=True, mutant=name)
                status = mule_validate.validate(work, maven, offline=True)["status"]
            results[f"mutant {name}"] = {"validate": status, "ok": status not in ("errors", "environment")}
    return {"task": task["id"], "ok": all(r["ok"] for r in results.values()), "results": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade an evaluation task candidate.")
    parser.add_argument("--task", type=Path, required=True, help="task folder with task.json")
    parser.add_argument("--candidate", type=Path, help="candidate workspace (or overlay with --overlay)")
    parser.add_argument("--overlay", action="store_true", help="the candidate holds only changed files")
    parser.add_argument("--self-test", action="store_true", help="grade the starter and the listed solutions")
    parser.add_argument("--maven", help="Maven executable (Maven 3.9.x)")
    args = parser.parse_args(argv)
    task_dir: Path = args.task.resolve()
    if not (task_dir / "task.json").is_file():
        parser.error(f"--task: no task.json in {task_dir}")
    if not args.self_test and not args.candidate:
        parser.error("give --candidate or --self-test")
    maven = mule_validate.select_maven(task_dir, args.maven)
    if args.self_test:
        result = self_test(task_dir, maven)
        ok = bool(result["ok"])
    else:
        result = grade(task_dir, args.candidate.resolve(), maven, overlay=args.overlay)
        ok = bool(result["success"])
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
