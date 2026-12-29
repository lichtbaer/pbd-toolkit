"""Local P5 readers on positive signals and incomplete or unsafe inputs."""

from base64 import b64encode
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from pbd_toolkit.api.scan_options import resolve_api_options
from pbd_toolkit.core import constants
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.coverage import FileStatus
from pbd_toolkit.core.matches import PiiMatchContainer
from pbd_toolkit.core.processor import TextProcessor
from pbd_toolkit.core.scanner import FileInfo
from pbd_toolkit.file_processors import image_privacy
from scripts.evaluate_p5 import _matched_faces
from tests.test_image_privacy import run_scan


@pytest.mark.integration
def test_codes_in_all_five_formats(tmp_path):
    """Use real QR decoding, including the second plane of both volume types."""
    np = pytest.importorskip("numpy")
    nib = pytest.importorskip("nibabel")
    tifffile = pytest.importorskip("tifffile")
    zxing = pytest.importorskip("zxingcpp")
    folder = tmp_path / "scan"
    folder.mkdir()
    address = "pixels@example.test"
    code = zxing.create_barcode(address, zxing.BarcodeFormat.QRCode)
    image = Image.new("L", (384, 320), 255)
    image.paste(
        Image.fromarray(np.asarray(zxing.write_barcode_to_image(code, scale=6))),
        (40, 40),
    )
    pixels = np.asarray(image)
    bayer = pixels.astype("<u2") * 257
    (folder / "photo.raw").write_bytes(bayer.tobytes())
    tifffile.imwrite(
        folder / "photo.dng",
        bayer,
        photometric="CFA",
        metadata=None,
        extratags=[
            (50706, "B", 4, (1, 4, 0, 0), False),
            (33421, "H", 2, (2, 2), False),
            (33422, "B", 4, (0, 1, 1, 2), False),
        ],
    )
    volume = np.stack((np.zeros_like(pixels), pixels))
    nii = nib.Nifti1Image(volume.T, np.eye(4))
    nii.header["descrip"] = b"study@example.test"
    (folder / "study.nii").write_bytes(nii.to_bytes())
    (folder / "study.nrrd").write_bytes(
        b"NRRD0005\r\ncontent: contact@example.test\r\ntype: uint16\r\ndimension: 3\r\nsizes: 384 320 2\r\nencoding: raw\r\nendian: big\r\n\r\n"
        + volume.astype(">u2").tobytes()
    )
    buffer = BytesIO()
    image.save(buffer, "PNG")
    (folder / "photo.svg").write_text(
        '<svg xmlns:xlink="http://www.w3.org/1999/xlink"><text>title@example.test</text>'
        f'<image xlink:href="data:image/png;base64,{b64encode(buffer.getvalue()).decode()}"/></svg>'
    )
    report = run_scan(
        folder,
        tmp_path / "reports",
        "--image-raw-size",
        "384x320",
        "--fail-on-incomplete",
    )
    assert report["metadata"]["coverage"]["files"]["scanned_completely"] == 5
    hits = {
        (
            Path(m["file"]).suffix,
            m["metadata"]["image_source"],
            m["metadata"]["page"],
        ): m["text"]
        for m in report["findings"]
    }
    for ext in (".raw", ".dng", ".nrrd", ".nii", ".svg"):
        assert (
            hits[
                ext,
                "svg.qr" if ext == ".svg" else "qr",
                2 if ext in (".nii", ".nrrd") else 1,
            ]
            == address
        )
    assert hits[".nii", "nifti.description", 1] == "study@example.test"
    assert hits[".nrrd", "nrrd.field", 1] == "contact@example.test"
    assert hits[".svg", "svg.text", 1] == "title@example.test"


