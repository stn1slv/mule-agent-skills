"""Tests for shared/scripts/project_files.py: where Maven keeps its local repository."""

from __future__ import annotations

from pathlib import Path

import project_files
import pytest


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home folder without Maven settings, and an environment without Maven options."""
    folder = tmp_path / "home"
    (folder / ".m2").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: folder)
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    for name in ("MAVEN_OPTS", "MAVEN_ARGS"):
        monkeypatch.delenv(name, raising=False)
    return folder


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_the_place_that_maven_uses_first_wins(home, tmp_path, monkeypatch):
    project = tmp_path / "all" / "app"
    project.mkdir(parents=True)
    assert project_files.local_repository(project) == home / ".m2" / "repository"
    settings = "<settings><localRepository>${user.home}/of settings</localRepository></settings>"
    write(home / ".m2" / "settings.xml", settings)
    assert project_files.local_repository(project) == home / "of settings"
    monkeypatch.setenv("MAVEN_OPTS", f"-Xmx1g -Dmaven.repo.local={tmp_path / 'opts'}")
    assert project_files.local_repository(project) == tmp_path / "opts"
    config = f"-B\n-Dmaven.repo.local=not used\n-Dmaven.repo.local={tmp_path / 'of config'}\n"
    write(tmp_path / "all" / ".mvn" / "maven.config", config)  # the folder above, as in a multi-module build
    assert project_files.local_repository(project) == tmp_path / "of config"
    assert project_files.local_repository() == tmp_path / "opts"
    monkeypatch.setenv("MAVEN_ARGS", "-Dmaven.repo.local=args")
    assert project_files.local_repository(project) == project / "args"


@pytest.mark.parametrize(
    "settings",
    [
        "<settings/>",
        "<settings><localRepository/></settings>",
        "<settings><localRepository>${env.NOT_SET_HERE}/m2</localRepository></settings>",
        "<settings",
    ],
)
def test_settings_that_name_no_folder_are_ignored(home, tmp_path, settings):
    write(home / ".m2" / "settings.xml", settings)
    assert project_files.local_repository(tmp_path) == home / ".m2" / "repository"


def test_a_namespace_and_a_variable_in_the_settings(home, tmp_path, monkeypatch):
    monkeypatch.setenv("CACHE_FOLDER", str(tmp_path / "cache"))
    write(
        home / ".m2" / "settings.xml",
        '<settings xmlns="http://maven.apache.org/SETTINGS/1.0.0">'
        "<localRepository>${env.CACHE_FOLDER}/m2</localRepository></settings>",
    )
    assert project_files.local_repository() == tmp_path / "cache" / "m2"


@pytest.mark.parametrize(
    ("line", "message"),
    [
        (r"db.password=Summer\u20zz4x", "the value of 'db.password'"),
        (r"bad\u00zz=Summer", r"'bad\u00zz'"),
    ],
)
def test_the_message_about_a_malformed_escape_holds_no_value(tmp_path, line, message):
    path = tmp_path / "prod.properties"
    path.write_text(f"{line}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="malformed") as info:
        project_files.read_property_keys(path)
    assert message in str(info.value)
    assert "Summer" not in str(info.value)


def test_a_copy_uses_the_local_repository_of_the_project(home, tmp_path):
    project, copy = tmp_path / "app", tmp_path / "app/target/copy"
    copy.mkdir(parents=True)
    write(project / ".mvn/maven.config", "-B\n-Dmaven.repo.local=../my repo\n-Dmaven.repo.local=/r\n")
    project_files.copy_maven_folder(project, copy)
    copied = (copy / ".mvn/maven.config").read_text(encoding="utf-8").splitlines()
    assert copied[0] == "-B"
    assert copied[1] == f"-Dmaven.repo.local={project / '../my repo'}"
    assert copied[2].endswith("=/r") or copied[2].endswith("\\r")
    write(project / ".mvn/maven.config", "-Dmaven.repo.local=repo\n")
    (copy / ".mvn/maven.config").unlink()
    (copy / ".mvn").rmdir()
    project_files.copy_maven_folder(project, copy)
    assert project_files.local_repository(copy) == project_files.local_repository(project)


def test_a_project_without_a_maven_folder_is_copied_without_one(tmp_path):
    project_files.copy_maven_folder(tmp_path, tmp_path / "copy")
    assert not (tmp_path / "copy").exists()
