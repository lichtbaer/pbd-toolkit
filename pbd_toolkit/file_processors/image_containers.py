"""Bounded local readers for uncompressed medical volumes and Bayer sensor data."""

from __future__ import annotations

import struct
import time
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO

from PIL import Image

from pbd_toolkit.core.constants import IMAGE_MAX_FRAMES, IMAGE_MAX_PIXELS
from pbd_toolkit.core.scan_options import raw_dimensions
from pbd_toolkit.core.skip_counters import record_skip


@dataclass(frozen=True)
class Field:
    source: str
    text: str
    label: str = ""


def _volume(
    data: memoryview, shape: tuple[int, ...], dtype: str, deadline: float | None
) -> Iterator[Image.Image]:
    import numpy as np

    if len(shape) not in (2, 3) or min(shape) <= 0:
        record_skip("image_volume_dimensions")
        return
    width, height = shape[:2]
    depth = shape[2] if len(shape) == 3 else 1
    if width * height > IMAGE_MAX_PIXELS:
        record_skip("image_pixel_limit")
        return
    if len(data) != width * height * depth * np.dtype(dtype).itemsize:
        record_skip("image_volume_length")
        return
    planes = np.frombuffer(data, dtype=dtype).reshape(depth, height, width)
    for index, plane in enumerate(planes):
        if index >= IMAGE_MAX_FRAMES:
            record_skip("image_frame_limit")
            return
        if deadline is not None and time.monotonic() >= deadline:
            record_skip("image_timeout")
            return
        if plane.dtype != np.uint8:
            if not np.isfinite(plane).all():
                record_skip("image_volume_nonfinite")
                return
            scaled = plane.astype("float64" if plane.dtype.itemsize == 4 else "float32")
            scaled -= scaled.min()
            peak = scaled.max()
            if peak:
                scaled /= peak
            plane = (scaled * 255).astype("uint8")
        yield Image.fromarray(plane)


def nifti(data: bytes, deadline: float | None) -> Iterator[Field | Image.Image]:
    """Single-file NIfTI-1. Never resolve a companion file."""
    if len(data) < 352 or data[344:348] != b"n+1\x00":
        record_skip("image_nifti_header")
        return
    order = "<" if data[:4] == struct.pack("<i", 348) else ">"
    if struct.unpack_from(order + "i", data)[0] != 348:
        record_skip("image_nifti_header")
        return
    for name, start, end in (
        ("description", 148, 228),
        ("aux_file", 228, 252),
        ("intent_name", 328, 344),
    ):
        value = data[start:end].split(b"\0", 1)[0].decode("utf-8", "replace").strip()
        if value:
            yield Field("nifti." + name, value)
    count, *dims = struct.unpack_from(order + "8h", data, 40)
    kind, bits = struct.unpack_from(order + "hh", data, 70)
    dtype = {2: "u1", 4: "i2", 8: "i4", 16: "f4", 256: "i1", 512: "u2", 768: "u4"}.get(
        kind
    )
    offset = struct.unpack_from(order + "f", data, 108)[0]
    if (
        count not in (2, 3)
        or not dtype
        or bits != 8 * int(dtype[1])
        or not offset.is_integer()
        or not 352 <= offset <= len(data)
    ):
        record_skip("image_nifti_layout")
        return
    if data[348]:
        record_skip("image_nifti_extensions")
    yield from _volume(
        memoryview(data)[int(offset) :], tuple(dims[:count]), order + dtype, deadline
    )


