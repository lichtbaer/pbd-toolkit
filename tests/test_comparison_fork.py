"""Exercise the fork adapter against the shipped processors and rules."""

import hashlib
import json
from importlib.resources import files

from docx import Document

from pbd_toolkit.core.engines import RegexEngine
from pbd_toolkit.core.exceptions import EngineError
from pbd_toolkit.file_processors import PdfProcessor
from scripts.comparison.fork import run
from scripts.pdf_fixture import build_pdf


def test_repeated_hits_and_exact_whitelist(tmp_path):
    text = "Grüße: a.b@example.test ab@example.test a.b@example.test axb@example.test"
    name = "repeated.txt"
    (tmp_path / name).write_text(text, encoding="utf-8")
    result = run(tmp_path, [name], ())
    assert (
        result["config"]["rules_sha256"]
        == hashlib.sha256(
            files("pbd_toolkit.core").joinpath("config_types.json").read_bytes()
        ).hexdigest()
    )
    doc = result["documents"][name]
    assert doc["status"] == "ok"
    assert doc["text"] == text
    hits = doc["hits"]
    assert [hit["type"] for hit in hits] == ["EMAIL"] * 4
    assert [hit["start"] for hit in hits] == [7, 24, 40, 57]
    for hit in hits:
        assert text[hit["start"] : hit["end"]] == hit["text"]
    filtered = run(tmp_path, [name], ("a.b@example.test", "b@example.test"))
    assert filtered["documents"][name]["hits"] == [hits[1], hits[3]]


def test_extract_documents_separately_and_record_failures(tmp_path):
    (tmp_path / "example.html").write_text("<p>Adresse: <b>192.0.2.1</b></p>")
    word = Document()
    paragraph = word.add_paragraph("IBAN: DE89 3704 0044")
    paragraph.add_run(" 0532 0130 00").bold = True
    word.save(tmp_path / "example.docx")
    (tmp_path / "example.pdf").write_bytes(
        build_pdf(["Kontakt: mail@example.test", "Kontakt: mail@example.test"])
    )
    (tmp_path / "broken.docx").write_bytes(b"not a zip")
    (tmp_path / "empty.txt").write_bytes(b"")
    names = sorted(file.name for file in tmp_path.iterdir())
    docs = run(tmp_path, names, ())["documents"]
    assert docs["broken.docx"]["reason"] == "extraction_error"
    assert docs["empty.txt"]["reason"] == "empty_extraction"
    for name in ("broken.docx", "empty.txt"):
        assert docs[name]["status"] == "failed"
        assert not docs[name]["hits"]
    assert str(tmp_path) not in json.dumps(docs)
    for name, labels in (
        ("example.pdf", ["EMAIL", "EMAIL"]),
        ("example.html", ["IP_ADDRESS"]),
        ("example.docx", ["IBAN"]),
    ):
        doc = docs[name]
        assert doc["status"] == "ok"
        assert [hit["type"] for hit in doc["hits"]] == labels
        for hit in doc["hits"]:
            assert doc["text"][hit["start"] : hit["end"]] == hit["text"]


def test_partial_results_never_look_complete(tmp_path, monkeypatch):
    def interrupted_pdf(self, path):
        yield "partial@example.test"
        raise ValueError(path)

    monkeypatch.setattr(PdfProcessor, "extract_text", interrupted_pdf)
    doc = run(tmp_path, ["partial.pdf"], ())["documents"]["partial.pdf"]
    assert doc["status"] == "partial"
    assert doc["reason"] == "extraction_error"
    assert doc["hits"][0]["text"] == "partial@example.test"

    def interrupted_detection(self, text):
        raise EngineError("failure")

    monkeypatch.setattr(RegexEngine, "detect", interrupted_detection)
    (tmp_path / "example.txt").write_text("mail@example.test")
    doc = run(tmp_path, ["example.txt"], ())["documents"]["example.txt"]
    assert doc["status"] == "partial"
    assert doc["reason"] == "detection_error"


def test_whitelist_timeout_retains_hit_and_marks_partial(tmp_path, monkeypatch):
    def timeout(*args, **kwargs):
        raise TimeoutError

    # Only the whitelist lookup fails. The actual regex engine still runs.
    monkeypatch.setattr("pbd_toolkit.core.matches.evaluate_regex", timeout)
    (tmp_path / "example.txt").write_text("mail@example.test")
    doc = run(tmp_path, ["example.txt"], ("mail@example.test",))["documents"][
        "example.txt"
    ]
    assert doc["status"] == "partial"
    assert doc["reason"] == "whitelist_error"
    assert doc["hits"][0]["text"] == "mail@example.test"
