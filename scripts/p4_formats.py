"""Small format-specific writers for the synthetic P4 image corpus."""

from base64 import b64encode
from io import BytesIO
from struct import pack
from uuid import NAMESPACE_URL, uuid5

import nibabel as nib
import numpy as np
import piexif
import pillow_heif
import tifffile
import zxingcpp
from PIL import Image, PngImagePlugin
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage


def encoded(image: Image.Image, fmt: str, **kwargs) -> bytes:
    stream = BytesIO()
    image.save(stream, format=fmt, **kwargs)
    return stream.getvalue()


def jpeg(image: Image.Image, tags: dict, thumbnail: bytes | None = None) -> bytes:
    """Write standards-based EXIF, XMP and Photoshop APP13 IPTC/IIM by-line."""
    options = {}
    if "exif" in tags or thumbnail:
        exif = {"1st": {}, "thumbnail": thumbnail}
        if "exif" in tags:
            fields = tags["exif"]
            exif["0th"] = {piexif.ImageIFD.Artist: fields["artist"].encode()}
            exif["Exif"] = {
                piexif.ExifIFD.DateTimeOriginal: fields["time"].encode(),
                piexif.ExifIFD.BodySerialNumber: fields["serial"].encode(),
            }
            exif["GPS"] = {
                piexif.GPSIFD.GPSLatitudeRef: b"N",
                piexif.GPSIFD.GPSLongitudeRef: b"E",
                piexif.GPSIFD.GPSLatitude: ((fields["latitude"], 1), (0, 1), (0, 1)),
                piexif.GPSIFD.GPSLongitude: ((fields["longitude"], 1), (0, 1), (0, 1)),
            }
        options["exif"] = piexif.dump(exif)
    if "xmp" in tags:
        options["xmp"] = (
            '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:creator><rdf:Seq><rdf:li>{tags['xmp']}</rdf:li></rdf:Seq></dc:creator>"
            "</rdf:Description></rdf:RDF></x:xmpmeta>"
        ).encode()
    data = encoded(image, "JPEG", quality=91, **options)
    if "iptc" in tags:
        author = tags["iptc"].encode("ascii")
        iim = b"\x1c\x02\x50" + pack(">H", len(author)) + author
        block = (
            b"Photoshop 3.0\0"
            + b"8BIM\x04\x04\0\0"
            + pack(">I", len(iim))
            + iim
            + b"\0" * (len(iim) % 2)
        )
        data = data[:2] + b"\xff\xed" + pack(">H", len(block) + 2) + block + data[2:]
    return data