def test_svg_joins_inline_spans_but_keeps_text_blocks_separate(tmp_path):
    folder = tmp_path / "scan"
    folder.mkdir()
    (folder / "labels.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg">'
        "<text>anna<tspan>@</tspan>example.test</text>"
        "<text><tspan>ben<tspan>@</tspan>example</tspan><tspan>.test</tspan></text>"
        "<text>separate@</text><text>example.test</text>"
        "<text><tspan>single@example.test</tspan></text>"
        "<desc>info@example.test</desc></svg>"
    )
    report = run_scan(
        folder, tmp_path / "out", "--image-privacy", "--fail-on-incomplete"
    )
    assert report["metadata"]["coverage"]["complete"]
    assert sorted(m["text"] for m in report["findings"]) == [
        "anna@example.test",
        "ben@example.test",
        "info@example.test",
        "single@example.test",
    ]
    assert all(m["metadata"]["image_source"] == "svg.text" for m in report["findings"])


def test_svg_text_limit_applies_to_the_combined_label(tmp_path, monkeypatch):
    monkeypatch.setattr(image_privacy, "MAX_TEXT", 16)
    folder = tmp_path / "scan"
    folder.mkdir()
    (folder / "label.svg").write_text(
        "<svg><text>first part<tspan> second part</tspan></text></svg>"
    )
    report = run_scan(
        folder,
        tmp_path / "out",
        "--image-privacy",
        "--fail-on-incomplete",
        expected=constants.EXIT_SCAN_INCOMPLETE,
    )
    partial = report["metadata"]["coverage"]["partly_scanned_files"]
    assert partial[0]["reasons"] == ["image_text_limit"]


def test_svg_reports_unresolved_paint_and_style_resources(tmp_path):
    folder = tmp_path / "scan"
    folder.mkdir()
    (folder / "paint.svg").write_text(
        '<svg><text fill="url(https://example.test/a.svg#paint)">ok@example.test</text></svg>'
    )
    (folder / "style.svg").write_text(
        """<svg><text>anna<tspan style="filter: URL('file:///tmp/filter.svg#f')">"""
        "@</tspan>example.test</text></svg>"
    )
    (folder / "linked.svg").write_text(
        '<svg xmlns:xlink="http://www.w3.org/1999/xlink">'
        '<text xlink:href="other.svg#label">Label</text></svg>'
    )
    report = run_scan(
        folder,
        tmp_path / "out",
        "--image-privacy",
        "--fail-on-incomplete",
        expected=constants.EXIT_SCAN_INCOMPLETE,
    )
    coverage = report["metadata"]["coverage"]
    assert coverage["files"]["partly_scanned"] == 3
    for item in coverage["partly_scanned_files"]:
        assert item["reasons"] == ["image_svg_resource_unsupported"]
    assert sorted(m["text"] for m in report["findings"]) == [
        "anna@example.test",
        "ok@example.test",
    ]


def test_reject_external_and_invalid_images(tmp_path):
    folder = tmp_path / "scan"
    folder.mkdir()
    (folder / "file.raw").write_bytes(b"x")
    (folder / "file.nii").write_bytes(bytes(352))
    (folder / "file.nrrd").write_bytes(
        b"NRRD0005\ntype: uint8\ndimension: 2\nsizes: 2 2\nencoding: raw\ndata file: ../secret.raw\n\n"
    )
    (folder / "file.svg").write_text(
        '<svg><text>ok@example.test</text><image href="file:///private.jpg"/><image href="https://example.test/a.png"/></svg>'
    )
    (folder / "bad.svg").write_text(
        '<svg><image href="data:image/png;base64,%%"/></svg>'
    )
    (folder / "dtd.svg").write_text("<!DOCTYPE svg><svg/>")
    (folder / "path.svg").write_text('<svg><path d="M0,0"/></svg>')
    report = run_scan(
        folder,
        tmp_path / "out",
        "--image-privacy",
        "--fail-on-incomplete",
        expected=constants.EXIT_SCAN_INCOMPLETE,
    )
    coverage = report["metadata"]["coverage"]
    assert coverage["files"]["partly_scanned"] == 7
    reasons = {r for item in coverage["partly_scanned_files"] for r in item["reasons"]}
    assert reasons == {
        "image_raw_size_required",
        "image_nifti_header",
        "image_nrrd_layout",
        "image_svg_resource_unsupported",
        "image_svg_resource_failed",
        "image_decode_failed",
        "image_svg_rendering_unsupported",
    }
    assert [m["text"] for m in report["findings"]] == ["ok@example.test"]


