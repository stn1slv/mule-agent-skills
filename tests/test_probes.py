from __future__ import annotations

import json
import socket
import sys
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

import probes


def test_every_probe_in_the_repository_has_a_valid_spec():
    folders = [p for p in probes.PROBES.iterdir() if p.is_dir()]
    assert folders
    for folder in folders:
        spec = probes.load(folder)
        assert (folder / "pom.xml").is_file()
        for claim in spec.get("claims") or []:
            assert (probes.ROOT / claim).exists(), claim


def test_compare_checks_status_and_findings():
    spec = {"check": "validate", "status": "errors", "findings": ["maxConcurrency", "app.xml"]}
    found = {"status": "errors", "findings": [{"message": "flow maxConcurrency ...", "file": "src/main/mule/app.xml"}]}
    assert probes.compare(spec, found) == []
    assert probes.compare(spec, {"status": "clean", "findings": []}) == [
        "status clean, expected errors",
        "no finding names 'maxConcurrency'",
        "no finding names 'app.xml'",
    ]


def test_a_mismatch_shows_the_errors_of_the_script():
    failed = {
        "status": "failed",
        "findings": [
            {"severity": "warning", "message": "an insecure connection"},
            {"severity": "error", "message": "Test 't-ack' failed:\n  expected 1"},
        ],
    }
    assert probes.compare({"check": "munit", "status": "passed"}, failed) == [
        "status failed, expected passed",
        "Test 't-ack' failed: expected 1",
    ]


def test_a_bad_spec_is_refused(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "probe.json").write_text(json.dumps({"check": "other", "status": "passed"}), encoding="utf-8")
    with pytest.raises(probes.ProbeError, match="needs check"):
        probes.load(tmp_path / "p")


def test_the_command_runs_the_script_offline_with_the_options(tmp_path):
    spec = {"check": "munit", "status": "failed", "options": ["--check-all-flows"]}
    command = probes.command(spec, tmp_path, "/opt/mvn")
    assert command[0] == sys.executable
    assert Path(command[1]).name == "munit_run.py"
    assert command[2:] == ["--project", str(tmp_path), "--offline", "--maven", "/opt/mvn", "--check-all-flows"]


def test_a_probe_runs_in_a_copy_and_leaves_no_build_output(tmp_path, monkeypatch):
    folder = tmp_path / "probe"
    (folder / "src").mkdir(parents=True)
    (folder / "pom.xml").write_text("<project/>", encoding="utf-8")
    (folder / "probe.json").write_text(json.dumps({"check": "munit", "status": "passed"}), encoding="utf-8")
    seen = {}

    def fake_run(command: list[str]) -> str:
        project = Path(command[command.index("--project") + 1])
        seen["copy"] = project
        (project / "target").mkdir()
        return json.dumps({"status": "passed", "findings": []})

    monkeypatch.setattr(probes, "run_script", fake_run)
    report = probes.run_probe(folder, None)
    assert report == {"probe": "probe", "matched": True, "status": "passed", "problems": []}
    assert seen["copy"] != folder
    assert not (folder / "target").exists()
    assert not seen["copy"].exists()


def test_an_environment_result_is_not_run_not_a_mismatch(tmp_path, monkeypatch):
    folder = tmp_path / "probe"
    folder.mkdir()
    (folder / "probe.json").write_text(json.dumps({"check": "munit", "status": "passed"}), encoding="utf-8")
    result = {"status": "environment", "findings": [{"message": "artifact not in the local repository"}]}
    monkeypatch.setattr(probes, "run_script", lambda _command: json.dumps(result))
    report = probes.run_probe(folder, None)
    assert report["matched"] is None
    assert report["problems"] == ["artifact not in the local repository"]


def test_a_probe_whose_service_does_not_answer_is_not_run(tmp_path, monkeypatch):
    with socket.create_server(("localhost", 0)) as server:
        address = f"localhost:{server.getsockname()[1]}"
        assert probes.reachable(address)
    folder = tmp_path / "probe"
    folder.mkdir()
    spec = {"check": "munit", "status": "passed", "needs": address}
    (folder / "probe.json").write_text(json.dumps(spec), encoding="utf-8")
    monkeypatch.setattr(probes, "run_script", lambda _command: pytest.fail("the script must not run"))
    report = probes.run_probe(folder, None)
    assert report["matched"] is None
    assert report["problems"] == [f"nothing answers on {address}"]


@pytest.mark.parametrize("needs", ["localhost", "localhost:x", 9092])
def test_needs_must_be_host_and_port(tmp_path, needs):
    (tmp_path / "p").mkdir()
    spec = {"check": "munit", "status": "passed", "needs": needs}
    (tmp_path / "p" / "probe.json").write_text(json.dumps(spec), encoding="utf-8")
    with pytest.raises(probes.ProbeError, match="host:port"):
        probes.load(tmp_path / "p")


def test_a_script_that_runs_too_long_is_stopped_with_its_children(monkeypatch):
    monkeypatch.setattr(probes, "TIMEOUT", 1)
    assert probes.run_script([sys.executable, "-c", "import time; time.sleep(30)"]) is None
    assert probes.run_script([sys.executable, "-c", "print('{}')"]) == "{}\n"


def test_other_versions_are_set_in_the_copy_only(tmp_path, monkeypatch):
    folder = tmp_path / "probe"
    folder.mkdir()
    pom = (
        "<project><properties><app.runtime>4.9.22</app.runtime>"
        "<munit.version>3.7.5</munit.version></properties></project>"
    )
    (folder / "pom.xml").write_text(pom, encoding="utf-8")
    (folder / "probe.json").write_text(json.dumps({"check": "munit", "status": "passed"}), encoding="utf-8")
    seen = {}

    def fake_run(command: list[str]) -> str:
        seen["pom"] = (Path(command[command.index("--project") + 1]) / "pom.xml").read_text(encoding="utf-8")
        return json.dumps({"status": "passed", "findings": []})

    monkeypatch.setattr(probes, "run_script", fake_run)
    probes.run_probe(folder, None, {"app.runtime": "4.11.4", "munit.version": "3.7.6"})
    assert "<app.runtime>4.11.4</app.runtime>" in seen["pom"]
    assert "<munit.version>3.7.6</munit.version>" in seen["pom"]
    assert (folder / "pom.xml").read_text(encoding="utf-8") == pom


def test_a_version_option_must_look_like_a_version(capsys):
    with pytest.raises(SystemExit):
        probes.main(["--runtime", "4.11.4</app.runtime><x>"])
    assert "take a version" in capsys.readouterr().err


def test_no_probe_that_ran_is_not_a_success(monkeypatch, capsys):
    assert probes.main(["--maven", "/no/such/mvn"]) == 3
    assert "no executable /no/such/mvn" in capsys.readouterr().err
    name = next(path.parent.name for path in probes.PROBES.glob("*/probe.json"))
    for matched, code in ((None, 3), (True, 0), (False, 1)):
        report: dict[str, Any] = {"probe": name, "matched": matched, "status": None, "problems": []}
        monkeypatch.setattr(probes, "run_probe", mock.Mock(return_value=report))
        assert probes.main([name]) == code
