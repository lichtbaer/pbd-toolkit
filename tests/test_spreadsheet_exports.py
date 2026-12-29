"""Harmless spreadsheet-like text, checked with file parsers only."""

import csv
import io
import json
from copy import deepcopy
from zipfile import ZipFile

import pytest
from typer.testing import CliRunner

from pbd_toolkit.core.cli import app
from pbd_toolkit.core.engines.base import DetectionResult
from pbd_toolkit.core.exceptions import OutputError
from pbd_toolkit.core.matches import PiiMatch, PiiMatchContainer
from pbd_toolkit.core.writers import CsvWriter, XlsxWriter, create_output_writer

HEADER = ["Match", "File", "Type", "Score", "Engine", "Severity"]
PHONE = "+49 176 1234567"
RISKY = [
    "=1+1",
    PHONE,
    "-12",
    "@name",
    "  =1+1",
    "\ttext",
    "\rplain",
    "\nplain",
    " \t+1",
    "\r\n-2",
    "\u00a0@label",
    "\ufeff=2",
    "\u200b+1",
    "＝1",
    "＋1",
    "－2",
    "＠name",
]
PLAIN = [
    "",
    "  text",
    "'=1+1",
    "a+b",
    "name@example.test",
    " München 😀 ",
    'a,b;"c"\r\n=1+1',
]


def _match(text="=1+1"):
    return PiiMatch(
        text=text,
        file='  +ä,文件;"a"\r\nnext',
        type="-type",
        ner_score=0.875,
        engine="@engine",
        severity="=level",
        metadata={"=key": ["+name"]},
        context_before="-before",
        context_after="@after",
        char_offset=11,
    )


@pytest.mark.parametrize("fmt", ["csv", "csv-raw"])
def test_csv_encoding_quoting_and_column_integrity(fmt, tmp_path):
    path = tmp_path / "report.csv"
    writer = create_output_writer(fmt, str(path))
    for value in RISKY + PLAIN:
        writer.write_match(_match(value))
    writer.finalize()
    assert b'"a,b;""c""\r\n=1+1"' in path.read_bytes()
    with path.open(encoding="utf-8", newline="") as stream:
        header, *rows = csv.reader(stream, delimiter=",", strict=True)
    assert header == HEADER
    prefix = "'" if fmt == "csv" else ""
    for value, row in zip(RISKY + PLAIN, rows, strict=True):
        assert row == [
            prefix + value if value in RISKY else value,
            prefix + _match().file,
            prefix + "-type",
            "0.875",
            prefix + "@engine",
            prefix + "=level",
        ]


@pytest.mark.parametrize("raw", [False, True])
def test_csv_compatibility_handle_protects_rows(raw, tmp_path):
    path = tmp_path / "rows.csv"
    writer = CsvWriter(str(path), include_header=False, raw=raw)
    handle = writer.get_writer()
    assert handle.dialect.delimiter == ","
    handle.writerow(["-2", -2, None])
    handle.writerows([["=3", "+4"], ["@test", "x"]])
    writer.finalize()
    prefix = "" if raw else "'"
    with path.open(encoding="utf-8", newline="") as stream:
        assert list(csv.reader(stream)) == [
            [prefix + "-2", "-2", ""],
            [prefix + "=3", prefix + "+4"],
            [prefix + "@test", "x"],
        ]


@pytest.mark.parametrize("fmt", ["csv", "csv-raw"])
@pytest.mark.parametrize("route", ["bare", "handle", "writer", "both"])
def test_container_streams_one_row_and_keeps_canonical_match(tmp_path, fmt, route):
    container = PiiMatchContainer()
    container.set_output_format(fmt)
    path = tmp_path / "rows.csv"
    output = io.StringIO(newline="")
    writer = create_output_writer(fmt, str(path), include_header=False)
    if route == "bare":
        container.set_csv_writer(csv.writer(output, delimiter=";"))
    if route in ("handle", "both"):
        container.set_csv_writer(writer.get_writer())
    if route in ("writer", "both"):
        container.set_output_writer(writer)
    detection = DetectionResult("=1+1", "+label", 0.75, "@engine", offset=2)
    container.add_detection_results([detection], "-file;ä")
    writer.finalize()
    (match,) = container.pii_matches
    assert (match.text, match.type, match.file, match.engine, match.char_offset) == (
        "=1+1",
        "+label",
        "-file;ä",
        "@engine",
        2,
    )
    if route == "bare":
        output.seek(0)
        rows = list(csv.reader(output, delimiter=";"))
    else:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
    prefix = "'" if fmt == "csv" else ""
    assert rows == [
        [
            prefix + "=1+1",
            prefix + "-file;ä",
            prefix + "+label",
            "0.75",
            prefix + "@engine",
            match.severity or "",
        ]
    ]


