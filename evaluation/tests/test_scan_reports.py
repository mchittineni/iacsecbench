"""A failed scan must never become a clean result."""

import json
import subprocess
from unittest.mock import Mock

import pytest

from evaluation import analyze, run_baselines


@pytest.mark.parametrize("tool", ["checkov", "tfsec", "trivy"])
@pytest.mark.parametrize("stdout", ["", "  \n", "null", "{"])
def test_failed_repeat_stops_scan(monkeypatch, tmp_path, tool, stdout):
    spec = run_baselines.TOOL_SPECS[tool]
    monkeypatch.setattr(spec, "resolve", lambda: tool)
    monkeypatch.setattr(run_baselines, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(run_baselines, "ROOT", tmp_path)
    run = Mock(return_value=subprocess.CompletedProcess([tool], 1, stdout, "scanner crashed"))
    monkeypatch.setattr(subprocess, "run", run)

    result = run_baselines.run_tool_on_case(spec, "example", tmp_path, 2, None)

    assert result.status == "error"
    assert result.exit_code == 1
    assert "scanner crashed" in result.stderr
    assert run.call_count == 1
    assert not list(tmp_path.rglob("*.json"))


@pytest.mark.parametrize(("exit_code", "stdout"), [(0, '{"results": []}'), (1, '{"results": [1]}')])
def test_valid_report_is_retained(monkeypatch, tmp_path, exit_code, stdout):
    spec = run_baselines.TOOL_SPECS["tfsec"]
    monkeypatch.setattr(spec, "resolve", lambda: "tfsec")
    monkeypatch.setattr(run_baselines, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(run_baselines, "ROOT", tmp_path)
    proc = subprocess.CompletedProcess(["tfsec"], exit_code, stdout, "")
    monkeypatch.setattr(subprocess, "run", Mock(return_value=proc))
    result = run_baselines.run_tool_on_case(spec, "example", tmp_path, 1, None)
    assert result.status == "ok"
    assert (tmp_path / result.raw_path).is_file()


@pytest.mark.parametrize("data", [None, b"", b"{", b"null", b"\xff"])
def test_analysis_refuses_bad_report(monkeypatch, tmp_path, capsys, data):
    monkeypatch.setattr(analyze, "RAW_DIR", tmp_path)
    case = analyze.load_corpus(analyze.ControlMap.load())[0]
    manifest = tmp_path / "manifest.json"
    run = {"tool": "checkov", "case_id": case.case_id, "status": "ok"}
    manifest.write_text(json.dumps({"scanned_case_ids": [case.case_id], "runs": [run]}))
    monkeypatch.setattr(analyze, "MANIFEST", manifest)
    path = tmp_path / "checkov" / (case.case_id.replace("/", "__") + ".json")
    if data is not None:
        path.parent.mkdir()
        path.write_bytes(data)

    assert analyze.main([]) != 0
    error = capsys.readouterr().err
    assert case.case_id in error
    assert str(path) in error
