"""Offline acceptance checks for the P1 format, recovery and reporting package."""

import json
import shutil
from collections import Counter
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest
from typer.testing import CliRunner

from pbd_toolkit.analytics.queries import AnalyticsQueries
from pbd_toolkit.analytics.store import AnalyticsStore
from pbd_toolkit.api.scanner_service import ScannerService
from pbd_toolkit.core import constants, skip_counters
from pbd_toolkit.core.cli import app
from pbd_toolkit.core.entity_types import canonical_for
from pbd_toolkit.core.matches import PiiMatch
from pbd_toolkit.core.pseudonymizer import pseudonymize_files
from pbd_toolkit.core.redactor import redact_files
from pbd_toolkit.eval.extraction import run_extraction_eval
from pbd_toolkit.file_processors import FileProcessorRegistry, ImageProcessor, embedded
from scripts.generate_p1_coverage import generate, package
from scripts.p1_documents import message

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("p1")
    generate(root)
    return root


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def scan(folder, output, *options, code=0):
    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(folder),
            "--regex",
            "--format",
            "json",
            "--output-dir",
            str(output),
            *options,
        ],
    )
    assert result.exit_code == code, result.output
    (report,) = output.rglob("*_findings.json")
    return read(report)


def test_formats(corpus, tmp_path):
    result = run_extraction_eval(corpus / "manifest.json")
    assert result.total_expected == 123
    assert not [r for r in result.per_file if r.missing or r.forbidden_hits]
    assert not skip_counters.drain()
    docs = read(corpus / "manifest.json")["documents"]
    assert {corpus / d["file"] for d in docs} == set((corpus / "formats").iterdir())
    data = scan(
        corpus / "formats",
        tmp_path,
        "--text-chunk-size",
        "65536",
        "--text-chunk-overlap",
        "128",
    )
    coverage = data["metadata"]["coverage"]
    assert coverage["complete"] and coverage["files"]["scanned_completely"] == 38
    # Compare each address in nested containers, including the later attachments.
    expected = Counter(
        (Path(d["file"]).name, value)
        for d in docs
        for snippet in d["expected"]
        for value in snippet.split()
        if "@" in value
    )
    actual = Counter(
        (Path(f["file"]).name, f["text"])
        for f in data["findings"]
        if f["type"] == "REGEX_EMAIL"
    )
    assert actual == expected


def test_incomplete_files_keep_readable_findings(corpus, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "pbd_toolkit.file_processors.pdf_processor._ocr_available", lambda: False
    )
    expected = read(corpus / "coverage.json")
    data = scan(
        corpus / "coverage",
        tmp_path,
        "--exclude",
        "*.bak",
        "--fail-on-incomplete",
        code=constants.EXIT_SCAN_INCOMPLETE,
    )
    coverage = data["metadata"]["coverage"]
    assert not coverage["complete"]
    assert Counter(coverage["files"]) == Counter(d["status"] for d in expected.values())
    assert {
        Path(d["file"]).name: d["reasons"] for d in coverage["partly_scanned_files"]
    } == {name: [d["reason"]] for name, d in expected.items() if d["reason"]}
    assert [Path(f).name for f in coverage["no_text_files"]] == ["image.pdf"]
    assert Counter(
        (Path(f["file"]).name, f["text"]) for f in data["findings"]
    ) == Counter((name, email) for name, d in expected.items() for email in d["emails"])


def test_incremental(corpus, tmp_path):
    args = ["--incremental", "--cache-path", str(tmp_path / "cache.db")]
    # Only clean files are cached. Findings must reappear on every scan.
    folder = tmp_path / "input"
    shutil.copytree(corpus / "reports-input", folder)
    clean = folder / "clean.txt"
    clean.write_bytes(b"nothing here")
    first = scan(folder, tmp_path / "first", *args)
    assert len(first["findings"]) == 7
    second = scan(folder, tmp_path / "second", *args)
    assert second["metadata"]["coverage"]["files"]["unchanged"] == 1
    assert reported(first) == reported(second)
    clean.write_bytes(b"new@example.test")
    third = scan(folder, tmp_path / "third", *args)
    assert third["metadata"]["coverage"]["files"]["unchanged"] == 0
    assert reported(third) - reported(first) == Counter(
        {("clean.txt", "EMAIL", "new@example.test", "MEDIUM"): 1}
    )


@pytest.mark.parametrize("magic", [False, True])
def test_file_routing(corpus, tmp_path, monkeypatch, magic):
    # Use known MIME results for deterministic tests even without libmagic.
    def detect(self, path):
        return "application/pdf" if path.endswith(".unknown") else "text/plain"

    monkeypatch.setattr(
        "pbd_toolkit.core.file_type_detector.FileTypeDetector.detect_type", detect
    )
    options = ["--use-magic-detection"] if magic else []
    data = scan(corpus / "routing", tmp_path, *options)
    names = {"log.txt"}
    if magic:
        names.update(["README", ".env", "test.log", "report.unknown"])
    assert {Path(f["file"]).name for f in data["findings"]} == names
    assert isinstance(FileProcessorRegistry.get_processor(".tif"), ImageProcessor)
    assert data["metadata"]["coverage"]["files"]["unsupported_type"] == 6 - len(names)


def expected_reports(corpus):
    return Counter(
        (name, *finding)
        for name, rows in read(corpus / "reports.json").items()
        for finding in rows
    )


def reported(data):
    return Counter(
        (Path(f["file"]).name, canonical_for(f["type"]), f["text"], f["severity"])
        for f in data["findings"]
    )


