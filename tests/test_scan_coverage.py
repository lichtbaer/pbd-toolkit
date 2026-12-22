"""Content that was not read must be visible in every result of a scan."""

import json
import mailbox
import sqlite3
import zipfile
from email.message import EmailMessage

import pytest
from typer.testing import CliRunner

from core import constants, skip_counters
from core.cli import app
from file_processors.mbox_processor import MboxProcessor
from file_processors.sqlite_processor import SqliteProcessor
from file_processors.zip_processor import ZipProcessor

EXPECTED = {
    "scanned_completely": 2,
    "partly_scanned": 1,
    "no_text_found": 1,
    "unsupported_type": 3,
    "failed": 1,
    "unchanged": 0,
    "excluded": 1,
}


def _scan(path, out, *options, code=constants.EXIT_SUCCESS):
    result = CliRunner().invoke(
        app, ["scan", str(path), "--regex", "--output-dir", str(out), *options]
    )
    assert result.exit_code == code, result.output
    return result


def _metadata(out):
    (report,) = out.rglob("*_findings.json")
    return json.loads(report.read_text())["metadata"]


@pytest.fixture
def mixed(tmp_path):
    """One or more files for every status except "unchanged"."""
    image = pytest.importorskip("PIL.Image")
    data = tmp_path / "data"
    data.mkdir()
    (data / "clean.txt").write_text("nothing here\n")
    (data / "empty.txt").write_text("")  # Nothing to read, so nothing was missed.
    (data / "old.doc").write_bytes(b"\xd0\xcf\x11\xe0")
    (data / "LICENSE").write_text("no extension")
    image.new("RGB", (40, 40)).save(data / "photo.png")
    image.new("RGB", (40, 40)).save(data / "scan.pdf")  # A page that is one image.
    (data / "broken.docx").write_bytes(b"not a document")
    (data / "skip.bak").write_text("x")
    with zipfile.ZipFile(data / "mixed.zip", "w") as archive:
        archive.writestr("note.txt", "nothing here")
        archive.writestr("report.pdf", b"%PDF-1.4 compressed content")
    return data


@pytest.fixture(autouse=True)
def _no_ocr(monkeypatch):
    monkeypatch.setattr("file_processors.pdf_processor._ocr_available", lambda: False)


def test_every_file_has_exactly_one_status(mixed, tmp_path):
    out = tmp_path / "out"
    _scan(mixed, out, "--format", "json", "--exclude", "*.bak")
    metadata = _metadata(out)
    coverage = metadata["coverage"]

    assert coverage["files"] == EXPECTED
    assert sum(coverage["files"].values()) == metadata["total_files"] == 9
    assert coverage["complete"] is False
    assert coverage["unsupported_by_extension"] == {
        ".doc": 1,
        ".png": 1,
        "(none)": 1,
    }
    assert coverage["partly_scanned_files"] == [
        {"file": str(mixed / "mixed.zip"), "reasons": ["zip_entry_unreadable"]}
    ]
    assert coverage["no_text_files"] == [str(mixed / "scan.pdf")]
    # The image was not analysed, because no engine for images is selected.
    assert metadata["analyzed_files"] == 5


def test_console_summaries_show_the_coverage(mixed, tmp_path, monkeypatch):
    monkeypatch.setenv("LANGUAGE", "en")
    text = _scan(mixed, tmp_path / "a", "--exclude", "*.bak").output
    assert "Type not supported: 3 (" in text
    assert "Not everything was read" in text

    output = _scan(mixed, tmp_path / "b", "--summary-format", "json").output
    summary = json.JSONDecoder().raw_decode(output, output.index('{\n  "start_time"'))[
        0
    ]
    assert summary["coverage"]["files"]["failed"] == 1
    assert "no_text_files" not in summary["coverage"]  # Only numbers, no paths.


@pytest.mark.parametrize("fmt", ["html", "sarif", "jsonl", "xlsx"])
def test_other_formats_contain_the_coverage(mixed, tmp_path, fmt):
    if fmt == "xlsx":
        pytest.importorskip("openpyxl")
    out = tmp_path / "out"
    _scan(mixed, out, "--format", fmt)
    (report,) = out.rglob(f"*_findings.{fmt}")
    if fmt == "xlsx":
        with zipfile.ZipFile(report) as archive:
            content = "".join(
                archive.read(n).decode() for n in archive.namelist() if "xl/" in n
            )
    else:
        content = report.read_text()
    assert "unsupported_type" in content or "unsupported type" in content


