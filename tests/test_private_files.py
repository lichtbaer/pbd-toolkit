"""Files with personal data must not be readable by other users."""

import os
import stat

import pytest
from typer.testing import CliRunner

from pbd_toolkit.analytics.database import AnalyticsDatabase
from pbd_toolkit.core.cli import app

pytestmark = pytest.mark.skipif(os.name != "posix", reason="needs POSIX file modes")


@pytest.fixture(autouse=True)
def _usual_umask():
    previous = os.umask(0o022)
    yield
    os.umask(previous)


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.parametrize(
    "fmt", ["csv", "csv-raw", "json", "jsonl", "xlsx", "html", "sarif"]
)
def test_all_files_of_a_scan_are_private(tmp_path, monkeypatch, fmt):
    if fmt == "xlsx":
        pytest.importorskip("openpyxl")
    monkeypatch.chdir(tmp_path)  # The analytics database is created here by default.
    data = tmp_path / "data"
    data.mkdir()
    (data / "a.txt").write_text("Mail a.b@example.com")
    (data / "a.txt").chmod(0o600)
    out = tmp_path / "out"
    options = ["--format", fmt, "--output-dir", str(out), "--statistics-mode"]
    options += ["--redact", "--pseudonymize", "--analytics"]
    result = CliRunner().invoke(app, ["scan", str(data), "--regex", *options])
    assert result.exit_code == 0, result.output

    files = [p for p in tmp_path.rglob("*") if p.is_file() and data not in p.parents]
    names = " ".join(p.name for p in files)
    suffix = "csv" if fmt == "csv-raw" else fmt
    for expected in (f"_findings.{suffix}", "_log.txt", "_statistics.json"):
        assert expected in names
    for expected in (".redacted.txt", ".pseudo.txt", ".db"):
        assert expected in names
    assert {p.name: oct(_mode(p)) for p in files if _mode(p) != 0o600} == {}


def test_existing_file_keeps_its_mode(tmp_path):
    path = tmp_path / "shared.db"
    path.touch()
    path.chmod(0o640)
    AnalyticsDatabase(str(path)).close()
    assert _mode(path) == 0o640
