"""Regression tests for invalid benchmark targets and the Compose entrypoint."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def run_engine(target: Path) -> subprocess.CompletedProcess:
    """Run the engine using the same module entrypoint as the container."""
    return subprocess.run(
        [sys.executable, "-m", "security_framework.engine.engine", str(target)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("is_file", [False, True])
def test_invalid_target_fails(tmp_path: Path, is_file: bool) -> None:
    """A missing directory or a regular file must not produce a passed result."""
    target = tmp_path / "not-a-directory"
    if is_file:
        target.write_text("", encoding="utf-8")

    result = run_engine(target)

    assert result.returncode != 0
    assert str(target) in result.stderr
    assert "directory" in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""


def test_existing_empty_directory_can_be_evaluated(tmp_path: Path) -> None:
    """An actually existing empty directory remains a valid target."""
    result = run_engine(tmp_path)

    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "PASSED"


def test_compose_runs_the_structural_corpus() -> None:
    """Compose overrides the engine entrypoint instead of appending a module command."""
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    service = compose["services"]["iacsecbench"]

    assert service["entrypoint"] == ["python3", "-m", "evaluation.corpus"]
    assert service["command"] == ["--report", "--mode", "structural"]
