from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import build
import pytest

MINIMAL_APP = Path(__file__).parent / "fixtures" / "apps" / "minimal"

SKILL = """---
name: demo-skill
description: Demo skill for the build tests.
---

# Demo

Read [the guide](references/guide.md#start) and run `scripts/conventions.py`.
"""


@pytest.fixture
def skills(tmp_path):
    root = tmp_path / "skills"
    (root / "demo-skill" / "references").mkdir(parents=True)
    (root / "demo-skill" / "SKILL.md").write_text(SKILL, encoding="utf-8")
    (root / "demo-skill" / "references" / "guide.md").write_text("# Start\n", encoding="utf-8")
    (root / "demo-skill" / "__pycache__").mkdir()
    return root


def test_a_built_skill_holds_the_shared_scripts_and_assets(skills, tmp_path):
    out = tmp_path / "dist"
    assert build.build(out, skills) == ["demo-skill"]
    built = out / "skills" / "demo-skill"
    assert (built / "references" / "guide.md").is_file()
    scripts = {path.name for path in (built / "scripts").iterdir()}
    assert {"conventions.py", "mini_yaml.py", "mule_lint.py", "mule_schema.py", "mule_validate.py"} <= scripts
    assert {"munit_run.py", "project_files.py"} <= scripts
    assert (built / "assets" / "conventions-default.yaml").is_file()
    assert not (built / "__pycache__").exists()


