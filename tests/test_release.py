"""The version has one source, and the release notes come from the changelog."""

import subprocess
import tomllib
from importlib import metadata
from pathlib import Path

import pytest

from pbd_toolkit.core import constants

ROOT = Path(__file__).resolve().parents[1]


def _release_notes(version):
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / "release_notes.sh"), version],
        capture_output=True,
        text=True,
    )


def test_version_is_the_one_of_the_installed_package():
    assert constants.VERSION == metadata.version("pbd-toolkit")


def test_api_reports_the_version(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from pbd_toolkit.api.app import create_app

    app = create_app(str(tmp_path / "a.db"), allow_unauthenticated=True)
    with TestClient(app) as client:
        assert client.get("/api/v1/health").json()["version"] == constants.VERSION
        info = client.get("/openapi.json").json()["info"]
    assert info["version"] == constants.VERSION


def test_release_notes_are_one_section_of_the_changelog():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    # "Unreleased", or the version while a release is prepared.
    latest = changelog.split("\n## [", 1)[1].split("]", 1)[0]
    result = _release_notes(latest)
    assert result.returncode == 0
    assert result.stdout.strip() in changelog
    assert "\n## " not in result.stdout


def test_a_version_without_release_notes_is_rejected():
    result = _release_notes("0.0.0")
    assert result.returncode == 1
    assert "no text for version 0.0.0" in result.stderr


def test_the_current_version_is_in_the_changelog_or_unreleased():
    with open(ROOT / "pyproject.toml", "rb") as f:
        version = tomllib.load(f)["project"]["version"]
    assert any(_release_notes(v).returncode == 0 for v in (version, "Unreleased"))
