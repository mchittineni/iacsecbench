"""Check that Dependabot's configured update jobs match existing manifests."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_dependabot_targets_existing_manifests():
    """Catch removed directories and missing jobs when dependencies move."""
    config = yaml.safe_load(
            (ROOT / ".github/dependabot.yml").read_text(encoding="utf-8")
    )
    updates = config["updates"]
    manifests = {
        ("github-actions", "/"): ROOT / ".github/workflows/ci.yml",
        ("github-actions", "/.github/actions/*"): ROOT
        / ".github/actions/setup-pipeline/action.yml",
        ("pip", "/"): ROOT / "pyproject.toml",
        ("pip", "/experiments"): ROOT / "experiments/requirements.txt",
    }
    targets = [
        (update["package-ecosystem"], directory)
        for update in updates
        for directory in update.get("directories") or [update["directory"]]
    ]
    assert set(targets) == set(manifests)
    assert len(targets) == len(manifests), "duplicate Dependabot update job"

    for target, manifest in manifests.items():
        assert manifest.is_file(), manifest


def test_dependabot_groups_every_update_once():
    """Group every update, without proposing any of them twice."""
    config = yaml.safe_load(
            (ROOT / ".github/dependabot.yml").read_text(encoding="utf-8")
    )
    groups = config["multi-ecosystem-groups"]
    assert len(groups) == 1
    group = next(iter(groups))
    assert groups[group]["schedule"]["interval"] == "monthly"

    actions, *python = config["updates"]
    assert actions["package-ecosystem"] == "github-actions"
    assert actions["schedule"]["interval"] == "semiannually"
    assert actions["groups"]["actions"]["patterns"] == ["*"]

    for update in python:
        assert update["multi-ecosystem-group"] == group, update
        assert update["patterns"] == ["*"], update

    root_pip = next(
        update
        for update in config["updates"]
        if (update["package-ecosystem"], update.get("directory")) == ("pip", "/")
    )
    assert "experiments/**" in root_pip["exclude-paths"]
