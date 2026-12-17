"""Build self-contained skill folders and a Claude Code plugin from the repository sources.

Usage:
    python3 tools/build.py

Each folder in skills/ that holds a SKILL.md becomes dist/skills/<name>/, with the
shared scripts copied into scripts/ and the shared assets into assets/, because an
installed skill cannot reach the repository. A routing skill (ROUTING_SKILLS) gets
neither: it runs no check itself. dist/claude-plugin/ holds the same
skills with a plugin manifest and icon, and the build copies it to
plugins/mule-agent-skills/, the committed folder that the marketplace file at
.claude-plugin/marketplace.json installs from. The build checks the frontmatter of
every skill, the relative links of its Markdown files and that its conventions
script starts.

Exit codes: 0 built, 1 a skill is invalid or the output overlaps the sources.

Development tool: it needs PyYAML from the development dependencies, unlike the skill scripts.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess  # runs the built conventions script with fixed arguments
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
PLUGIN_NAME = "mule-agent-skills"
HOOKS = ROOT / "hooks"
PUBLISHED = ROOT / "plugins" / PLUGIN_NAME
ICON = ROOT / "assets" / "icon.png"
LICENSE = ROOT / "LICENSE"
REPOSITORY = "https://github.com/stn1slv/mule-agent-skills"
# Skills that only route the work to the other skills: they run no check, so they get no shared scripts or
# assets.
ROUTING_SKILLS = frozenset({"mule-interface"})
IGNORED = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")
# The Agent Skills specification: lowercase letters, digits and single hyphens, at most 64 characters.
SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MAX_NAME = 64
MAX_DESCRIPTION = 1024
LINK = re.compile(r"\]\(([^)\s]+)\)")


class BuildError(Exception):
    """Raised when a skill cannot be built as it is."""


def frontmatter(text: str) -> dict[str, Any]:
    """The YAML frontmatter of a SKILL.md, parsed as an installer would parse it."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise BuildError("SKILL.md does not start with a '---' frontmatter line")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise BuildError("SKILL.md frontmatter has no closing '---' line") from None
    try:
        keys = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as err:
        raise BuildError(f"SKILL.md frontmatter is not valid YAML: {err}") from None
    if not isinstance(keys, dict):
        raise BuildError("SKILL.md frontmatter must be a mapping of keys to values")
    for line in lines[1:end]:
        key, _, value = line.partition(":")
        value = value.strip()
        # In a plain (unquoted) YAML value, " #" starts a comment: the rest of the line is lost without an error.
        if value and value[0] not in "\"'|>" and " #" in value:
            raise BuildError(f"SKILL.md frontmatter '{key.strip()}' has ' #' in an unquoted value: quote the value")
    return keys


def check_frontmatter(skill: Path) -> None:
    keys = frontmatter((skill / "SKILL.md").read_text(encoding="utf-8"))
    name, description = keys.get("name"), keys.get("description")
    if not isinstance(name, str) or not isinstance(description, str):
        raise BuildError(f"{skill.name}: frontmatter name and description must be text")
    if name != skill.name:
        raise BuildError(f"{skill.name}: frontmatter name '{name}' must equal the folder name")
    if len(name) > MAX_NAME or not SKILL_NAME.fullmatch(name):
        raise BuildError(f"{skill.name}: name must be lowercase letters, digits and single hyphens, at most 64")
    if not description or len(description) > MAX_DESCRIPTION:
        raise BuildError(f"{skill.name}: description must hold 1 to {MAX_DESCRIPTION} characters")


def check_links(built: Path) -> None:
    """Every relative link in the skill's Markdown files points to a file inside the built skill."""
    root = built.resolve()
    for page in sorted(built.rglob("*.md")):
        for target in LINK.findall(page.read_text(encoding="utf-8")):
            if "://" in target or target.startswith(("#", "mailto:")):
                continue
            path = (page.parent / target.split("#", 1)[0]).resolve()
            if root not in path.parents or not path.is_file():
                where = page.relative_to(built.parent)
                raise BuildError(f"{where}: link '{target}' does not reach a file in the skill")


