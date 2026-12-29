"""Local image privacy checks with no dependence on system OCR or a real face model."""

import json
import logging
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image, PngImagePlugin
from typer.testing import CliRunner

from pbd_toolkit.api.scan_options import resolve_api_options
from pbd_toolkit.core import constants
from pbd_toolkit.core.cli import app
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.coverage import FileStatus
from pbd_toolkit.core.matches import PiiMatchContainer
from pbd_toolkit.core.processor import TextProcessor
from pbd_toolkit.core.scanner import FileInfo
from pbd_toolkit.file_processors import image_privacy


def run_scan(root: Path, out: Path, *flags: str, expected=0):
    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(root),
            "--regex",
            "--format",
            "json",
            "--output-dir",
            str(out),
            "--jobs",
            "1",
            *flags,
        ],
    )
    assert result.exit_code == expected, result.output
    return json.loads(next(out.glob("*_findings.json")).read_text(encoding="utf-8"))


def test_failure_keeps_metadata_and_reports_gaps(tmp_path, monkeypatch):
    folder = tmp_path / "scan"
    folder.mkdir()
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "test@example.test")
    Image.new("RGB", (32, 32)).save(folder / "sample.png", pnginfo=info)
    (folder / "broken.jpg").write_bytes(b"not an image")
    monkeypatch.setattr(
        image_privacy, "_ocr", Mock(side_effect=TimeoutError("private details"))
    )
    monkeypatch.setattr(image_privacy, "_faces", Mock(side_effect=ImportError))
    report = run_scan(
        folder,
        tmp_path / "reports",
        "--image-ocr",
        "--image-faces",
        "--fail-on-incomplete",
        expected=constants.EXIT_SCAN_INCOMPLETE,
    )
    assert "private details" not in str(report)
    coverage = report["metadata"]["coverage"]
    assert coverage["files"]["partly_scanned"] == 2
    assert {
        reason
        for item in coverage["partly_scanned_files"]
        for reason in item["reasons"]
    } >= {"image_ocr_failed", "image_faces_failed", "image_decode_failed"}
    assert report["findings"][0]["metadata"]["image_source"] == "png.author"


def test_api_options_local_engines_only(tmp_path, monkeypatch):
    pytest.importorskip("zxingcpp")
    from pbd_toolkit.api.models import ScanRequest

    root = tmp_path / "private@example.test"
    folder = root / "folder@example.test"
    folder.mkdir(parents=True)
    file = folder / "scan.tiff"
    page = Image.new("L", (64, 64))
    page.save(file, save_all=True, append_images=[page])
    request = ScanRequest(path=str(root), image_ocr=True, image_faces=True)
    options = resolve_api_options(**request.service_arguments())
    config = Config.from_options(options, logger=logging.getLogger(__name__))
    matches = PiiMatchContainer()
    proc = TextProcessor(config, matches)
    remote = Mock()
    remote.name = "pydantic-ai"
    proc.engines.append(remote)
    config.use_vector_triage = True
    monkeypatch.setattr(proc, "_vector_triage_pass", Mock(return_value=False))
    monkeypatch.setattr(
        image_privacy, "_ocr", Mock(side_effect=["", "page@example.test"])
    )
    monkeypatch.setattr(image_privacy, "_faces", lambda image: [(1, 2, 45, 46)])
    status = proc.analyse_file(FileInfo(str(file), ".tiff"))
    assert status.status is FileStatus.COMPLETE
    remote.detect.assert_not_called()
    proc._vector_triage_pass.assert_not_called()
    sources = [
        (m.metadata["image_source"], m.metadata["page"]) for m in matches.pii_matches
    ]
    assert sources == [("directory", 1), ("face", 1), ("ocr", 2), ("face", 2)]
    assert matches.pii_matches[1].metadata["box"] == [1, 2, 45, 46]
    assert matches.pii_matches[0].text == "folder@example.test"


def test_oversized_image_and_frame_limit(tmp_path, monkeypatch):
    image = Image.new("L", (40, 40))
    image.save(tmp_path / "big.jpg")
    image.resize((4, 4)).save(
        tmp_path / "two.tiff", save_all=True, append_images=[image.resize((4, 4))]
    )
    monkeypatch.setattr(image_privacy, "_MAX_PIXELS", 500)
    monkeypatch.setattr(image_privacy, "_MAX_FRAMES", 1)
    proc = TextProcessor(
        Config(
            path=str(tmp_path),
            use_regex=True,
            image_privacy=True,
            logger=logging.getLogger(),
        ),
        PiiMatchContainer(),
    )
    for name, reason in (
        ("big.jpg", "image_pixel_limit"),
        ("two.tiff", "image_frame_limit"),
    ):
        result = proc.analyse_file(FileInfo(str(tmp_path / name), Path(name).suffix))
        assert result.status is FileStatus.PARTIAL
        assert reason in result.reasons


def test_no_local_engine_does_not_send_images_or_text(tmp_path, monkeypatch):
    file = tmp_path / "private@example.test.png"
    Image.new("L", (32, 32)).save(file)
    proc = TextProcessor(
        Config(path=str(tmp_path), image_ocr=True), PiiMatchContainer()
    )
    remote = Mock()
    remote.name = "pydantic-ai"
    proc.engines.append(remote)
    monkeypatch.setattr(image_privacy, "_ocr", lambda *args: "test@example.test")
    outcome = proc.analyse_file(FileInfo(str(file), ".png"))
    assert outcome.status is FileStatus.PARTIAL
    assert "image_no_local_text_engine" in outcome.reasons
    remote.detect.assert_not_called()


def test_ocr_uses_stdin_and_a_deadline(monkeypatch):
    run = Mock(return_value=Mock(stdout=b"hello"))
    monkeypatch.setattr(image_privacy.subprocess, "run", run)
    monkeypatch.setenv("PBD_OCR_LANG", "deu")
    monkeypatch.setattr(image_privacy.time, "monotonic", lambda: 10.0)
    assert image_privacy._ocr(Image.new("L", (8, 8)), 13.0) == "hello"
    assert run.call_args.args[0][:5] == ["tesseract", "stdin", "stdout", "-l", "deu"]
    assert run.call_args.kwargs["timeout"] == 3.0
    assert run.call_args.kwargs["input"].startswith(b"\x89PNG")
    with pytest.raises(TimeoutError):
        image_privacy._ocr(Image.new("L", (8, 8)), 9.0)
