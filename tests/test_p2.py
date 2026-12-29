"""Offline acceptance checks for the load, OCR and model profiles."""

import base64
import json
import subprocess
import sys
import tarfile
from collections import Counter
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from PIL import Image
from typer.testing import CliRunner

from pbd_toolkit.core import skip_counters
from pbd_toolkit.core.cli import app
from pbd_toolkit.file_processors import pdf_processor
from scripts import p2_profiles
from scripts.generate_p2 import generate, package
from scripts.p2_load import (
    PHASES,
    SCAN_OVERRIDES,
    benchmark,
    generate_load,
    regressions,
)

pytestmark = pytest.mark.integration


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("p2")
    generate(root, 1000)
    return root


@pytest.fixture
def user_analytics_db(tmp_path, monkeypatch):
    database = tmp_path / "user.db"
    config = tmp_path / "user.json"
    config.write_text(
        json.dumps({"analytics": True, "analytics_db": str(database)}), encoding="utf-8"
    )
    monkeypatch.setenv("PBD_TOOLKIT_CONFIG", str(config))
    return database


def scan(path, tmp_path):
    result = CliRunner(env=dict.fromkeys(SCAN_OVERRIDES)).invoke(
        app,
        [
            "scan",
            str(path),
            "--jobs",
            "1",
            "--regex",
            "--format",
            "json",
            "--output-dir",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.output
    (report,) = tmp_path.rglob("*_findings.json")
    return read(report)


def test_load_distribution(corpus, tmp_path):
    manifest = read(corpus / "load.json")
    assert manifest["formats"] == dict.fromkeys(
        [".txt", ".json", ".csv", ".xml", ".html"], 200
    )
    assert manifest["sizes"] == {"short": 500, "long": 500}
    files = manifest["files"]
    assert manifest["positive"] == sum(bool(f["email"]) for f in files.values()) == 200
    assert (
        manifest["copies"]
        == len(files) - len({v["sha256"] for v in files.values()})
        == 100
    )
    for name, spec in files.items():
        data = (corpus / "load" / name).read_bytes()
        assert sha256(data).hexdigest() == spec["sha256"]
        assert len(data) == spec["bytes"]
        if spec["duplicate_of"]:
            assert data == (corpus / "load" / spec["duplicate_of"]).read_bytes()
    assert manifest == generate_load(tmp_path, 1000)
    assert generate_load(tmp_path / "alternate", 1000, seed=1)["files"] != files


def test_package(corpus, tmp_path):
    output = tmp_path / "data.zip"
    package(corpus, output)
    with ZipFile(output) as archive:
        checksums = archive.read("SHA256SUMS").decode().splitlines()
        assert len(checksums) == len(archive.namelist()) - 1
        for line in checksums:
            digest, name = line.split("  ")
            assert sha256(archive.read(name)).hexdigest() == digest
    with pytest.raises(ValueError, match="empty"):
        generate(corpus, 1000)
    with pytest.raises(ValueError, match="outside"):
        package(corpus, corpus / "load/data.zip")


@pytest.mark.slow
def test_incremental_roundtrip(tmp_path, user_analytics_db):
    manifest = generate_load(tmp_path, 50, duplicates=0)
    assert manifest["copies"] == 0
    report = benchmark(tmp_path, manifest, 1, "test")
    assert not user_analytics_db.exists()
    assert set(report["median_seconds"]) == set(PHASES)
    target = manifest["change"]["file"]
    assert (
        sha256((tmp_path / "load" / target).read_bytes()).hexdigest()
        == manifest["files"][target]["sha256"]
    )


def test_regression_limit():
    baseline = {
        "profile": {"hardware": "one"},
        "median_seconds": dict.fromkeys(PHASES, 10),
    }
    current = {**baseline, "median_seconds": {"cold": 13, "warm": 13.01, "changed": 7}}
    assert regressions(baseline, current) == ["warm"]
    with pytest.raises(ValueError, match="hardware"):
        regressions(baseline, {**current, "profile": {"hardware": "two"}})


def test_controls(corpus, tmp_path, user_analytics_db):
    folder = corpus / "controls"
    expected = read(corpus / "controls.json")
    with tarfile.open(folder / "legacy.tar.gz") as tar:
        assert tar.extractfile("contact.txt").read() == b"inside@example.test"
    data = scan(folder, tmp_path)
    assert not user_analytics_db.exists()
    coverage = data["metadata"]["coverage"]
    assert not coverage["complete"]
    assert not coverage["stopped_early"]
    assert coverage["unsupported_by_extension"] == Counter(
        Path(p).suffix for p in expected["unsupported_type"]
    )
    assert sorted(
        Path(file).name for e in data["metadata"]["errors"] for file in e["files"]
    ) == sorted(expected["failed"])
    assert coverage["files"]["scanned_completely"] == 1
    assert [(Path(f["file"]).name, f["text"]) for f in data["findings"]] == [
        ("zz-readable.txt", "next@example.test")
    ]


def test_profiles_import_without_dev_extra():
    # Each documented profile installs just its own extra, without the XLS writer.
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.modules['xlwt'] = None; import scripts.p2_profiles",
        ],
        check=True,
    )