def check_conventions(built: Path) -> None:
    """The copied conventions script finds its default profile next to it."""
    script = built / "scripts" / "conventions.py"
    # -B writes no bytecode into the built skill. -E -s ignore the environment and user site packages.
    # -I would also drop the script's own folder from sys.path, which the scripts need to import
    # each other, as they do when an agent runs them.
    result = subprocess.run(  # noqa: S603  # the interpreter running this build and a script it just copied
        [sys.executable, "-B", "-E", "-s", str(script), "--project", str(built)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        raise BuildError(f"{built.name}: scripts/conventions.py failed: {result.stderr.strip()[:300]}")


def build_skill(source: Path, target: Path) -> None:
    check_frontmatter(source)
    if source.name in ROUTING_SKILLS:
        shutil.copytree(source, target, ignore=IGNORED)
        shutil.copyfile(LICENSE, target / "LICENSE")
        check_links(target)
        return
    shared = ROOT / "shared"
    for folder in ("scripts", "assets"):
        here = source / folder
        own = set(os.listdir(here)) - set(IGNORED(str(here), os.listdir(here))) if here.is_dir() else set()
        clash = sorted(own & {p.name for p in (shared / folder).glob("*")})
        if clash:
            raise BuildError(f"{source.name}: {folder}/ repeats shared files {clash}; keep one copy in shared/")
    shutil.copytree(source, target, ignore=IGNORED)
    for folder in ("scripts", "assets"):
        shutil.copytree(shared / folder, target / folder, ignore=IGNORED, dirs_exist_ok=True)
    shutil.copyfile(LICENSE, target / "LICENSE")  # a skill installed alone keeps its licence
    check_links(target)
    check_conventions(target)


def version() -> str:
    match = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1) if match else "0.0.0"


def check_overlap(written: Path, skills_dir: Path = ROOT / "skills") -> None:
    """Refuse an output folder that is, holds or sits inside a build input, because the build deletes it first."""
    written = written.resolve()
    for source in (skills_dir.resolve(), (ROOT / "shared").resolve(), ICON.parent.resolve(), HOOKS.resolve()):
        if written == source or source in written.parents or written in source.parents:
            raise BuildError(f"the output {written} overlaps the build input {source}")


def build(out: Path, skills_dir: Path = ROOT / "skills") -> list[str]:
    """Build every skill into out/skills and out/claude-plugin; return the skill names."""
    sources = sorted(p.parent for p in skills_dir.glob("*/SKILL.md"))
    if not sources:
        raise BuildError(f"no skill found in {skills_dir}")
    for part in ("skills", "claude-plugin"):
        check_overlap(out / part, skills_dir)
    for part in ("skills", "claude-plugin"):
        shutil.rmtree(out / part, ignore_errors=True)  # only the folders this build writes
    for source in sources:
        build_skill(source, out / "skills" / source.name)
    plugin = out / "claude-plugin"
    shutil.copytree(out / "skills", plugin / "skills", ignore=IGNORED)
    manifest = {
        "name": PLUGIN_NAME,
        "version": version(),
        "description": "Agent Skills for MuleSoft development on Mule 4",
        "author": {"name": "stn1slv", "url": "https://github.com/stn1slv"},
        "homepage": REPOSITORY,
        "repository": REPOSITORY,
        "license": "Apache-2.0",
        "keywords": ["mulesoft", "mule-4", "dataweave", "munit", "agent-skills"],
    }
    if HOOKS.is_dir():  # the plugin's hooks, run by Claude Code and Copilot CLI
        shutil.copytree(HOOKS, plugin / "hooks", ignore=IGNORED)
    (plugin / ".claude-plugin").mkdir()
    shutil.copyfile(ICON, plugin / ".claude-plugin" / "icon.png")  # found there by the validator
    shutil.copyfile(LICENSE, plugin / "LICENSE")
    (plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return [source.name for source in sources]


def publish(plugin: Path, target: Path = PUBLISHED) -> None:
    """Replace the committed plugin folder with the plugin just built."""
    check_overlap(target)
    plugin, target = plugin.resolve(), target.resolve()
    if target == plugin or plugin in target.parents or target in plugin.parents:
        raise BuildError(f"the output {target} overlaps the built plugin {plugin}")
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(plugin, target, ignore=IGNORED)


def main(argv: list[str] | None = None) -> int:
    # No output option: the build deletes and rewrites its output folders, so it writes only to fixed places.
    parser = argparse.ArgumentParser(
        description="Build the skills and the plugin into dist/, and copy the plugin to plugins/."
    )
    parser.parse_args(argv)
    try:
        names = build(DIST)
        publish(DIST / "claude-plugin")
    except BuildError as err:
        sys.stderr.write(f"build failed: {err}\n")
        return 1
    sys.stdout.write(json.dumps({"out": str(DIST), "plugin": str(PUBLISHED), "skills": names}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