@pytest.mark.parametrize(
    "mode", ["normal", "whitelist", "severity", "threshold", "combined"]
)
def test_reporting(corpus, tmp_path, mode):
    expected = expected_reports(corpus)
    args = []
    code = 0
    if mode in {"whitelist", "combined"}:
        args += ["--whitelist", str(corpus / "whitelist.txt")]
        expected = Counter(
            row for row in expected.elements() if row[2] != "team@example.test"
        )
    if mode == "combined":
        args += ["--deduplicate"]
        expected = Counter(expected.keys())
    if mode == "severity":
        args += ["--min-severity", "HIGH"]
        expected = Counter(
            row for row in expected.elements() if row[3] in {"HIGH", "CRITICAL"}
        )
    if mode == "threshold":
        args += ["--fail-on-severity", "CRITICAL"]
        code = constants.EXIT_FINDINGS_ABOVE_THRESHOLD
    data = scan(corpus / "reports-input", tmp_path, *args, code=code)
    assert reported(data) == expected


def test_api_deduplication(corpus, tmp_path):
    root = str(corpus / "reports-input")
    store = AnalyticsStore(db_path=str(tmp_path / "stats.db"))
    try:
        service = ScannerService(store, allowed_scan_roots=[root])
        try:
            sid = service.start_scan(root, engines=["regex"], deduplicate=True)
        finally:
            service.shutdown()
        queries = AnalyticsQueries(store._db)
        assert queries.get_session_detail(sid)["status"] == "completed"
        rows = queries.get_findings(sid)["findings"]
        assert Counter(
            (Path(f["file_path"]).name, canonical_for(f["pii_type"]), f["severity"])
            for f in rows
        ) == Counter(
            (name, kind, severity)
            for name, kind, _, severity in expected_reports(corpus)
        )
    finally:
        store.close()


@pytest.mark.parametrize("dedup", [False, True])
def test_sanitized_copies(corpus, tmp_path, dedup):
    options = ["--deduplicate"] if dedup else []
    data = scan(
        corpus / "reports-input", tmp_path, "--redact", "--pseudonymize", *options
    )
    expected = expected_reports(corpus)
    assert reported(data) == (Counter(expected.keys()) if dedup else expected)
    for folder, suffix in (("redacted", "redacted"), ("pseudonymized", "pseudo")):
        copies = tmp_path / folder
        txt = (copies / f"kunde.txt.{suffix}.txt").read_text(encoding="utf-8")
        csv = (copies / f"team.csv.{suffix}.txt").read_text(encoding="utf-8")
        for _, _, value, _ in expected:
            assert value not in txt and value not in csv
        first, second, third, *_ = txt.splitlines()
        team = first.removeprefix("Team: ")
        contact = second.removeprefix("Büro: ")
        assert team and contact and third == f"Mail: {contact}"
        assert csv == f"Team;Email\nArchiv;{contact}\nPost;{team}\n"
        if folder == "redacted":
            assert txt.count("[REDACTED:REGEX_EMAIL]") == 3
            assert "[REDACTED:REGEX_IBAN]" in txt
            assert "[REDACTED:REGEX_CREDIT_CARD]" in txt


@pytest.mark.parametrize("writer", [redact_files, pseudonymize_files])
def test_unresolved_source_does_not_export_raw_content(tmp_path, writer):
    path = tmp_path / "original.html"
    path.write_text("<p>test&#64;example.test</p>", encoding="utf-8")
    match = PiiMatch(
        file=str(path), text="test@example.test", type="REGEX_EMAIL", char_offset=0
    )
    out = tmp_path / "safe"
    assert not writer({str(path): [match]}, str(out))
    assert not list(out.iterdir())


@pytest.mark.parametrize("over", [False, True])
def test_attachment_limits(over):
    nesting = embedded.Nesting()
    skip_counters.drain()
    assert embedded.reserve_attachment(nesting, "mail", 50 + over) == (not over)
    assert embedded.reserve_attachment_bytes(
        nesting, "mail", 50 * 1024 * 1024 + over
    ) == (not over)
    assert skip_counters.drain() == (
        {"mail_limit_reached": 1, "mail_oversized": 1} if over else {}
    )


@pytest.mark.parametrize("depth", [3, 4])
def test_nested_message_depth(depth, tmp_path):
    body = b"inner@example.test"
    name = "child.txt"
    for level in range(depth):
        body = message("outer@example.test", {name: body})
        name = f"level{level}.eml"
    src = tmp_path / "input"
    src.mkdir()
    (src / name).write_bytes(body)
    data = scan(src, tmp_path / "output")
    texts = {f["text"] for f in data["findings"]}
    assert "outer@example.test" in texts
    assert ("inner@example.test" in texts) == (depth == 3)
    coverage = data["metadata"]["coverage"]
    assert coverage["complete"] == (depth == 3)
    if depth == 4:
        assert coverage["partly_scanned_files"][0]["reasons"] == [
            "eml_attachment_too_deep"
        ]


def test_zip_package(tmp_path):
    path = tmp_path / "coverage.zip"
    package(path)
    original = path.read_bytes()
    package(path)
    assert path.read_bytes() == original
    with ZipFile(path) as z:
        assert set(z.read("SHA256SUMS").decode().splitlines()) == {
            f"{sha256(z.read(name)).hexdigest()}  {name}"
            for name in z.namelist()
            if name != "SHA256SUMS"
        }
        z.extractall(tmp_path / "unpacked")
    assert run_extraction_eval(tmp_path / "unpacked/manifest.json").recall == 1


@pytest.mark.parametrize(
    "docs,rate",
    [
        ([], None),
        (
            [
                {"text": "12345 67890", "annotations": []},
                {"text": "clean", "annotations": []},
            ],
            100,
        ),
    ],
)
def test_eval_false_positives_per_100(tmp_path, docs, rate):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(docs), encoding="utf-8")
    result = CliRunner().invoke(app, ["evaluate", str(path), "--format", "json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["false_positives_per_100_documents"] == rate
