"""Opt-in local image channels. No remote models, URL loading or identity matching."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

from defusedxml.ElementTree import fromstring
from PIL import Image, ImageFile, IptcImagePlugin, PngImagePlugin

from pbd_toolkit.core.constants import OCR_LANGUAGES
from pbd_toolkit.core.skip_counters import record_skip
from pbd_toolkit.file_processors.image_processor import ImageProcessor

if TYPE_CHECKING:
    from pbd_toolkit.core.config import Config

_DICOM = {".dcm", ".dicom"}
_HEIF = {".heic", ".heif"}
_EXTENSIONS = (
    _DICOM | _HEIF | {".avif", ".psd", ".svg", *ImageProcessor.SUPPORTED_EXTENSIONS}
)
_RASTER = ("JPEG", "PNG", "GIF", "BMP", "TIFF", "WEBP", "AVIF", "PSD")
_MAX_PIXELS = 20_000_000
_MAX_FRAMES = 32
MAX_TEXT = 65536


def enabled(config: Config, ext: str) -> bool:
    return ext.lower() in _EXTENSIONS and any(
        getattr(config, key, False) is True
        for key in ("image_privacy", "image_ocr", "image_faces")
    )


@dataclass(frozen=True)
class Signal:
    """A typed finding, or unclassified text for the selected local engines."""

    source: str
    text: str
    label: str = ""
    page: int = 1
    box: tuple[int, int, int, int] | None = None

    @property
    def metadata(self) -> dict:
        data: dict = {"image_source": self.source, "page": self.page}
        if self.box:
            data["box"] = list(self.box)
        return data


def _coordinate(ref, values) -> float:
    degrees, minutes, seconds = map(float, values)
    return (degrees + minutes / 60 + seconds / 3600) * (-1 if ref in ("S", "W") else 1)


def _author(source: str, text: str, page: int) -> Signal:
    # Field semantics can identify a name even in regex-only mode.
    return Signal(source, text, "" if "@" in text else "IMAGE_AUTHOR", page)


def _metadata(image: ImageFile.ImageFile, page: int) -> Iterator[Signal]:
    exif = image.getexif()
    if exif.get(315):
        yield _author("exif.artist", str(exif[315]), page)
    if exif.get(270):
        yield Signal("exif.description", str(exif[270]), page=page)
    camera = exif.get_ifd(34665)
    if camera.get(42032):
        yield _author("exif.owner", str(camera[42032]), page)
    if camera.get(42033):
        yield Signal("exif.serial", str(camera[42033]), "IMAGE_DEVICE", page)
    timestamp = camera.get(36867) or exif.get(306)
    if timestamp:
        yield Signal("exif.time", str(timestamp), "IMAGE_TIMESTAMP", page)
    gps = exif.get_ifd(34853)
    if gps:
        lat = _coordinate(gps[1], gps[2])
        lon = _coordinate(gps[3], gps[4])
        yield Signal("exif.gps", f"{lat:.6f}, {lon:.6f}", "IMAGE_GPS", page)

    iptc = IptcImagePlugin.getiptcinfo(image) or {}
    for key in ((2, 80), (2, 116), (2, 120)):
        values = iptc.get(key, [])
        for raw in values if isinstance(values, list) else [values]:
            text = raw.decode("utf-8", errors="replace")
            yield (
                _author("iptc.byline", text, page)
                if key == (2, 80)
                else Signal("iptc", text, page=page)
            )
    if isinstance(image, PngImagePlugin.PngImageFile):
        for keyword, value in image.text.items():
            if keyword != "XML:com.adobe.xmp":
                yield (
                    _author("png.author", value, page)
                    if keyword.lower() == "author"
                    else Signal("png.text", value, page=page)
                )
    if packet := image.info.get("xmp"):
        root = fromstring(packet)
        # Walk once, keeping the creator context through RDF lists.
        stack = [(root, False)]
        while stack:
            node, in_creator = stack.pop()
            creator = in_creator or node.tag.rsplit("}", 1)[-1] == "creator"
            if node.text and node.text.strip():
                text = node.text.strip()
                yield (
                    _author("xmp.creator", text, page)
                    if creator
                    else Signal("xmp.text", text, page=page)
                )
            for value in node.attrib.values():
                yield Signal("xmp.attribute", value, page=page)
            stack.extend((child, creator) for child in node)


def _thumbnail(image: Image.Image) -> bytes | None:
    raw = image.info.get("exif") or b""
    if not raw.startswith(b"Exif\0\0"):
        return None
    ifd = image.getexif().get_ifd(-1)  # IFD1, relative to TIFF header
    if not ifd:
        return None
    offset, size = 6 + ifd[513], ifd[514]
    if offset < 6 or size <= 0 or offset + size > len(raw):
        raise ValueError("Invalid EXIF preview")
    return raw[offset : offset + size]


def _ocr(image: Image.Image, deadline: float | None) -> str:
    buffer = BytesIO()
    image.save(buffer, "PNG")
    timeout = min(30.0, deadline - time.monotonic()) if deadline is not None else 30.0
    if timeout <= 0:
        raise TimeoutError
    result = subprocess.run(
        [
            "tesseract",
            "stdin",
            "stdout",
            "-l",
            os.getenv("PBD_OCR_LANG", OCR_LANGUAGES),
            "--psm",
            "11",
        ],
        input=buffer.getvalue(),
        capture_output=True,
        check=True,
        timeout=timeout,
    )
    return result.stdout.decode("utf-8")


def _faces(image: Image.Image) -> Iterator[tuple[int, int, int, int]]:
    import cv2
    import numpy as np
    from cv2.data import haarcascades

    detector = cv2.CascadeClassifier(
        haarcascades + "haarcascade_frontalface_default.xml"
    )
    for x, y, w, h in detector.detectMultiScale(
        np.asarray(image), 1.1, 5, minSize=(40, 40)
    ):
        yield int(x), int(y), int(x + w), int(y + h)


def _pixels(
    image: Image.Image,
    config: Config,
    deadline: float | None,
    page: int,
    prefix: str = "",
) -> Iterator[Signal]:
    if image.width * image.height > _MAX_PIXELS:
        record_skip("image_pixel_limit")
        return
    gray = image.convert("L")
    gray.info.clear()
    try:
        import zxingcpp

        for code in zxingcpp.read_barcodes(
            gray, formats=zxingcpp.BarcodeFormats([zxingcpp.QRCode, zxingcpp.Code128])
        ):
            source = "qr" if code.format == zxingcpp.QRCode else "code128"
            yield Signal(prefix + source, code.text, page=page)
    except Exception:
        record_skip("image_codes_failed")
    if config.image_ocr:
        try:
            yield Signal(prefix + "ocr", _ocr(gray, deadline), page=page)
        except Exception:
            record_skip("image_ocr_failed")
    if deadline is not None and time.monotonic() >= deadline:
        record_skip("image_timeout")
        return
    if config.image_faces:
        try:
            for box in _faces(gray):
                yield Signal(
                    prefix + "face",
                    f"Face {prefix}p{page} {box}",
                    "IMAGE_FACE",
                    page,
                    box,
                )
        except Exception:
            record_skip("image_faces_failed")


def _dicom(path: Path, config: Config, deadline: float | None) -> Iterator[Signal]:
    """Part 10 single-frame uncompressed monochrome images. Preserve tags on pixel errors."""
    import pydicom
    from pydicom.filereader import read_file_meta_info

    # Whole-dataset deflation would inflate before any pixel checks.
    if read_file_meta_info(str(path)).TransferSyntaxUID.is_deflated:
        record_skip("image_dicom_deflated")
        return

    tags = {
        "PatientName": "IMAGE_PATIENT_NAME",
        "PatientID": "IMAGE_PATIENT_ID",
        "PatientBirthDate": "IMAGE_BIRTH_DATE",
    }
    ds = pydicom.dcmread(
        path,
        specific_tags=[
            *tags,
            "Rows",
            "Columns",
            "SamplesPerPixel",
            "BitsAllocated",
            "BitsStored",
            "HighBit",
            "PixelRepresentation",
            "PhotometricInterpretation",
            "NumberOfFrames",
            "PixelData",
        ],
    )
    for key, label in tags.items():
        value = ds.get(key)
        if value:
            yield Signal("dicom." + key, str(value), label)
    if (
        ds.file_meta.TransferSyntaxUID.is_compressed
        or int(ds.get("NumberOfFrames", 1)) != 1
        or ds.SamplesPerPixel != 1
        or ds.PhotometricInterpretation not in ("MONOCHROME1", "MONOCHROME2")
        or ds.BitsAllocated not in (8, 16)
        or ds.Rows * ds.Columns > _MAX_PIXELS
    ):
        record_skip("image_dicom_pixels_unsupported")
        return
    import numpy as np

    # Do not let a decoder infer extra frames from an oversized payload.
    size = ds.Rows * ds.Columns * (ds.BitsAllocated // 8)
    if len(ds.PixelData) != size + size % 2:
        record_skip("image_dicom_pixel_length")
        return
    pixels = ds.pixel_array
    if pixels.dtype != np.uint8:
        scaled = pixels.astype("float32")
        scaled -= scaled.min()
        pixels = (scaled * (255 / max(1, scaled.max()))).astype("uint8")
    if ds.PhotometricInterpretation == "MONOCHROME1":
        pixels = 255 - pixels
    yield from _pixels(Image.fromarray(pixels), config, deadline, 1)


def _raster(
    image: ImageFile.ImageFile, config: Config, deadline: float | None
) -> Iterator[Signal]:
    for index in range(_MAX_FRAMES + 1):
        if deadline is not None and time.monotonic() >= deadline:
            record_skip("image_timeout")
            return
        try:
            image.seek(index)
        except EOFError:
            return
        if index == _MAX_FRAMES or image.width * image.height > _MAX_PIXELS:
            record_skip(
                "image_frame_limit" if index == _MAX_FRAMES else "image_pixel_limit"
            )
            return
        page = index + 1
        try:
            yield from _metadata(image, page)
        except Exception:
            record_skip("image_metadata_failed")
        try:
            if preview := _thumbnail(image):
                with Image.open(BytesIO(preview), formats=["JPEG"]) as thumb:
                    yield from _pixels(thumb, config, deadline, page, "thumbnail.")
        except Exception:
            record_skip("image_thumbnail_failed")
        yield from _pixels(image, config, deadline, page)


def signals(
    path: Path, ext: str, config: Config, deadline: float | None
) -> Iterator[Signal]:
    """Read only within the scan root. Isolate parser failures from other files."""
    yield Signal("filename", path.stem)
    root = Path(config.path).absolute()
    if config.path and path.absolute().is_relative_to(root):
        for parent in path.absolute().relative_to(root).parent.parts:
            yield Signal(
                "directory", parent if "@" in parent else parent.replace("_", " ")
            )
    try:
        if path.stat().st_size > 64 * 1024 * 1024:
            record_skip("image_byte_limit")
        elif ext in _DICOM:
            yield from _dicom(path, config, deadline)
        elif ext == ".svg":
            # Never render SVG or load linked resources.
            svg = fromstring(path.read_bytes())
            for value in svg.itertext():
                yield Signal("svg.text", value)
            record_skip("image_svg_rendering_unsupported")
        elif ext in _HEIF:
            from pillow_heif import HeifImageFile

            with HeifImageFile(path) as image:
                yield from _raster(image, config, deadline)
        else:
            with Image.open(path, formats=list(_RASTER)) as raster:
                yield from _raster(raster, config, deadline)
    except ImportError:
        record_skip("image_decoder_missing")
    except Exception:
        # Decoder errors can contain private fields or entire paths.
        record_skip("image_decode_failed")
