"""Exercise the baseline wrapper without executing scanners or touching results."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "experiments" / "run_baselines.sh"


@pytest.mark.parametrize(("scan_status", "bin_name"), [(17, "bin"), (0, "bin with spaces")])
def test_baseline_wrapper_propagates_scanner_status(tmp_path, scan_status, bin_name):
    bash = shutil.which("bash")
    if not bash or os.name != "posix":
        pytest.skip("baseline wrapper requires a POSIX shell")
    experiments = tmp_path / "experiments"
    experiments.mkdir()
    script = experiments / "run_baselines.sh"
    shutil.copyfile(SCRIPT, script)

    bin_dir = tmp_path / bin_name
    bin_dir.mkdir()
    trace_file = tmp_path / "calls.txt"
    python = bin_dir / "python3"
    python.write_text(
        "#!/usr/bin/env bash\n"
        'printf "%s\\n" "$*" >> "$TRACE_FILE"\n'
        'if [[ "$*" == "-m evaluation.run_baselines --all "* ]]; then\n'
        '  exit "$SCAN_STATUS"\n'
        "fi\n"
        'if [[ "$*" == "--version" ]]; then echo "Python test stub"; fi\n',
        encoding="utf-8",
    )
    python.chmod(0o755)

    result = subprocess.run(
        [bash, str(script)],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
            "TRACE_FILE": str(trace_file),
            "SCAN_STATUS": str(scan_status),
            "VALIDATE": "structural",
            "REPEATS": "1",
            "LEVEL": "control",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == scan_status, result.stdout + result.stderr
    calls = trace_file.read_text(encoding="utf-8").splitlines()
    assert calls[:3] == [
        "--version",
        "-m evaluation.run_baselines --list-tools",
        "-m evaluation.corpus --report --mode structural --latex --json results/corpus_report.json",
    ]
    assert calls[3] == "-m evaluation.run_baselines --all --repeats 1 --validate structural"
    if scan_status:
        assert "did not complete (exit 17)" in result.stdout + result.stderr
        assert len(calls) == 4
    else:
        assert calls[4:] == [
            "-m evaluation.normalize --emit-unmapped",
            "-m evaluation.analyze --level control",
        ]
