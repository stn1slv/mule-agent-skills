import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "check_identifiers.py"


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)  # noqa: S607
    (root / ".gitignore").write_text("ignored/\n", encoding="utf-8")
    return root


@pytest.fixture
def denylist(tmp_path, monkeypatch):
    path = tmp_path / "denylist.txt"
    terms = "# synthetic test terms\nzorbacorp\nzørbacorp\n\u0436\u0436\u0436\nacme-internal.example  # a host\n\n"
    path.write_text(terms, encoding="utf-8")
    monkeypatch.setenv("MULESOFT_SKILLS_DENYLIST", str(path))
    return path


def run_check(cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT)], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603


@pytest.mark.usefixtures("denylist")
def test_clean_repository_passes(repo):
    (repo / "README.md").write_text("A generic project.\n", encoding="utf-8")
    completed = run_check(repo)
    assert completed.returncode == 0, completed.stderr


@pytest.mark.usefixtures("denylist")
def test_content_match_is_reported_with_line(repo):
    (repo / "notes.md").write_text("first line\nbuilt for ZorbaCorp\n", encoding="utf-8")
    completed = run_check(repo)
    assert completed.returncode == 1
    assert "notes.md:2: contains 'ZorbaCorp'" in completed.stderr


@pytest.mark.usefixtures("denylist")
def test_path_match_is_reported(repo):
    folder = repo / "zorbacorp"
    folder.mkdir()
    (folder / "file.txt").write_text("clean\n", encoding="utf-8")
    completed = run_check(repo)
    assert completed.returncode == 1
    assert "zorbacorp/file.txt: path contains 'zorbacorp'" in completed.stderr


@pytest.mark.usefixtures("denylist")
def test_only_whole_words_match(repo):
    (repo / "a.txt").write_text("zorbacorporation and xzorbacorp do not match\n", encoding="utf-8")
    assert run_check(repo).returncode == 0


@pytest.mark.usefixtures("denylist")
@pytest.mark.parametrize("text", ["ézorbacorpé", "\u0430\u0436\u0436\u0436\u0431", "zorbacorp2"])
def test_terms_inside_longer_words_in_any_script_do_not_match(repo, text):
    (repo / "a.txt").write_text(f"{text}\n", encoding="utf-8")
    assert run_check(repo).returncode == 0


@pytest.mark.usefixtures("denylist")
@pytest.mark.parametrize("text", ["zorbacorp_retail", "x.zorbacorp", "(\u0436\u0436\u0436)"])
def test_underscore_and_punctuation_separate_words(repo, text):
    (repo / "a.txt").write_text(f"{text}\n", encoding="utf-8")
    assert run_check(repo).returncode == 1


@pytest.mark.usefixtures("denylist")
def test_terms_with_punctuation_match(repo):
    (repo / "a.yaml").write_text("host: api.acme-internal.example\n", encoding="utf-8")
    assert run_check(repo).returncode == 1


@pytest.mark.usefixtures("denylist")
def test_ignored_files_are_skipped(repo):
    (repo / "ignored").mkdir()
    (repo / "ignored" / "x.txt").write_text("zorbacorp\n", encoding="utf-8")
    assert run_check(repo).returncode == 0


def test_missing_list_passes_with_notice(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("MULESOFT_SKILLS_DENYLIST", str(tmp_path / "absent.txt"))
    (repo / "a.txt").write_text("zorbacorp\n", encoding="utf-8")
    completed = run_check(repo)
    assert completed.returncode == 0
    assert "notice: no private identifier list" in completed.stderr


@pytest.mark.usefixtures("denylist")
def test_outside_a_git_work_tree_fails(tmp_path):
    outside = tmp_path / "plain"
    outside.mkdir()
    completed = run_check(outside)
    assert completed.returncode == 2


@pytest.mark.usefixtures("denylist")
def test_utf16_content_is_checked(repo):
    text = '<?xml version="1.0" encoding="UTF-16"?><settings>zorbacorp</settings>'
    (repo / "settings.xml").write_bytes(text.encode("utf-16"))
    completed = run_check(repo)
    assert completed.returncode == 1
    assert "settings.xml: utf-16-le text contains 'zorbacorp'" in completed.stderr


@pytest.mark.usefixtures("denylist")
def test_symlink_target_is_checked(repo):
    (repo / "link.txt").symlink_to("/absent/zorbacorp/settings.xml")
    completed = run_check(repo)
    assert completed.returncode == 1
    assert "link.txt: link target contains 'zorbacorp'" in completed.stderr


@pytest.mark.usefixtures("denylist")
def test_running_from_a_subdirectory_checks_the_whole_work_tree(repo):
    (repo / "README.md").write_text("zorbacorp\n", encoding="utf-8")
    sub = repo / "sub"
    sub.mkdir()
    (sub / "clean.txt").write_text("clean\n", encoding="utf-8")
    completed = run_check(sub)
    assert completed.returncode == 1
    assert "README.md:1: contains 'zorbacorp'" in completed.stderr


@pytest.mark.usefixtures("denylist")
@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"prefix\0zorbacorp\0suffix", id="NUL-separated strings in a binary"),
        pytest.param(("zørbacorp\n" + "x" * 9000).encode("utf-8") + b"\0", id="UTF-8 with a NUL far away"),
        pytest.param("zørbacorp".encode("utf-16"), id="non-ASCII term in UTF-16 with BOM"),
        pytest.param("zørbacorp".encode("utf-32"), id="non-ASCII term in UTF-32 with BOM"),
        pytest.param("x zorbacorp".encode("utf-16-be"), id="UTF-16 without BOM"),
        pytest.param(b"\x01" + "zorbacorp".encode("utf-16-le"), id="UTF-16 at an odd offset"),
        pytest.param(("\u0436" * 3).encode("utf-16-le"), id="UTF-16 without BOM and without NUL bytes"),
        pytest.param(b"\xff\xfe" + "\0zorbacorp".encode("utf-16-le"), id="UTF-16-LE BOM followed by a NUL"),
    ],
)
def test_terms_in_binary_and_wide_text_are_found(repo, data):
    (repo / "blob.bin").write_bytes(data)
    assert run_check(repo).returncode == 1


@pytest.mark.usefixtures("denylist")
@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"zorba\0corp", id="two separate strings"),
        pytest.param(
            "".join(chr(ord(c) << 8) for c in "zorbacorp").encode("utf-16"),
            id="other text in UTF-16 with BOM",
        ),
    ],
)
def test_wide_text_does_not_create_false_hits(repo, data):
    (repo / "blob.bin").write_bytes(data)
    assert run_check(repo).returncode == 0


def test_work_tree_root_keeps_a_trailing_space(monkeypatch):
    import check_identifiers

    monkeypatch.setattr(check_identifiers, "_git", lambda cwd, *args: b"/work/repo \n")
    assert str(check_identifiers.work_tree_root(Path())) == "/work/repo "