def test_the_built_scripts_run_without_the_repository(skills, tmp_path):
    build.build(tmp_path / "dist", skills)
    scripts = tmp_path / "dist" / "skills" / "demo-skill" / "scripts"
    result = subprocess.run(  # noqa: S603  # the test interpreter and a script the build just copied
        [sys.executable, "-E", "-s", str(scripts / "mule_lint.py"), "--project", str(MINIMAL_APP)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert json.loads(result.stdout)["status"] in ("clean", "errors"), result.stderr


def test_the_plugin_carries_the_same_skills_and_a_manifest(skills, tmp_path):
    build.build(tmp_path / "dist", skills)
    plugin = tmp_path / "dist" / "claude-plugin"
    manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "mule-agent-skills"
    assert manifest["version"] == build.version()
    assert manifest["repository"] == build.REPOSITORY
    assert (plugin / "skills" / "demo-skill" / "SKILL.md").is_file()
    assert (plugin / ".claude-plugin" / "icon.png").read_bytes() == build.ICON.read_bytes()
    assert (plugin / "LICENSE").read_bytes() == build.LICENSE.read_bytes()
    assert (plugin / "skills" / "demo-skill" / "LICENSE").read_bytes() == build.LICENSE.read_bytes()


def test_publish_replaces_the_committed_plugin_folder(skills, tmp_path):
    build.build(tmp_path / "dist", skills)
    target = tmp_path / "plugins" / "mule-agent-skills"
    (target / "skills" / "stale").mkdir(parents=True)
    build.publish(tmp_path / "dist" / "claude-plugin", target)
    assert not (target / "skills" / "stale").exists()
    assert (target / "skills" / "demo-skill" / "SKILL.md").is_file()


@pytest.mark.parametrize("target", ["shared", "shared/scripts", "assets", "."])
def test_publish_refuses_a_target_that_overlaps_the_inputs(skills, tmp_path, target, monkeypatch):
    build.build(tmp_path / "dist", skills)

    def must_not_run(*args: object, **kwargs: object) -> None:
        raise AssertionError("publish touched a source folder")

    # The targets are real repository folders: if the guard ever fails, nothing may be deleted.
    monkeypatch.setattr("build.shutil.rmtree", must_not_run)
    monkeypatch.setattr("build.shutil.copytree", must_not_run)
    with pytest.raises(build.BuildError, match="overlaps"):
        build.publish(tmp_path / "dist" / "claude-plugin", build.ROOT / target)
    assert build.ICON.is_file()


def test_publish_refuses_a_target_that_overlaps_the_built_plugin(skills, tmp_path):
    build.build(tmp_path / "dist", skills)
    plugin = tmp_path / "dist" / "claude-plugin"
    with pytest.raises(build.BuildError, match="overlaps the built plugin"):
        build.publish(plugin, plugin / "skills")
    assert (plugin / "skills" / "demo-skill" / "SKILL.md").is_file()


def test_the_committed_plugin_matches_the_marketplace_file():
    marketplace = json.loads((build.ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    (entry,) = marketplace["plugins"]
    assert (build.ROOT / entry["source"]).resolve() == build.PUBLISHED.resolve()
    assert entry["name"] == build.PLUGIN_NAME


def test_a_rebuild_replaces_old_output(skills, tmp_path):
    out = tmp_path / "dist"
    build.build(out, skills)
    (out / "skills" / "stale").mkdir()
    (out / "keep.txt").write_text("not ours", encoding="utf-8")
    build.build(out, skills)
    assert not (out / "skills" / "stale").exists()
    assert (out / "keep.txt").is_file()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: s.replace("name: demo-skill", "name: other"), "must equal the folder name"),
        (lambda s: s.replace("description: Demo skill for the build tests.", "description:"), "description"),
        (lambda s: s.replace("---\nname", "name", 1), "does not start"),
        (lambda s: s.replace("references/guide.md", "references/missing.md"), "does not reach"),
        (lambda s: s.replace("references/guide.md", "../../outside.md"), "does not reach"),
        (lambda s: s.replace("Demo skill for the build tests.", '"unterminated'), "valid YAML"),
        (lambda s: s.replace("Demo skill for the build tests.", "[a, b]"), "must be text"),
        (lambda s: s.replace("Demo skill for the build tests.", "Demo skill, #[...] expressions."), "unquoted"),
    ],
)
def test_an_invalid_skill_fails_the_build(skills, tmp_path, change, message):
    page = skills / "demo-skill" / "SKILL.md"
    page.write_text(change(page.read_text(encoding="utf-8")), encoding="utf-8")
    (tmp_path / "outside.md").write_text("x", encoding="utf-8")
    with pytest.raises(build.BuildError, match=message):
        build.build(tmp_path / "dist", skills)


def test_ignored_files_in_a_skill_folder_are_no_clash(skills, tmp_path):
    (skills / "demo-skill" / "scripts" / "__pycache__").mkdir(parents=True)
    (skills / "demo-skill" / "scripts" / ".DS_Store").write_text("", encoding="utf-8")
    build.build(tmp_path / "dist", skills)


def test_a_skill_may_not_repeat_a_shared_script(skills, tmp_path):
    (skills / "demo-skill" / "scripts").mkdir()
    (skills / "demo-skill" / "scripts" / "mule_lint.py").write_text("", encoding="utf-8")
    with pytest.raises(build.BuildError, match="keep one copy"):
        build.build(tmp_path / "dist", skills)


def test_no_skill_is_an_error(tmp_path):
    (tmp_path / "skills").mkdir()
    with pytest.raises(build.BuildError, match="no skill"):
        build.build(tmp_path / "dist", tmp_path / "skills")


def test_a_routing_skill_gets_no_shared_scripts_or_assets(skills, tmp_path, monkeypatch):
    monkeypatch.setattr(build, "ROUTING_SKILLS", frozenset({"demo-skill"}))
    out = tmp_path / "dist"
    build.build(out, skills)
    built = out / "skills" / "demo-skill"
    assert (built / "SKILL.md").is_file()
    assert (built / "LICENSE").is_file()
    assert not (built / "scripts").exists()
    assert not (built / "assets").exists()


def test_the_repository_skills_build(tmp_path):
    names = build.build(tmp_path / "dist")
    assert "mule-flows" in names
    router = tmp_path / "dist" / "skills" / "mule-interface"
    assert (router / "SKILL.md").is_file()
    assert not (router / "scripts").exists()  # the real routing skill, not only the patched name


@pytest.mark.parametrize("out", [".", "skills", "skills/demo-skill/references"])
def test_an_output_that_overlaps_the_sources_is_refused(skills, out):
    # "." writes out/skills onto the sources; the others write inside them.
    with pytest.raises(build.BuildError, match="overlaps"):
        build.build(skills.parent / out, skills)
    assert (skills / "demo-skill" / "SKILL.md").is_file()
    assert (skills / "demo-skill" / "references" / "guide.md").is_file()