def test_fail_on_incomplete(mixed, tmp_path):
    out = tmp_path / "out"
    _scan(
        mixed,
        out,
        "--fail-on-incomplete",
        "--quiet",
        code=constants.EXIT_SCAN_INCOMPLETE,
    )
    # Excluding a file on purpose, or having nothing unread, is complete.
    options = ["--fail-on-incomplete"]
    for pattern in ("*.bak", "*.doc", "LICENSE", "*.png", "*.pdf", "*.docx", "*.zip"):
        options += ["--exclude", pattern]
    _scan(mixed, tmp_path / "out2", *options)


def test_findings_take_precedence_over_incomplete(mixed, tmp_path):
    (mixed / "iban.txt").write_text("IBAN DE89370400440532013000\n")
    _scan(
        mixed,
        tmp_path / "out",
        "--fail-on-incomplete",
        "--fail-on-severity",
        "HIGH",
        code=constants.EXIT_FINDINGS_ABOVE_THRESHOLD,
    )


def test_stop_count_is_incomplete(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    for name in "abc":
        (data / f"{name}.txt").write_text("nothing here\n")
    _scan(
        data,
        tmp_path / "out",
        "--stop-count",
        "1",
        "--fail-on-incomplete",
        code=constants.EXIT_SCAN_INCOMPLETE,
    )


def test_unreadable_directory_is_reported(tmp_path, monkeypatch):
    data = tmp_path / "data"
    (data / "locked").mkdir(parents=True)
    (data / "a.txt").write_text("nothing here\n")

    import os

    scandir = os.scandir

    def deny(path="."):
        if str(path).endswith("locked"):
            raise PermissionError(13, "Permission denied", str(path))
        return scandir(path)

    monkeypatch.setattr(os, "scandir", deny)
    out = tmp_path / "out"
    _scan(data, out, "--format", "json")
    metadata = _metadata(out)
    assert metadata["coverage"]["unreadable_directories"] == [str(data / "locked")]
    assert metadata["coverage"]["files"]["failed"] == 0
    assert metadata["coverage"]["complete"] is False
    assert metadata["error_count"] == 1


def test_unchanged_files_count_as_read(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "a.txt").write_text("nothing here\n")
    options = ["--incremental", "--cache-path", str(tmp_path / "c.db"), "--format=json"]
    _scan(data, tmp_path / "1", *options)
    _scan(data, tmp_path / "2", *options, "--fail-on-incomplete")
    assert _metadata(tmp_path / "2")["coverage"]["files"]["unchanged"] == 1


def test_file_without_text_is_not_cached_as_clean(mixed, tmp_path):
    options = ["--incremental", "--cache-path", str(tmp_path / "c.db"), "--format=json"]
    for run in ("1", "2"):
        _scan(mixed, tmp_path / run, *options)
        assert _metadata(tmp_path / run)["coverage"]["no_text_files"]


def test_archive_records_unread_entries(tmp_path):
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("ok.txt", "text")
        archive.writestr(".env", "PASSWORD=x")
        archive.writestr(".DS_Store", "x")
        archive.writestr("__MACOSX/._ok.txt", "x")
        archive.writestr("table.xlsx", b"PK\x03\x04\x00\x00")
    skip_counters.drain()
    list(ZipProcessor().extract_text(str(path)))
    assert skip_counters.drain() == {"zip_entry_hidden": 1, "zip_entry_unreadable": 1}


def test_mbox_records_unread_attachments(tmp_path):
    message = EmailMessage()
    message["From"] = "a@example.com"
    message.set_content("body")
    message.add_attachment(b"x", maintype="application", subtype="x-unknown")
    box = mailbox.mbox(tmp_path / "a.mbox")
    box.add(message)
    box.close()
    skip_counters.drain()
    list(MboxProcessor().extract_text(str(tmp_path / "a.mbox")))
    assert skip_counters.drain() == {"mbox_attachment_unsupported": 1}


def test_sqlite_records_unread_columns_and_tables(tmp_path):
    path = tmp_path / "a.db"
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE people (name TEXT, "e-mail" TEXT)')
        conn.execute('CREATE TABLE "old people" (name TEXT)')
    skip_counters.drain()
    list(SqliteProcessor().extract_text(str(path)))
    assert skip_counters.drain() == {
        "sqlite_column_name_unsupported": 1,
        "sqlite_table_name_unsupported": 1,
    }
