from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import release_check

PLUGIN = Path("plugins") / "mule-agent-skills"


def git(root: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A committed repository that is ready to release 0.5.1."""
    root = tmp_path / "repo"
    files = {
        "pyproject.toml": '[project]\nname = "mule-agent-skills"\nversion = "0.5.1"\n',
        "uv.lock": 'version = 1\n\n[[package]]\nname = "mule-agent-skills"\nversion = "0.5.1"\n',
        "README.md": "> **Status:** early development. Version 0.5.1 has five skills.\n",
        f"{PLUGIN}/.claude-plugin/plugin.json": json.dumps({"name": "mule-agent-skills", "version": "0.5.1"}),
        f"{PLUGIN}/skills/mule-flows/SKILL.md": "---\nname: mule-flows\n---\n",
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    return root


@pytest.fixture
def built(repo: Path, tmp_path: Path) -> Path:
    """A fresh build equal to the committed plugin copy."""
    out = tmp_path / "built"
    shutil.copytree(repo / PLUGIN, out)
    return out


def test_a_ready_repository_has_no_problem(repo, built):
    assert release_check.check(repo, "0.5.1", built) == []


def test_the_versions_that_were_not_raised_are_named(repo, built):
    problems = release_check.check(repo, "0.5.2", built)
    assert [p.split(" ")[0] for p in problems] == ["pyproject.toml", "uv.lock", "The", "The"]
    assert "plugin manifest" in problems[2]
    assert "README" in problems[3]


def test_a_plugin_copy_older_than_the_build_is_a_problem(repo, built):
    (built / "skills" / "mule-flows" / "SKILL.md").write_text("changed\n", encoding="utf-8")
    (built / "skills" / "mule-flows" / "__pycache__").mkdir()  # ignored, as in the build
    (built / "skills" / "mule-flows" / "__pycache__" / "x.pyc").write_bytes(b"x")
    problems = release_check.check(repo, "0.5.1", built)
    assert problems == [
        "The committed plugin differs from a fresh build in 1 files, such as skills/mule-flows/SKILL.md: "
        "run make build and commit plugins/."
    ]


def test_an_existing_tag_and_uncommitted_changes_are_problems(repo, built):
    git(repo, "tag", "v0.5.1")
    (repo / "notes.txt").write_text("x\n", encoding="utf-8")
    assert release_check.check(repo, "0.5.1", built) == [
        "The tag v0.5.1 already exists.",
        "The working tree has uncommitted changes.",
    ]


def test_a_version_that_is_not_major_minor_patch_is_a_usage_error():
    with pytest.raises(SystemExit) as info:
        release_check.main(["v0.5.1"])
    assert info.value.code == 2


def test_a_folder_that_git_cannot_read_is_not_ready(repo, built, monkeypatch):
    shutil.rmtree(repo / ".git")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(repo.parent))  # no repository above the fixture either
    assert release_check.check(repo, "0.5.1", built) == [
        "Git could not list the tags, so an existing tag cannot be ruled out.",
        "Git could not read the working tree, so uncommitted changes cannot be ruled out.",
    ]


def test_only_the_status_line_of_the_readme_counts(repo, built):
    text = (
        "> **Status:** early development. Version 0.5.0 has five skills.\n\nOld note: Version 0.5.1 has five skills.\n"
    )
    (repo / "README.md").write_text(text, encoding="utf-8")
    git(repo, "commit", "-q", "-am", "readme")
    assert release_check.check(repo, "0.5.1", built) == ['The README status line does not say "Version 0.5.1 has".']


def test_the_make_target_never_updates_the_lockfile():
    makefile = (Path(__file__).resolve().parent.parent / "Makefile").read_text(encoding="utf-8")
    target = makefile.split("\nrelease-check:", 1)[1].split("\n\n", 1)[0]
    assert "uv run --frozen " in target  # without --frozen, uv run first rewrites an outdated uv.lock
