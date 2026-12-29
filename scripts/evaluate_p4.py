"""Measure scanner coverage separately from local reference readers on fresh P4 fixtures."""

import argparse
import json
import subprocess
from collections import Counter
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import piexif
import pillow_heif
import pydicom
import zxingcpp
from PIL import Image, IptcImagePlugin
from typer.testing import CliRunner

from pbd_toolkit.core.cli import app
from pbd_toolkit.file_processors import FileProcessorRegistry
from scripts.generate_p4 import generate
from scripts.p4_formats import encoded


def scanner(root: Path, rows: list[dict], output: Path | None = None) -> dict:
    output = output or root / "reports"
    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(root / "scan"),
            "--regex",
            "--jobs",
            "1",
            "--format",
            "json",
            "--output-dir",
            str(output),
        ],
    )
    if result.exit_code:
        raise RuntimeError(result.output)
    (report,) = output.glob("*_findings.json")
    data = json.loads(report.read_text(encoding="utf-8"))
    routes = {}
    for ext in sorted({Path(r["file"]).suffix for r in rows}):
        processor = FileProcessorRegistry.get_processor(ext)
        routes[ext] = type(processor).__name__ if processor else None
    return {
        "by_extension": routes,
        "regex_coverage": data["metadata"]["coverage"],
        "regex_findings": len(data["findings"]),
    }


def jpeg_fields(image: Image.Image) -> dict:
    """Read the fields from JPEG marker segments, not the scene definition."""
    tags = {}
    exif = image.getexif()
    if 315 in exif:
        gps = exif.get_ifd(34853)
        camera = exif.get_ifd(34665)

        def degrees(ref, dms):
            d, m, s = (float(v) for v in dms)
            return (d + m / 60 + s / 3600) * (-1 if ref in ("S", "W") else 1)

        tags["exif"] = {
            "artist": exif[315],
            "time": camera[36867],
            "serial": camera[42033],
            "latitude": degrees(gps[1], gps[2]),
            "longitude": degrees(gps[3], gps[4]),
        }
    iptc = IptcImagePlugin.getiptcinfo(image)
    if iptc:
        tags["iptc"] = iptc[2, 80].decode("ascii")
    xmp = image.getxmp()
    if xmp:
        tags["xmp"] = xmp["xmpmeta"]["RDF"]["Description"]["creator"]["Seq"]["li"]
    return tags


def verify_channels(folder: Path, rows: list[dict]) -> dict:
    """Fail on missing or unexpected JPEG/DICOM fields or an unreadable symbol."""
    counts = Counter()
    for row in rows:
        path = folder / row["file"]
        channels = row["channels"]
        if path.suffix == ".jpg":
            with Image.open(path) as image:
                tags = jpeg_fields(image)
                if tags != channels.get("metadata", {}):
                    raise ValueError(f"{path}: unexpected metadata {tags}")
                counts.update(tags.keys())
                thumb = piexif.load(str(path))["thumbnail"]
                if bool(thumb) != ("thumbnail" in channels):
                    raise ValueError(f"{path}: unexpected thumbnail state")
                if thumb:
                    with Image.open(BytesIO(thumb)) as preview:
                        if list(preview.size) != channels["thumbnail"]["size"]:
                            raise ValueError("Invalid EXIF preview")
                        counts["thumbnail"] += 1
                if "code" in channels:
                    expected = channels["code"]
                    actual = zxingcpp.read_barcode(image)
                    fmt = {
                        "code128": zxingcpp.BarcodeFormat.Code128,
                        "qr": zxingcpp.BarcodeFormat.QRCode,
                    }[expected["format"]]
                    if (
                        not actual
                        or actual.format != fmt
                        or actual.text != expected["payload"]
                    ):
                        raise ValueError(f"{path}: code mismatch")
                    counts[expected["format"]] += 1
        elif path.suffix in (".dcm", ".dicom"):
            ds = pydicom.dcmread(path)
            patient = {
                k: str(ds[k].value)
                for k in ("PatientName", "PatientID", "PatientBirthDate")
                if ds[k].value
            }
            if patient != channels.get("dicom", {}) or ds.BurnedInAnnotation != (
                "YES" if "text" in channels else "NO"
            ):
                raise ValueError(f"{path}: DICOM profile mismatch")
            counts["dicom"] += 1
    return dict(counts)


def read_pixels(path: Path, page: int) -> Image.Image:
    if path.suffix in (".dcm", ".dicom"):
        return Image.fromarray(pydicom.dcmread(path).pixel_array)
    if path.suffix == ".heif":
        return pillow_heif.open_heif(path).to_pillow()
    with Image.open(path) as im:
        im.seek(page - 1)
        return im.convert("RGB")


def ocr(folder: Path, rows: list[dict], language: str) -> dict:
    files = {}
    for row in rows:
        target = row["channels"].get("text")
        if not target:
            continue
        pixels = read_pixels(folder / row["file"], target.get("page", 1))
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", language, "--psm", "11"],
            input=encoded(pixels, "PNG"),
            capture_output=True,
            timeout=60,
            check=True,
        )
        text = result.stdout.decode()
        files[row["file"]] = {
            "expected": target["value"],
            "actual": text,
            "diagnostics": result.stderr.decode(errors="replace").strip(),
            "found": target["value"] in text,
        }
    return {
        "language": language,
        "version": subprocess.check_output(
            ["tesseract", "--version"], text=True
        ).splitlines()[0],
        "tested": len(files),
        "found": sum(f["found"] for f in files.values()),
        "files": files,
    }


def faces(folder: Path, rows: list[dict]) -> dict:
    """Compare face counts, without identity matching or generating embeddings."""
    import cv2

    detector = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    )
    files = {}
    for row in rows:
        name = row["file"]
        if not name.startswith(("visual/", "masked/")):
            continue
        with Image.open(folder / name) as image:
            pixels = np.asarray(image.convert("L"))
        detections = detector.detectMultiScale(pixels, 1.1, 5, minSize=(40, 40))
        files[name] = {"expected": len(row["face_boxes"]), "detected": len(detections)}
    return {
        "opencv": cv2.__version__,
        "files": files,
        "matching_counts": sum(r["expected"] == r["detected"] for r in files.values()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ocr", metavar="LANGUAGE")
    parser.add_argument("--faces", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        rows = generate(root)
        folder = root / "scan"
        report = {
            "scanner": scanner(root, rows),
            "reference_readers": verify_channels(folder, rows),
        }
        if args.ocr:
            report["ocr"] = ocr(folder, rows, args.ocr)
        if args.faces:
            report["faces"] = faces(folder, rows)
        print(json.dumps(report, ensure_ascii=False, indent=2))