def test_xlsx_literal_text_in_every_column_and_metadata(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    path = tmp_path / "rows.xlsx"
    writer = XlsxWriter(str(path))
    values = RISKY + PLAIN + ["#N/A", "#REF!", "=" + "x" * 32766]
    for value in values:
        writer.write_match(_match(value))
    writer.write_match(PiiMatch("plain", "file", "type"))
    metadata = {
        "=1+1": "=2+2",
        "@key": "#N/A",
        "+count": 3,
        "-ok": True,
        "nested": {"x": "ä" * 6000},
    }
    before = deepcopy(metadata)
    writer.finalize(metadata)
    assert metadata == before
    with ZipFile(path) as archive:
        for index in (1, 2):
            assert b"<f>" not in archive.read(f"xl/worksheets/sheet{index}.xml")
    book = openpyxl.load_workbook(path, data_only=False)
    try:
        header, *rows = book["Findings"].rows
        assert [c.value for c in header] == HEADER
        blank = rows.pop()
        assert [c.value for c in blank[3:]] == [None, None, None]
        for value, row in zip(values, rows, strict=True):
            assert [c.data_type for c in row] == ["s", "s", "s", "n", "s", "s"]
            assert [c.value for c in row] == [
                value,
                _match().file,
                "-type",
                0.875,
                "@engine",
                "=level",
            ]
        header, *rows = book["Metadata"].rows
        assert [c.value for c in header] == ["Key", "Value"]
        for (key, value), (name, expected), kind in zip(
            rows[:4], list(metadata.items())[:4], ["s", "s", "n", "b"], strict=True
        ):
            assert (key.data_type, key.value) == ("s", name)
            assert (value.data_type, value.value) == (kind, expected)
        parts = rows[4:]
        assert len(parts) == 2
        assert all(k.value == "nested" and v.data_type == "s" for k, v in parts)
        assert json.loads("".join(v.value for _, v in parts)) == metadata["nested"]
    finally:
        book.close()


@pytest.mark.parametrize("bad", ["x" * 32768, "private\x00text", "private\ufffftext"])
@pytest.mark.parametrize("location", ["finding", "metadata key", "metadata value"])
def test_invalid_xlsx_is_never_published(tmp_path, bad, location):
    pytest.importorskip("openpyxl")
    path = tmp_path / "report.xlsx"
    writer = XlsxWriter(str(path))
    writer.write_match(_match())
    if location == "finding":
        writer.write_match(_match(bad))
    metadata = {
        bad if location == "metadata key" else "key": bad
        if location == "metadata value"
        else "value"
    }
    with pytest.raises(OutputError, match="JSON") as error:
        writer.finalize(metadata)
    assert "private" not in str(error.value)
    assert not path.exists()


def test_machine_exports_unchanged_after_spreadsheet_writes(tmp_path):
    pytest.importorskip("openpyxl")
    match = _match()
    original = deepcopy(match)
    for fmt in ("csv", "csv-raw", "xlsx", "json", "streaming-json", "jsonl"):
        path = tmp_path / fmt
        writer = create_output_writer(fmt, str(path))
        writer.write_match(match)
        writer.finalize()
        assert match == original
        if fmt in ("json", "streaming-json", "jsonl"):
            report = json.loads(path.read_text(encoding="utf-8"))
            data = report if fmt == "jsonl" else report["findings"][0]
            assert data == {
                "text": original.text,
                "file": original.file,
                "type": original.type,
                "engine": original.engine,
                "score": original.ner_score,
                "severity": original.severity,
                "metadata": original.metadata,
                "context_before": original.context_before,
                "context_after": original.context_after,
                "char_offset": 11,
            }


@pytest.mark.parametrize(
    ("fmt", "configured", "expected"),
    [
        (None, None, "'" + PHONE),
        ("csv", "csv-raw", "'" + PHONE),
        ("csv-raw", "csv", PHONE),
        (None, "csv-raw", PHONE),
        ("xlsx", None, PHONE),
    ],
)
def test_cli_export_defaults_and_precedence(tmp_path, fmt, configured, expected):
    if fmt == "xlsx":
        import openpyxl
    data = tmp_path / "data"
    data.mkdir()
    (data / "tel.txt").write_text("Tel: " + PHONE, encoding="utf-8")
    out = tmp_path / "out"
    args = ["scan", str(data), "--regex", "--output-dir", str(out), "--no-header"]
    if fmt:
        args += ["--format", fmt]
    if configured:
        config = tmp_path / "settings.json"
        config.write_text(json.dumps({"format": configured}), encoding="utf-8")
        args += ["--config", str(config)]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    if fmt == "xlsx":
        (path,) = out.glob("*_findings.xlsx")
        book = openpyxl.load_workbook(path, data_only=False)
        try:
            (row,) = book["Findings"].rows
            assert row[0].data_type == "s" and row[3].data_type == "n"
            assert row[0].value == expected
        finally:
            book.close()
    else:
        (path,) = out.glob("*_findings.csv")
        with path.open(encoding="utf-8", newline="") as stream:
            (row,) = csv.reader(stream)
        assert len(row) == 6 and row[0] == expected


def test_cli_unrepresentable_cell_fails_export(tmp_path, monkeypatch):
    from pbd_toolkit.core import constants, writers

    monkeypatch.setattr(writers, "_XLSX_CELL_LIMIT", 12)
    data = tmp_path / "input"
    data.mkdir()
    (data / "tel.txt").write_text("Tel: " + PHONE, encoding="utf-8")
    out = tmp_path / "out"
    result = CliRunner().invoke(
        app,
        ["scan", str(data), "--regex", "--format", "xlsx", "--output-dir", str(out)],
    )
    assert result.exit_code == constants.EXIT_GENERAL_ERROR
    assert not list(out.glob("*.xlsx"))
    (log,) = out.glob("*_log.txt")
    contents = log.read_text(encoding="utf-8")
    assert "Cannot export a Findings cell" in contents
    assert PHONE not in contents