def nrrd(data: bytes, deadline: float | None) -> Iterator[Field | Image.Image]:
    """Only inline raw NRRD. No detached paths, filenames, or codecs."""
    stream = BytesIO(data)
    if stream.readline(16).strip() not in (b"NRRD0004", b"NRRD0005"):
        record_skip("image_nrrd_header")
        return
    fields = {}
    while True:
        line = stream.readline(65537)
        if not line or stream.tell() > 65536:
            record_skip("image_nrrd_header")
            return
        if line in (b"\n", b"\r\n"):
            break
        text = line.decode("utf8", "replace").strip()
        if text.startswith("#"):
            yield Field("nrrd.comment", text[1:].strip())
            continue
        key, sep, value = text.partition(":")
        key = key.lower().strip()
        if not sep or key in fields:
            record_skip("image_nrrd_header")
            return
        fields[key] = value.strip().lower()
        if key in ("content", "sample units", "labels") or value.startswith("="):
            yield Field("nrrd.field", value.removeprefix("=").strip())
    sizes = tuple(int(n) for n in fields["sizes"].split())
    dtype = {
        "uint8": "u1",
        "uchar": "u1",
        "unsigned char": "u1",
        "uint16": "u2",
        "ushort": "u2",
        "unsigned short": "u2",
        "short": "i2",
        "int16": "i2",
        "float": "f4",
    }.get(fields["type"])
    endian = fields.get("endian")
    if (
        not dtype
        or (dtype != "u1" and endian not in ("little", "big"))
        or fields.get("encoding") != "raw"
        or int(fields["dimension"]) != len(sizes)
        or fields.keys()
        & {"data file", "datafile", "byte skip", "byteskip", "line skip", "lineskip"}
    ):
        record_skip("image_nrrd_layout")
        return
    yield from _volume(
        memoryview(data)[stream.tell() :],
        sizes,
        (">" if endian == "big" else "<") + dtype,
        deadline,
    )


def _bayer(plane) -> Image.Image:
    """Combine each RGGB cell into one RGB pixel. Avoid inventing missing samples."""
    import numpy as np

    red = plane[::2, ::2]
    green = (plane[::2, 1::2].astype("uint32") + plane[1::2, ::2]) // 2
    blue = plane[1::2, 1::2]
    rgb = np.stack([red, green, blue], axis=-1)
    peak = max(1, int(rgb.max()))
    return Image.fromarray(((rgb * 255) // peak).astype("uint8"))


def raw(data: bytes, size: str | None) -> Iterator[Image.Image]:
    if not size:
        record_skip("image_raw_size_required")
        return
    width, height = raw_dimensions(size)
    if len(data) != width * height * 2:
        record_skip("image_raw_length")
        return
    import numpy as np

    yield _bayer(np.frombuffer(data, dtype="<u2").reshape(height, width))


def dng(data: bytes) -> Iterator[Field | Image.Image]:
    """Read one uncompressed, strip-based DNG plane without external resources."""
    from tifffile import TiffFile, TiffPage

    with TiffFile(BytesIO(data), is_ome=False) as tiff:
        page = tiff.pages[0]
        if not isinstance(page, TiffPage):
            record_skip("image_dng_header")
            return
        tags = page.tags
        if 50706 not in tags:
            record_skip("image_dng_header")
            return
        for tag, name, label in (
            (315, "artist", "IMAGE_AUTHOR"),
            (42033, "serial", "IMAGE_DEVICE"),
            (50735, "serial", "IMAGE_DEVICE"),
            (270, "description", ""),
            (306, "time", "IMAGE_TIMESTAMP"),
        ):
            if tag in tags:
                value = str(tags[tag].value)
                yield Field("dng." + name, value, "" if "@" in value else label)
        if (
            page.subifds
            or tiff.pages[1:2]
            or 34665 in tags
            or 34853 in tags
            or 700 in tags
        ):
            record_skip("image_dng_extra_content")
        w, h = page.imagewidth, page.imagelength
        if (
            w * h > IMAGE_MAX_PIXELS
            or w % 2
            or h % 2
            or page.shape != (h, w)
            or page.is_tiled
            or page.compression != 1
            or page.photometric != 32803
            or page.bitspersample != 16
            or page.dtype is None
            or page.dtype.kind != "u"
            or tags[33421].value != (2, 2)
            or tags[33422].value != b"\x00\x01\x01\x02"
            or sum(page.databytecounts) != w * h * 2
            or len(page.dataoffsets) != len(page.databytecounts)
            or any(
                offset <= 0 or length <= 0 or offset + length > len(data)
                for offset, length in zip(page.dataoffsets, page.databytecounts)
            )
        ):
            record_skip("image_dng_layout")
            return
        yield _bayer(page.asarray(maxworkers=1))
