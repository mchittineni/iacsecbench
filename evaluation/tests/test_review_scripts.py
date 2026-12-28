"""The local review scripts must not report a good result when they checked nothing."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def run(script, *args, cwd=None):
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *map(str, args)],
        capture_output=True,
        text=True,
        cwd=cwd,
    )


def git(repo, *args):
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
    subprocess.run(  # nosec B603, B607
        ["git", *identity, *args], cwd=repo, check=True, capture_output=True
    )


@pytest.fixture
def repo(tmp_path):
    """A repository with one clean file on main and one more, with a finding, on feature."""
    root = tmp_path / "repo"
    (root / "sub").mkdir(parents=True)
    git(root, "init", "-b", "main")
    (root / "old.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-m", "first")
    git(root, "checkout", "-b", "feature")
    (root / "sub" / "new.py").write_text("# TODO later\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-m", "second")
    return root


def test_pr_analyzer_fails_on_an_unknown_branch(repo):
    result = run("pr_analyzer.py", repo, "--base", "no-such-branch", "--head", "HEAD")

    assert result.returncode == 2
    assert "no-such-branch" in result.stderr
    assert "Risk" not in result.stdout


@pytest.mark.parametrize("option", ["--base", "--head"])
def test_pr_analyzer_needs_both_ends_of_the_diff(repo, option):
    result = run("pr_analyzer.py", repo, option, "main")

    assert result.returncode == 2
    assert "--base and --head must be given together" in result.stderr


@pytest.mark.parametrize(("folder", "name"), [(".", "sub/new.py"), ("sub", "new.py")])
def test_pr_analyzer_reads_the_diff_of_the_target(repo, tmp_path, folder, name):
    result = run("pr_analyzer.py", repo / folder, "--base", "main", "--head", "HEAD", cwd=tmp_path)

    assert "Files analyzed: 1\n" in result.stdout
    assert f"- {name}\n" in result.stdout


def test_code_quality_checker_refuses_an_unknown_language(tmp_path):
    result = run("code_quality_checker.py", tmp_path, "--language", "pyhton")

    assert result.returncode == 2
    assert "invalid choice: 'pyhton'" in result.stderr


def test_code_quality_checker_counts_files_without_issues(tmp_path):
    (tmp_path / "clean.py").write_text("x = 1\n", encoding="utf-8")
    params = "a, b, c, d, e, f"
    (tmp_path / "issue.py").write_text(f"def g({params}):\n    pass\n", encoding="utf-8")

    result = run("code_quality_checker.py", tmp_path, "--language", "Python")

    assert "Files analyzed: 2\nTotal issues: 1\n" in result.stdout


@pytest.mark.parametrize("script", ["pr_analyzer.py", "code_quality_checker.py"])
def test_a_missing_target_is_an_error(tmp_path, script):
    result = run(script, tmp_path / "missing")

    assert result.returncode == 2
    assert "is not a directory" in result.stderr