def code_image(image: Image.Image, symbology: str, payload: str) -> Image.Image:
    qr = symbology == "qr"
    fmt = zxingcpp.BarcodeFormat.QRCode if qr else zxingcpp.BarcodeFormat.Code128
    code = zxingcpp.create_barcode(payload, fmt)
    pixels = zxingcpp.write_barcode_to_image(code, scale=5 if qr else 2, add_hrt=False)
    label = Image.fromarray(np.asarray(pixels))
    out = image.copy()
    out.paste(
        label, ((512 - label.width) // 2, (512 if qr else 433) // 2 - label.height // 2)
    )
    return out


def dicom(image: Image.Image, scene: str, variant: str, patient: dict) -> bytes:
    """Secondary Capture, never a clinical acquisition. Distinct reproducible UIDs."""

    def uid(level):
        return "2.25." + str(
            uuid5(
                NAMESPACE_URL, f"https://example.test/p4/{scene}/{variant}/{level}"
            ).int
        )

    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    meta.MediaStorageSOPInstanceUID = uid("instance")
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds = FileDataset("", {}, file_meta=meta, preamble=bytes(128))
    ds.SOPClassUID, ds.SOPInstanceUID = (
        meta.MediaStorageSOPClassUID,
        meta.MediaStorageSOPInstanceUID,
    )
    ds.StudyInstanceUID, ds.SeriesInstanceUID = uid("study"), uid("series")
    ds.StudyID, ds.SeriesNumber, ds.InstanceNumber = "P4", 1, 1
    ds.StudyDate, ds.StudyTime = "20240621", "093500"
    ds.AccessionNumber, ds.ReferringPhysicianName = "", ""
    ds.PatientSex = ""
    for key in ("PatientName", "PatientID", "PatientBirthDate"):
        setattr(ds, key, patient.get(key, ""))
    ds.Modality, ds.ConversionType = "OT", "SYN"
    ds.ImageType = ["DERIVED", "SECONDARY"]
    ds.SyntheticData = "YES"
    ds.Manufacturer = "pbD synthetic test"
    ds.SeriesDescription = f"SYNTHETIC - NOT FOR DIAGNOSIS - {scene}"
    ds.BurnedInAnnotation = "YES" if variant in ("burned", "both") else "NO"
    ds.Rows, ds.Columns = image.height, image.width
    ds.PhotometricInterpretation, ds.SamplesPerPixel = "MONOCHROME2", 1
    ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 8, 8, 7, 0
    ds.PixelData = image.convert("L").tobytes()
    stream = BytesIO()
    ds.save_as(stream, enforce_file_format=True)
    return stream.getvalue()


def special_formats(lake: Image.Image, brain: Image.Image, contact: Image.Image):
    """Emit real containers, with isolated targets for metadata and alternate layers."""
    for ext in ("heic", "heif"):
        buf = BytesIO()
        source = lake if ext == "heic" else contact
        pillow_heif.from_pillow(source).save(buf, quality=85)
        yield ext, buf.getvalue(), {}
    yield "avif", encoded(lake, "AVIF", quality=80), {}
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "png@example.test")
    yield "png", encoded(lake, "PNG", pnginfo=info), {"Author": "png@example.test"}
    yield "tiff", encoded(lake, "TIFF", save_all=True, append_images=[contact]), {}
    # Flattened 8-bit RGB PSD, three planar channels and no extra resources.
    header = pack(">4sH6xHIIHH", b"8BPS", 1, 3, lake.height, lake.width, 8, 3)
    yield "psd", header + bytes(14) + b"".join(c.tobytes() for c in lake.split()), {}
    jpg = b64encode(encoded(lake, "JPEG")).decode()
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512">'
        "<metadata>svg@example.test</metadata>"
        f'<image width="512" height="512" href="data:image/jpeg;base64,{jpg}"/></svg>'
    )
    yield "svg", svg.encode(), {"metadata": "svg@example.test"}

    # A simulated RGGB sensor plane. The RAW file is deliberately headerless.
    rgb = np.asarray(lake, dtype="<u2") * 257
    raw = rgb[:, :, 1].copy()
    raw[::2, ::2] = rgb[::2, ::2, 0]
    raw[1::2, 1::2] = rgb[1::2, 1::2, 2]
    yield "raw", raw.astype("<u2").tobytes(), {}
    stream = BytesIO()
    tifffile.imwrite(
        stream,
        raw,
        photometric="CFA",
        metadata=None,
        extratags=[
            (50706, "B", 4, (1, 4, 0, 0), False),
            (50707, "B", 4, (1, 1, 0, 0), False),
            (50708, "s", 0, "P4 Synthetic", False),
            (33421, "H", 2, (2, 2), False),
            (33422, "B", 4, (0, 1, 1, 2), False),
            (50778, "H", 1, 21, False),
            (
                50721,
                "2i",
                9,
                (1, 1, 0, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 1, 0, 1, 1, 1),
                False,
            ),
        ],
    )
    yield "dng", stream.getvalue(), {}

    pixels = np.asarray(brain.convert("L"))
    nii = nib.Nifti1Image(pixels.T[:, :, None], np.eye(4))
    nii.header["descrip"] = b"SYNTHETIC P4 - NOT FOR DIAGNOSIS"
    yield "nii", nii.to_bytes(), {}
    # Fixed header (pynrrd's writer inserts a timestamp).
    header = (
        b"NRRD0005\n# SYNTHETIC P4 - NOT FOR DIAGNOSIS\ntype: uint8\n"
        b"dimension: 3\nsizes: 512 512 1\nencoding: raw\n\n"
    )
    yield "nrrd", header + pixels.tobytes(), {}
