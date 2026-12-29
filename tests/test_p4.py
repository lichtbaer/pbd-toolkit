"""Offline regression checks for P4. Install the p4 dependency group to run locally."""

import json
from collections import Counter
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
from defusedxml.ElementTree import parse
from PIL import Image, ImageChops

pytest.importorskip("pydicom", reason="uv sync --extra dev --group p4")
pytest.importorskip("nibabel", reason="uv sync --extra dev --group p4")

import nibabel as nib
import nrrd
import piexif
import pillow_heif
import pydicom
import tifffile

from scripts.evaluate_p4 import scanner, verify_channels
from scripts.evaluate_p5 import evaluate
from scripts.generate_p4 import generate, package, scenes, stamp

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("p4")
    generate(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    return root, manifest["files"]


def test_inventory(corpus):
    root, rows = corpus
    scan = root / "scan"
    assert len(rows) == len({r["file"] for r in rows}) == 148
    assert {scan / r["file"] for r in rows} == {
        p for p in scan.rglob("*") if p.is_file()
    }
    assert Counter(r["file"].split("/")[0] for r in rows) == {
        "visual": 24,
        "metadata": 24,
        "text": 24,
        "combined": 24,
        "masked": 7,
        "dicom": 24,
        "codes": 8,
        "path": 2,
        "formats": 11,
    }
    assert sorted(
        r["scene"]
        for r in rows
        if not r["visual"] and not r["channels"] and r["file"].startswith("visual/")
    ) == ["lake", "waiting"]
    assert (
        sum(len(r["face_boxes"]) for r in rows if r["file"].startswith("visual/")) == 7
    )
    assert (
        sum(r["channels"]["code"]["sensitive"] for r in rows if "code" in r["channels"])
        == 6
    )


def test_same_pixels_and_independent_channels(corpus):
    root, rows = corpus
    scan = root / "scan"
    cases = {r["file"]: r["channels"] for r in rows}
    assert verify_channels(scan, rows) == {
        "exif": 27,
        "iptc": 26,
        "xmp": 26,
        "dicom": 24,
        "thumbnail": 1,
        "qr": 4,
        "code128": 4,
    }
    for _, scene, _ in scenes():
        name = scene["id"] + ".jpg"
        assert not cases["visual/" + name]
        assert (
            cases["combined/" + name]
            == cases["metadata/" + name] | cases["text/" + name]
        )
        with (
            Image.open(scan / "visual" / name) as blank,
            Image.open(scan / "metadata" / name) as meta,
            Image.open(scan / "text" / name) as text,
            Image.open(scan / "combined" / name) as both,
        ):
            assert blank.tobytes() == meta.tobytes()
            assert text.tobytes() == both.tobytes()
            box = cases["text/" + name]["text"]["box"]
            assert ImageChops.difference(blank, text).crop(box).getbbox()
    for path in (scan / "path").rglob("*.jpg"):
        assert path.read_bytes() == (scan / "visual/lake.jpg").read_bytes()


def test_masked_preview_reveals_original(corpus):
    root, _ = corpus
    scan = root / "scan"
    portrait = next(im for _, row, im in scenes() if row["id"] == "portrait")
    data = piexif.load(str(scan / "masked/thumbnail.jpg"))["thumbnail"]
    with (
        Image.open(BytesIO(data)) as thumb,
        Image.open(scan / "masked/thumbnail.jpg") as main,
        Image.open(scan / "masked/portrait.jpg") as masked,
    ):
        assert masked.tobytes() == main.tobytes()
        expected = portrait.resize(thumb.size)

        def error(im):
            return np.abs(np.asarray(im, dtype=float) - np.asarray(thumb)).mean()

        assert error(expected) < error(main.resize(thumb.size))
    assert not piexif.load(str(scan / "masked/portrait.jpg"))["thumbnail"]


def test_secondary_capture(corpus):
    root, rows = corpus
    originals = {s["id"]: (s, im) for sheet, s, im in scenes() if sheet == "medical"}
    instances = set()
    for row in rows:
        if not row["file"].startswith("dicom/"):
            continue
        ds = pydicom.dcmread(root / "scan" / row["file"])
        assert ds.SOPClassUID == pydicom.uid.SecondaryCaptureImageStorage
        assert ds.SOPInstanceUID == ds.file_meta.MediaStorageSOPInstanceUID
        assert ds.SOPInstanceUID.is_valid
        instances.add(ds.SOPInstanceUID)
        assert ds.SyntheticData == "YES"
        assert "NOT FOR DIAGNOSIS" in ds.SeriesDescription
        scene, im = originals[row["scene"]]
        variant = Path(row["file"]).stem.split("-")[-1]
        assert (
            bool(ds.PatientName)
            == bool(ds.PatientID)
            == bool(ds.PatientBirthDate)
            == (variant in ("header", "both"))
        )
        if variant in ("burned", "both"):
            im, _ = stamp(im, scene)
        np.testing.assert_array_equal(ds.pixel_array, np.asarray(im.convert("L")))
    assert len(instances) == 24


def test_other_containers(corpus):
    root, _ = corpus
    folder = root / "scan/formats"
    with Image.open(folder / "sample.tiff") as image:
        assert image.n_frames == 2
        plain = image.copy()
        image.seek(1)
        assert ImageChops.difference(plain, image).getbbox()
    with Image.open(folder / "sample.psd") as psd:
        assert psd.tobytes() == plain.tobytes()
    with Image.open(folder / "sample.png") as png:
        assert png.info["Author"] == "png@example.test"
    with Image.open(folder / "sample.avif") as avif:
        avif.load()
        assert avif.size == plain.size
    for ext in ("heif", "heic"):
        assert (
            pillow_heif.open_heif(folder / f"sample.{ext}").to_pillow().size
            == plain.size
        )
    assert (
        parse(folder / "sample.svg").findtext("{http://www.w3.org/2000/svg}metadata")
        == "svg@example.test"
    )
    with tifffile.TiffFile(folder / "sample.dng") as dng:
        assert 50706 in dng.pages[0].tags
        raw = np.fromfile(folder / "sample.raw", dtype="<u2").reshape(512, 512)
        np.testing.assert_array_equal(dng.asarray(), raw)
    nii = nib.load(folder / "sample.nii")
    volume, _ = nrrd.read(str(folder / "sample.nrrd"))
    assert volume.shape == nii.shape == (512, 512, 1)
    np.testing.assert_array_equal(volume, np.asarray(nii.dataobj))


def test_scanner_reports_unsupported(corpus, tmp_path):
    root, rows = corpus
    result = scanner(root, rows, tmp_path / "reports")
    assert result["regex_findings"] == 0
    assert result["regex_coverage"]["files"]["unsupported_type"] == 148
    assert not result["regex_coverage"]["complete"]
    assert {k for k, v in result["by_extension"].items() if v} == {
        ".jpg",
        ".png",
        ".tiff",
    }
    # Packaging must see only the original corpus, regardless of test order.
    assert not (root / "reports").exists()


def test_package(corpus, tmp_path):
    root, rows = corpus
    with pytest.raises(ValueError, match="empty"):
        generate(root)
    with pytest.raises(ValueError, match="outside"):
        package(root, root / "bad.zip")
    output = tmp_path / "p4.zip"
    package(root, output)
    with ZipFile(output) as z:
        lines = z.read("SHA256SUMS").decode().splitlines()
        assert len(lines) == len(z.namelist()) - 1 == len(rows) + 2
        for line in lines:
            checksum, name = line.split("  ")
            assert sha256(z.read(name)).hexdigest() == checksum


def test_local_image_channels(corpus, monkeypatch, tmp_path):
    from pbd_toolkit.file_processors import image_privacy
    from tests.test_image_privacy import run_scan

    root, rows = corpus
    # Exercise the real metadata, path, code and medical readers. Isolate
    # thumbnail routing from OpenCV's version-dependent detections.
    monkeypatch.setattr(
        image_privacy,
        "_faces",
        lambda image: [(0, 0, 100, 100)] if image.size == (160, 160) else [],
    )
    report = run_scan(root / "scan", tmp_path / "reports", "--image-faces")
    coverage = report["metadata"]["coverage"]
    assert coverage["files"]["scanned_completely"] == 143
    assert coverage["unsupported_by_extension"] == {
        k: 1 for k in (".raw", ".dng", ".nii", ".nrrd")
    }
    assert coverage["partly_scanned_files"] == [
        {
            "file": str(root / "scan/formats/sample.svg"),
            "reasons": ["image_svg_rendering_unsupported"],
        }
    ]
    hits = {
        (
            Path(m["file"]).relative_to(root / "scan").as_posix(),
            m["metadata"]["image_source"],
        ): m["text"]
        for m in report["findings"]
    }
    for row in rows:
        name, channels = row["file"], row["channels"]
        for field in ("PatientName", "PatientID", "PatientBirthDate"):
            assert hits.get((name, "dicom." + field)) == channels.get("dicom", {}).get(
                field
            )
        if code := channels.get("code"):
            assert hits.get((name, code["format"])) == (
                code["payload"] if code["sensitive"] else None
            )
        if name.endswith(".jpg"):
            tags = channels.get("metadata", {})
            assert hits.get((name, "exif.artist")) == tags.get("exif", {}).get("artist")
            assert hits.get((name, "iptc.byline")) == tags.get("iptc")
            assert hits.get((name, "xmp.creator")) == tags.get("xmp")
            if exif := tags.get("exif"):
                assert hits[name, "exif.gps"] == "1.000000, 1.000000"
                assert hits[name, "exif.time"] == exif["time"]
                assert hits[name, "exif.serial"] == exif["serial"]
        if "filename" in channels:
            assert hits[name, "filename"] == channels["filename"]
    assert ("masked/thumbnail.jpg", "thumbnail.face") in hits
    assert not any(key.startswith("visual/") for key, _ in hits)

    checks = evaluate(root, report)["checks"]
    assert checks["exif"] == {"tested": 108, "matched": 108}
    assert checks["dicom_fields"] == {"tested": 36, "matched": 36}
    assert checks["sensitive_codes"] == {"tested": 6, "matched": 6}
    assert checks["neutral_codes_clear"] == {"tested": 2, "matched": 2}
    assert checks["visible_text"] == {"tested": 62, "matched": 0}
