"""Regression tests for rendering and staging analysis output (issue #109)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from evaluation import analyze
from evaluation.stats import ConfusionMatrix
from evaluation.tables import emit_performance_table, emit_rates_table, latex_defects


@pytest.fixture(name="output_paths")
def make_output_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Read the checked-in actual scans, but never overwrite recorded output."""
    paths = {
        "json": tmp_path / "results" / "evaluation.json",
        "csv": tmp_path / "leaderboard" / "results.csv",
        "tables": tmp_path / "results" / "tables",
    }
    monkeypatch.setattr(analyze, "ROOT", tmp_path)
    monkeypatch.setattr(analyze, "OUT_JSON", paths["json"])
    monkeypatch.setattr(analyze, "TABLE_DIR", paths["tables"])
    monkeypatch.setattr(analyze, "LEADERBOARD_CSV", paths["csv"])
    return paths


@pytest.mark.parametrize(
    ("level", "total", "vulnerable", "compliant"),
    [("control", 56, 30, 26), ("resource", 26, 26, 0), ("any", 56, 30, 26)],
)
def test_all_levels_render_recorded_scans(output_paths, level, total, vulnerable, compliant):
    """The resource criterion scores fewer cases; no rescan or invented data."""
    assert analyze.main(["--level", level]) == 0
    payload = json.loads(output_paths["json"].read_text(encoding="utf-8"))
    assert payload["matching_level"] == level
    matrix = payload["results"]["checkov"][level]["confusion_matrix"]
    assert (matrix["total"], matrix["positives"], matrix["negatives"]) == (
        total,
        vulnerable,
        compliant,
    )
    tables = {p.name: p.read_text(encoding="utf-8") for p in output_paths["tables"].glob("*.tex")}
    assert len(tables) == 7
    assert all(not latex_defects(table) for table in tables.values())
    assert (
        f"$N = {total}$: {vulnerable} vulnerable, {compliant} compliant"
        in tables["performance.tex"]
    )
    rows = list(csv.DictReader(output_paths["csv"].read_text(encoding="utf-8").splitlines()))
    assert all(int(row["total_cases"]) == total and row["matching_level"] == level for row in rows)
    checkov = next(row for row in rows if row["tool_name"] == "Checkov")
    rate_row = next(
        line for line in tables["rates.tex"].splitlines() if line.startswith("Checkov &")
    )
    if level == "resource":
        assert matrix["recall"] == pytest.approx(24 / 26)
        assert matrix["precision"] is None
        assert matrix["precision_ci"] is None
        assert checkov["precision_pct"] == ""
        assert checkov["f1_score_pct"] == ""
        assert rate_row.endswith(r" & n/e & n/e \\")
        assert any("no compliant baselines" in text for text in payload["caveats"])
        l1 = next(
            line for line in tables["rates.tex"].splitlines() if line.startswith("IaCSecBench L1 &")
        )
        assert l1.endswith(r" & n/e & n/e \\")
        assert "L3 (compiled plan) & 17 & 65.38" in tables["layers.tex"]
    else:
        assert matrix["precision"] is not None
        assert checkov["precision_pct"] != ""
        assert "n/e" not in rate_row


def _result(tool: str, matrix: ConfusionMatrix) -> analyze.ToolResult:
    """A synthetic matrix to exercise denominator boundaries, not a measurement."""
    return analyze.ToolResult(tool, "control", matrix, {}, [], 0, 0)


def test_no_predictions_is_not_a_zero_precision_measurement():
    """Both classes present, but zero predicted positives makes precision undefined."""
    result = _result("checkov", ConfusionMatrix(tp=0, fp=0, tn=2, fn=3))
    results = {"checkov": {"control": result}}
    status = {"checkov": "run"}
    row = next(
        line
        for line in emit_rates_table(results, status, "control").splitlines()
        if line.startswith("Checkov &")
    )
    assert " & n/e & 100.00 " in row
    assert result.to_dict()["confusion_matrix"]["precision"] is None
    [csv_row] = list(
        csv.DictReader(analyze.emit_leaderboard_csv(results, status, "control").splitlines())
    )
    assert csv_row["precision_pct"] == ""
    assert csv_row["recall_pct"] == "0.00"


def test_caption_does_not_claim_shared_case_count_when_tools_differ():
    results = {
        "checkov": {"control": _result("checkov", ConfusionMatrix(tp=1, fp=0, tn=1, fn=0))},
        "tfsec": {"control": _result("tfsec", ConfusionMatrix(tp=1, fp=0, tn=0, fn=0))},
    }
    assert "scored case counts vary by tool" in emit_performance_table(
        results, dict.fromkeys(results, "run"), "control"
    )


@pytest.mark.parametrize("failure", ["exception", "malformed", "leaderboard"])
def test_render_failure_keeps_previous_outputs(output_paths, monkeypatch, failure):
    """Even a late render error must not leave JSON/tables/CSV from different runs."""
    files = [output_paths["json"], output_paths["csv"], output_paths["tables"] / "rates.tex"]
    for path in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"previous {path.name}\n", encoding="utf-8")
    before = {path: path.read_bytes() for path in files}

    def fail(*_args, **_kwargs):
        raise RuntimeError("render failed")

    if failure == "malformed":
        monkeypatch.setattr(analyze, "emit_rates_table", lambda *_: r"\begin{table}")
        assert analyze.main(["--level", "resource"]) == 1
    else:
        target = "emit_rates_table" if failure == "exception" else "emit_leaderboard_csv"
        monkeypatch.setattr(analyze, target, fail)
        with pytest.raises(RuntimeError, match="render failed"):
            analyze.main(["--level", "resource"])
    assert {path: path.read_bytes() for path in files} == before
    assert list(output_paths["tables"].iterdir()) == [files[-1]]


def test_json_rounding_ignores_last_digit_drift():
    """Two values differing only in the last digit serialize identically (issue #149)."""
    a = 1.3785655170023446e-06
    b = 1.3785655170023448e-06
    assert a != b
    assert analyze._round_json_numbers(a) == analyze._round_json_numbers(b)
    assert json.dumps(analyze._round_json_numbers({"p": a})) == json.dumps(
        analyze._round_json_numbers({"p": b})
    )
    assert analyze._round_json_numbers(a) == float(f"{a:.12g}")


def test_json_rounding_preserves_non_float_values():
    payload = {"count": 28, "flag": True, "missing": None, "name": "checkov", "nested": [1, 2.5]}
    assert analyze._round_json_numbers(payload) == payload
