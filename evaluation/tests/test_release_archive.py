"""Exercise the release archive step without publishing a GitHub release."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_release_archive_is_a_self_contained_replication_package(tmp_path):
    """Run the workflow's packaging command and check the extracted figures."""
    bash = shutil.which("bash")
    git = shutil.which("git")
    if not bash or not git:
        pytest.skip("release archive requires bash and git")

    config = yaml.safe_load(
        (ROOT / ".github/workflows/release-please.yml").read_text(encoding="utf-8")
    )
    steps = config["jobs"]["release-please"]["steps"]
    command = next(step["run"] for step in steps if step["name"] == "Build Benchmark Archives")

    # Use a disposable checkout, also allowing the tests to run from a ZIP
    # without an existing .git directory. Never generate files in the source tree.
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    for folder in (
        "benchmark",
        "evaluation",
        "experiments",
        "infrastructure",
        "leaderboard",
        "results",
        "security_framework",
        "scripts",
        "paper",
        "terraform",
        "docs",
    ):
        shutil.copytree(
            ROOT / folder,
            checkout / folder,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".terraform"),
        )
    for filename in (
        "pyproject.toml",
        ".checkov.yaml",
        "README.md",
        "REPLICATION.md",
        "CITATION.cff",
        "LICENSE",
    ):
        shutil.copyfile(ROOT / filename, checkout / filename)

    subprocess.run([git, "init", "-q"], cwd=checkout, check=True)
    subprocess.run([git, "add", "-A"], cwd=checkout, check=True)
    subprocess.run(
        [
            git,
            "-c",
            "user.name=Test Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "Fixture",
        ],
        cwd=checkout,
        check=True,
    )
    (checkout / "local-cache.txt").write_text("not tracked", encoding="utf-8")
    subprocess.run(
        [bash, "-eu", "-c", command],
        cwd=checkout,
        env={**os.environ, "REF_NAME": "v-test"},
        check=True,
        capture_output=True,
    )

    with ZipFile(checkout / "release-artifacts/iacsecbench-v-test.zip") as archive:
        names = set(archive.namelist())
        assert {
            "scripts/compliance_checker.py",
            "paper/Makefile",
            "paper/figures/pipeline_architecture.pdf",
            "REPLICATION.md",
        } <= names
        assert "local-cache.txt" not in names
        archive.extractall(tmp_path / "unpacked")
    subprocess.run(
        [sys.executable, "-m", "experiments.generate_figures", "--check"],
        cwd=tmp_path / "unpacked",
        check=True,
        capture_output=True,
    )
