"""Offline regression checks for the independent P1 corpus and generated reports."""

import csv
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest
from typer.testing import CliRunner

from pbd_toolkit.analytics.queries import AnalyticsQueries
from pbd_toolkit.analytics.store import AnalyticsStore
from pbd_toolkit.api.scanner_service import ScannerService
from pbd_toolkit.core.cli import app
from pbd_toolkit.core.entity_types import CANONICAL_TYPES, canonical_for
from pbd_toolkit.eval.dataset import load_dataset
from pbd_toolkit.eval.extraction import extract_text, run_extraction_eval
from pbd_toolkit.eval.runner import run_evaluation
from scripts.generate_p1 import SETS, generate, package, parse_case

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("p1")
    generate(root)
    return root


@pytest.fixture(scope="module")
def documents(corpus):
    return json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))[
        "documents"
    ]


def test_all_types_have_examples(corpus):
    docs = [doc for group in SETS for doc in load_dataset(corpus / f"{group}.json")]
    assert len({doc.id for doc in docs}) == len(docs)
    assert {a.type for doc in docs for a in doc.annotations} == CANONICAL_TYPES
    for doc in docs:
        for a in doc.annotations:
            assert a.text and doc.text[a.start : a.end] == a.text
        if doc.id.startswith(("context_", "diagnostics-")):
            folder = "context" if doc.id.startswith("context_") else "diagnostics"
            assert (corpus / folder / f"{doc.id}.txt").read_text(
                encoding="utf-8"
            ) == doc.text


@pytest.mark.parametrize(("language", "minimum"), [("de", 150), ("en", 100)])
def test_language_profiles(corpus, language, minimum):
    regex = load_dataset(corpus / f"regex_{language}.json")
    context = load_dataset(corpus / f"context_{language}.json")
    assert sum(len(d.annotations) for d in regex + context) >= minimum
    counts = Counter(a.type for d in regex for a in d.annotations)
    assert len(counts) >= 8 and min(counts.values()) >= 10
    scores = run_evaluation(regex, ["regex"])
    assert scores.micro.fp == 0
    for kind in counts:
        assert scores.f1_for(kind) == 1, (kind, scores.per_type.get(kind))


def test_false_positive_budget(corpus):
    negatives = load_dataset(corpus / "negatives.json")
    assert len(negatives) >= 20 and all(not doc.annotations for doc in negatives)
    assert run_evaluation(negatives, ["regex"]).micro.fp == 0
    # Keep the harder cases visible. Allow improvements without requiring a test edit.
    diagnostics = load_dataset(corpus / "diagnostics.json")
    assert len(diagnostics) >= 11
    metrics = run_evaluation(diagnostics, ["regex"]).micro
    assert metrics.fp <= 4 and metrics.fn <= 4, metrics


def test_extraction(corpus, documents):
    assert len(documents) == 140
    assert {corpus / d["file"] for d in documents} == set((corpus / "scan").iterdir())
    result = run_extraction_eval(corpus / "manifest.json")
    assert not [r for r in result.per_file if r.missing or r.forbidden_hits]
    for d in documents:
        if "kontakt-positive." in d["file"]:
            text = extract_text(corpus / d["file"])
            assert text.count(d["findings"][0]["text"]) == 1, d["file"]


@pytest.mark.parametrize("fmt", ["json", "csv", "csv-raw"])
def test_cli_reports(corpus, documents, fmt, tmp_path):
    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(corpus / "scan"),
            "--regex",
            "--format",
            fmt,
            "--output-dir",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.output
    suffix = "csv" if fmt == "csv-raw" else fmt
    (report,) = tmp_path.rglob(f"*_findings.{suffix}")
    if fmt == "json":
        data = json.loads(report.read_text(encoding="utf-8"))
        coverage = data["metadata"]["coverage"]
        assert coverage["complete"] and coverage["files"]["scanned_completely"] == len(
            documents
        )
        actual = Counter(
            (Path(f["file"]).name, f["metadata"]["canonical_type"], f["text"])
            for f in data["findings"]
        )
    else:
        with report.open(encoding="utf-8", newline="") as stream:
            actual = Counter(
                (Path(row["File"]).name, canonical_for(row["Type"]), row["Match"])
                for row in csv.DictReader(stream)
            )

    # International phone numbers keep their plus in machine-readable exports.
    def expected_text(text):
        return "'" + text if fmt == "csv" and text.startswith("+") else text

    expected = Counter(
        (Path(d["file"]).name, f["type"], expected_text(f["text"]))
        for d in documents
        for f in d["findings"]
    )
    assert actual == expected


def test_api_findings(corpus, documents, tmp_path):
    # Analytics stores the type and file, but deliberately omits the original value.
    scan = str(corpus / "scan")
    store = AnalyticsStore(db_path=str(tmp_path / "analytics.db"))
    try:
        service = ScannerService(store, allowed_scan_roots=[scan])
        try:
            session = service.start_scan(scan, engines=["regex"])
        finally:
            service.shutdown()
        queries = AnalyticsQueries(store._db)
        detail = queries.get_session_detail(session)
        assert detail["status"] == "completed" and detail["files_processed"] == len(
            documents
        )
        expected = Counter(
            (Path(d["file"]).name, f["type"]) for d in documents for f in d["findings"]
        )
        rows = queries.get_findings(session, limit=expected.total() + 1)
        assert (
            Counter(
                (Path(r["file_path"]).name, canonical_for(r["pii_type"]))
                for r in rows["findings"]
            )
            == expected
        )
    finally:
        store.close()


def test_package(tmp_path):
    archive = tmp_path / "p1.zip"
    package(archive)
    second = tmp_path / "second.zip"
    package(second)
    assert archive.read_bytes() == second.read_bytes()
    with ZipFile(archive) as z:
        sums = z.read("SHA256SUMS").decode().splitlines()
        assert set(sums) == {
            f"{sha256(z.read(name)).hexdigest()}  {name}"
            for name in z.namelist()
            if name != "SHA256SUMS"
        }
        z.extractall(tmp_path / "result")
    result = run_extraction_eval(tmp_path / "result/manifest.json")
    assert (
        len(result.per_file) == 140 and result.recall == 1 and not result.forbidden_hits
    )


def test_invalid_marker():
    with pytest.raises(ValueError, match="broken"):
        parse_case("broken", "Text {EMAIL|unclosed")


def test_preserve_repeated_fences_and_literal_markup(tmp_path):
    path = tmp_path / "notes.md"
    block = "```\nuser_one_two@example.test\n```"
    path.write_text(
        f"# Intro\n{block}\n~~~\n<internal>\n~~~\n{block}", encoding="utf-8"
    )
    text = extract_text(path)
    assert text.count(block) == 2
    assert "<internal>" in text and "Intro" in text