def test_images_without_model(corpus, tmp_path):
    data = scan(corpus / "images", tmp_path)
    assert data["metadata"]["coverage"]["files"]["unsupported_type"] == 32
    assert not data["findings"]


def test_image_transport_and_negatives(corpus, monkeypatch):
    manifest = read(corpus / "images.json")
    folder = corpus / "images"
    assert len(manifest) == 32
    assert {p.suffix for p in folder.iterdir()} == {
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".bmp",
        ".tif",
        ".tiff",
        ".webp",
    }
    payloads = {}
    for name, expected in manifest.items():
        assert expected == (["alice@example.test"] if "-filled." in name else [])
        with Image.open(folder / name) as img:
            img.verify()
            mime = Image.MIME[img.format]
        payloads[(folder / name).read_bytes()] = (mime, expected)
    requests_seen = []

    def post(url, headers, json, timeout):
        assert url == "http://127.0.0.1:8081/v1/chat/completions"
        assert headers["Authorization"] == "Bearer synthetic"
        assert json["model"] == "test:v1"
        uri = json["messages"][1]["content"][1]["image_url"]["url"]
        prefix, encoded = uri.split(",")
        mime, expected = payloads[base64.b64decode(encoded)]
        assert prefix == f"data:{mime};base64"
        requests_seen.append(uri)
        content = (
            '{"entities":[{"text":"alice@example.test","type":"EMAIL"}]}'
            if expected
            else '{"entities":[]}'
        )
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": content}}]},
        )

    monkeypatch.setattr("requests.post", post)
    report = p2_profiles.image_profile(corpus, "test:v1", 8081)
    assert report["errors"] == 0, report
    assert report["matches"] == len(requests_seen) == 32


def test_pdf_without_ocr(corpus, tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_processor, "_ocr_available", lambda: False)
    manifest = read(corpus / "pdf.json")
    assert len(manifest) == 6
    folder = corpus / "pdf"
    processor = pdf_processor.PdfProcessor()
    skip_counters.drain()
    for name, spec in manifest.items():
        assert [p.strip() for p in processor.extract_text(str(folder / name))] == spec[
            "native"
        ]
        assert skip_counters.drain() == {"pdf_page_image_without_ocr": 1}
    data = scan(folder, tmp_path)
    coverage = data["metadata"]["coverage"]
    assert coverage["files"]["no_text_found"] == 5
    assert coverage["partly_scanned_files"] == [
        {"file": str(folder / "mixed.pdf"), "reasons": ["pdf_page_image_without_ocr"]}
    ]
    assert [f["text"] for f in data["findings"]] == ["office@example.test"]


def test_pdf_ocr_page_selection(corpus, monkeypatch):
    monkeypatch.setattr(pdf_processor, "_ocr_available", lambda: True)
    calls = []

    def recognize(path, number):
        calls.append((Path(path).name, number))
        return "alice@example.test"

    monkeypatch.setattr(pdf_processor, "_ocr_page", recognize)
    for name in ("scan.pdf", "mixed.pdf"):
        pages = pdf_processor.PdfProcessor().extract_text(str(corpus / "pdf" / name))
        assert [p.strip() for p in pages] == read(corpus / "pdf.json")[name]["ocr"]
    assert calls == [("scan.pdf", 1), ("mixed.pdf", 2)]


def test_spacy_profile_without_cli_logger(tmp_path, monkeypatch):
    class Model:
        meta = {"version": "1.0"}

        def __call__(self, text):
            return SimpleNamespace(ents=[])

    monkeypatch.setitem(
        sys.modules, "spacy", SimpleNamespace(load=lambda name: Model())
    )
    monkeypatch.setattr(p2_profiles, "version", lambda _: "test")
    result = p2_profiles.ner_profile(tmp_path, "local-test")
    assert result["documents"] == 16
    assert result["micro"]["fn"] == 27
    assert set(result["per_type"]) == {"PERSON", "LOCATION", "ORGANIZATION"}