@pytest.mark.parametrize(
    "size", ["1x2", "512", "0x20", "2x-2", "40000x40000", "512x512x3", "a"]
)
def test_raw_size_validation(size):
    with pytest.raises(ValueError):
        resolve_api_options(".", image_raw_size=size)


def test_api_raw_size(tmp_path):
    pytest.importorskip("pydantic", minversion="2")
    from pbd_toolkit.api.models import ScanRequest

    with pytest.raises(ValueError):
        ScanRequest(path=".", image_raw_size="1x3")
    request = ScanRequest(path=str(tmp_path), image_raw_size="8X4")
    options = resolve_api_options(**request.service_arguments())
    config = Config.from_options(options)
    assert config.scan.image_raw_size == "8X4" and config.image_privacy
    file = tmp_path / "bad.raw"
    file.write_bytes(bytes(4))
    processor = TextProcessor(config, PiiMatchContainer())
    outcome = processor.analyse_file(FileInfo(str(file), ".raw"))
    assert outcome.status == FileStatus.PARTIAL
    assert "image_raw_length" in outcome.reasons


def test_caption_preserves_whole_image_and_reads_contrasting_strip(monkeypatch):
    pytest.importorskip("numpy")
    image = Image.new("L", (200, 160), 130)
    image.paste(255, (0, 130, 200, 160))
    image.paste(0, (10, 140, 60, 150))

    def tesseract(pixels, deadline, mode):
        if mode == "11":
            assert pixels.size == image.size
            return "body"
        assert mode == "6" and pixels.size == (200, 30)
        return "caption"

    monkeypatch.setattr(image_privacy, "_tesseract", tesseract)
    assert image_privacy._ocr(image, None) == "body\ncaption"


def test_face_locations_and_overlapping_views():
    box = [10, 20, 110, 120]
    shifted = [20, 20, 120, 120]
    other = [200, 200, 220, 220]
    assert _matched_faces([box], [other]) == 0
    assert _matched_faces([box, shifted], [box]) == 1
    assert _matched_faces([box, other], [shifted, other]) == 2
    assert image_privacy._overlap(box, shifted)
    assert not image_privacy._overlap(box, other)


def test_model_noise_filter_is_channel_specific():
    for source, text in (
        ("ocr", "RI\n"),
        ("filename", "waiting"),
        ("directory", "lake"),
        ("qr", "ITEM-BLUE"),
        ("svg.code128", "SKU-1"),
    ):
        assert not image_privacy.plausible_ner(source, text, "NER_ORGANIZATION")
    for source, text in (
        ("directory", "Alva Testsee"),
        ("ocr", "Li"),
        ("qr", "contact@example.test"),
        ("ocr", "waiting"),
        ("filename", "Müller"),
    ):
        assert image_privacy.plausible_ner(source, text, "NER_ORGANIZATION")
    assert image_privacy.plausible_ner("qr", "MED-TAG", "NER_HEALTH")


def test_volume_limits_and_invalid_floats():
    np = pytest.importorskip("numpy")
    from pbd_toolkit.core import skip_counters
    from pbd_toolkit.file_processors.image_containers import nrrd

    header = (
        b"NRRD0005\ntype: float\nendian: little\nencoding: raw\ndimension: 3\nsizes: "
    )
    for shape, data, count, reason in (
        (b"2 2 33", bytes(4 * 4 * 33), 32, "image_frame_limit"),
        (b"2 2 2", bytes(16), 0, "image_volume_length"),
        (b"8000 8000 1", bytes(4), 0, "image_pixel_limit"),
        (
            b"1 1 1",
            np.array([np.nan], dtype="<f4").tobytes(),
            0,
            "image_volume_nonfinite",
        ),
    ):
        assert len(list(nrrd(header + shape + b"\n\n" + data, None))) == count
        assert skip_counters.drain() == {reason: 1}
