"""Shared PDF builder for synthetic scanner fixtures."""

import zlib

from PIL import Image


def _pdf_string(text: str) -> str:
    """Escape a string for use inside a PDF literal ``( ... )``."""
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(pages: list[str | Image.Image]) -> bytes:
    """Build a minimal PDF with Helvetica text pages or raster-only image pages.

    An empty string produces a page without any content stream text (a "scanned"
    page from pdfminer's point of view).
    """
    objs: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objs.append(
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("latin-1")
    )
    font_obj = 3 + 2 * len(pages)
    images = []
    for i, text in enumerate(pages):
        resources = f"/Font << /F1 {font_obj} 0 R >>"
        if isinstance(text, Image.Image):
            data = zlib.compress(text.convert("RGB").tobytes())
            images.append(
                (
                    f"<< /Type /XObject /Subtype /Image /Width {text.width} /Height {text.height} "
                    f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
                    f"/Length {len(data)} >>\nstream\n"
                ).encode()
                + data
                + b"\nendstream"
            )
            resources = f"/XObject << /Im {font_obj + len(images)} 0 R >>"
        page_obj = 3 + 2 * i
        content_obj = page_obj + 1
        objs.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << {resources} >> "
                f"/Contents {content_obj} 0 R >>"
            ).encode("latin-1")
        )
        if isinstance(text, Image.Image):
            scale = min(540 / text.width, 720 / text.height)
            stream = f"q {text.width * scale:g} 0 0 {text.height * scale:g} 36 36 cm /Im Do Q"
        elif text:
            ops = " ".join(f"({_pdf_string(line)}) Tj T*" for line in text.split("\n"))
            stream = f"BT /F1 12 Tf 72 720 Td 14 TL {ops} ET"
        else:
            stream = ""
        objs.append(
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream".encode(
                "latin-1"
            )
        )
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    objs.extend(images)

    out = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode("latin-1") + obj + b"\nendobj\n"
    xref_offset = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1")
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode("latin-1")
    out += (
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode("latin-1")
    return out
