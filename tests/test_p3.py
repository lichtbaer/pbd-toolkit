"""Offline checks for the P3 images, annotations and optional evaluators."""

import base64
import json
from collections import Counter
from hashlib import sha256
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from PIL import Image, ImageChops
from typer.testing import CliRunner

from pbd_toolkit.core.cli import app
from pbd_toolkit.core.entity_types import CANONICAL_TYPES
from pbd_toolkit.core.exceptions import EngineError
from pbd_toolkit.eval.dataset import load_dataset
from pbd_toolkit.eval.runner import run_evaluation
from scripts import evaluate_p3
from scripts.generate_p3 import generate, package, render

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("p3")
    generate(root)
    return root


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_pairs_and_annotations(corpus):
    files = read(corpus / "manifest.json")["files"]
    docs = {d["id"]: d for d in read(corpus / "reference.json")}
    assert len(files) == 48
    assert len(docs) == 24
    assert len(load_dataset(corpus / "reference.json")) == 24
    assert {f["file"] for f in files} == {
        f"{folder}/{doc}.{ext}"
        for doc in docs
        for folder, ext in (("original", "png"), ("compact", "jpg"))
    }
    counts = Counter()
    for entry in files:
        doc = docs[entry["id"]]
        with Image.open(corpus / entry["file"]) as image:
            assert list(image.size) == entry["size"]
            assert not image.getexif()
            assert image.size == (
                (768, 512) if entry["variant"] == "original" else (384, 256)
            )
            for field, a in zip(entry["fields"], doc["annotations"], strict=True):
                assert a == {k: v for k, v in field.items() if k != "box"}
                assert doc["text"][a["start"] : a["end"]] == a["text"]
                assert a["type"] in CANONICAL_TYPES
                if not entry["filled"]:
                    assert a["type"] == "SIGNAL_WORD"
                x, y, right, bottom = field["box"]
                assert 0 < x < right < image.width and 0 < y < bottom < image.height
                darkest, lightest = image.crop(field["box"]).convert("L").getextrema()
                assert lightest - darkest > 45
                counts[entry["variant"]] += 1
        if entry["filled"]:
            assert any(a["type"] != "SIGNAL_WORD" for a in entry["fields"])
            other = corpus / entry["file"].replace("-filled.", "-neutral.")
            with (
                Image.open(other) as neutral,
                Image.open(corpus / entry["file"]) as positive,
            ):
                delta = ImageChops.difference(positive, neutral)
                for field in entry["fields"]:
                    if field["type"] != "SIGNAL_WORD":
                        assert delta.crop(field["box"]).getbbox()
    assert counts == {"original": 29, "compact": 29}


def test_marked_text_and_regex_profile(corpus, monkeypatch):
    docs = load_dataset(corpus / "regex.json")
    assert len(docs) == 24
    result = run_evaluation(docs, ["regex"])
    assert result.micro.tp == 18 and result.micro.fp == result.micro.fn == 0
    references = {d.id: d.text for d in docs}
    monkeypatch.setattr(
        evaluate_p3, "read_image", lambda path, language: references[path.stem]
    )
    files = read(corpus / "manifest.json")["files"]
    report = evaluate_p3.evaluate(corpus, files)
    for variant in ("original", "compact"):
        scores = report["summary"][variant]
        assert scores["f1"] == 1 and scores["neutral_fp"] == 0
        assert scores["transcribed"] == scores["fields"] == 29


def test_ocr_mismatch_is_not_a_correct_entity(corpus, monkeypatch):
    file = read(corpus / "manifest.json")["files"][0]
    monkeypatch.setattr(
        evaluate_p3, "read_image", lambda *args: "post@beispiel.example.tesf"
    )
    report = evaluate_p3.evaluate(corpus, [file])
    assert report["files"][file["file"]]["missing_text"] == [
        "post@beispiel.example.test"
    ]
    scores = report["summary"]["original"]
    assert scores["tp"] == 0 and scores["fp"] == scores["fn"] == 1


def test_local_image_payload_and_duplicate(corpus, monkeypatch):
    entry = read(corpus / "manifest.json")["files"][0]
    hits = [{"type": "EMAIL", "text": "post@beispiel.example.test"}] * 2
    content = json.dumps({"entities": hits})

    def post(url, headers, json, timeout):
        assert url == "http://127.0.0.1:8082/v1/chat/completions"
        assert headers["Authorization"] == "Bearer synthetic"
        assert json["model"] == "vision:test"
        uri = json["messages"][1]["content"][1]["image_url"]["url"]
        assert (
            base64.b64decode(uri.split(",")[1]) == (corpus / entry["file"]).read_bytes()
        )
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": content}}]},
        )

    monkeypatch.setattr("requests.post", post)
    engine = evaluate_p3.local_engine(8082, "vision:test")
    scores = evaluate_p3.evaluate(corpus, [entry], vision=engine)["summary"]["original"]
    assert scores["tp"] == 1 and scores["fp"] == 1


def test_failed_negative_is_not_a_pass(corpus):
    def fail(*args, **kwargs):
        raise EngineError("unavailable")

    entries = [e for e in read(corpus / "manifest.json")["files"] if not e["filled"]]
    report = evaluate_p3.evaluate(corpus, entries, vision=SimpleNamespace(detect=fail))
    assert all("error" in row for row in report["files"].values())
    for scores in report["summary"].values():
        assert scores["errors"] == 12 and scores["evaluated"] == 0


def test_no_image_engine(corpus, tmp_path):
    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(corpus / "original"),
            "--regex",
            "--format",
            "json",
            "--output-dir",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.output
    (report,) = tmp_path.rglob("*_findings.json")
    data = read(report)
    assert not data["findings"]
    assert data["metadata"]["coverage"]["files"]["unsupported_type"] == 24


def test_package(corpus, tmp_path):
    with pytest.raises(ValueError, match="empty"):
        generate(corpus)
    with pytest.raises(ValueError, match="outside"):
        package(corpus, corpus / "inside.zip")
    output = tmp_path / "p3.zip"
    package(corpus, output)
    with ZipFile(output) as archive:
        checksums = archive.read("SHA256SUMS").decode().splitlines()
        assert len(checksums) == len(set(archive.namelist())) - 1 == 52
        for line in checksums:
            digest, name = line.split("  ")
            assert sha256(archive.read(name)).hexdigest() == digest


def test_unpaired_field_is_rejected():
    with pytest.raises(ValueError, match="substitute"):
        render({"lines": [[1, 2, 20, "{PERSON|Ada Probekind}"]]}, True)
