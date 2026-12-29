"""Integrity checks for the offline comparison corpus, independent of detection."""

import json
from hashlib import sha256
from pathlib import Path
from zipfile import is_zipfile

import pytest
from bs4 import BeautifulSoup
from docx import Document
from pdfminer.high_level import extract_text

from scripts.comparison import corpus


def test_reproducible_files(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    docs = corpus.materialize(a)
    assert docs == corpus.materialize(b)
    assert {d["id"] for d in docs} == {p.name for p in a.iterdir()}
    assert len(docs) == 41
    assert [d["id"] for d in docs if d["broken"]] == ["broken.docx"]
    for doc in docs:
        path = a / doc["id"]
        assert path.read_bytes() == (b / path.name).read_bytes()
        assert sha256(path.read_bytes()).hexdigest() == doc["sha256"]
        if doc["broken"]:
            assert not is_zipfile(path)
        else:
            assert _read(path) == doc["text"]


def _read(path: Path) -> str:
    if path.suffix == ".docx":
        return Document(path).paragraphs[0].text
    if path.suffix == ".pdf":
        return extract_text(path).strip()
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        return BeautifulSoup(text, "html.parser").get_text()
    return text


def test_golden_spans_and_cases(tmp_path):
    docs = corpus.materialize(tmp_path)
    cases = {d["case"]: d for d in docs if d["id"].endswith(".txt")}
    assert len(cases) == 10
    for case, doc in cases.items():
        siblings = [d for d in docs if d["case"] == case]
        assert {Path(d["id"]).suffix for d in siblings} == {
            ".txt",
            ".html",
            ".pdf",
            ".docx",
        }
        for sibling in siblings:
            assert sibling["text"] == doc["text"]
            assert sibling["annotations"] == doc["annotations"]
        for span in doc["annotations"]:
            assert span["type"] in corpus.LABELS
            assert 0 <= span["start"] < span["end"] <= len(doc["text"])
            assert doc["text"][span["start"] : span["end"]] == span["text"]

    first, other, last = cases["repeat"]["annotations"]
    assert first["text"] == last["text"] in corpus.WHITELIST
    assert other["text"] not in corpus.WHITELIST
    assert first["start"] < other["start"] < last["start"]
    mail, ip = cases["overlap"]["annotations"]
    assert mail["start"] == ip["start"] and mail["end"] > ip["end"]
    assert not cases["unicode"]["text"].isascii()
    assert (
        "split@example.test"
        in cases["boundary-a"]["text"] + cases["boundary-b"]["text"]
    )
    for key in ("boundary-a", "boundary-b", "invalid", "version"):
        assert not cases[key]["annotations"]


def test_changed_input_cannot_reuse_pinned_hash(monkeypatch, tmp_path):
    manifest = json.loads(corpus.MANIFEST.read_text(encoding="utf-8"))
    manifest["cases"][0]["text"] += " changed"
    path = tmp_path / "modified.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(corpus, "MANIFEST", path)
    with pytest.raises(ValueError, match="checksum mismatch"):
        corpus.materialize(tmp_path / "files")
