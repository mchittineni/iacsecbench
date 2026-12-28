"""Check that Dependabot's configured update jobs match existing manifests."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_dependabot_targets_existing_manifests():
    """Catch removed directories and missing jobs when dependencies move."""
    config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"))
    updates = config["updates"]
    manifests = {
        ("github-actions", "/"): ROOT / ".github/workflows/ci.yml",
        ("pip", "/"): ROOT / "pyproject.toml",
        ("pip", "/experiments"): ROOT / "experiments/requirements.txt",
    }
    targets = [(update["package-ecosystem"], update["directory"]) for update in updates]
    assert set(targets) == set(manifests)
    assert len(targets) == len(manifests), "duplicate Dependabot update job"

    for target, manifest in manifests.items():
        assert (ROOT / target[1].lstrip("/")).is_dir(), target
        assert manifest.is_file(), manifest
