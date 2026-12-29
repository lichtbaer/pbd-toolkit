"""Rebuild the versioned comparison fixtures without running a detector."""

import json
import re
from hashlib import sha256
from html import escape
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from scripts.pdf_fixture import build_pdf

MANIFEST = Path(__file__).resolve().parents[2] / "eval/comparison/v1.json"
LABELS = ("EMAIL", "IBAN", "IP_ADDRESS")
WHITELIST = ("allow@example.test",)


def _docx(before: str, after: str) -> bytes:
    """Minimal OOXML with the first email split across styled runs."""
    ns = "http://schemas.openxmlformats.org"
    parts = {
        "[Content_Types].xml": (
            f'<Types xmlns="{ns}/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            f'<Relationships xmlns="{ns}/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{ns}/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>'
        ),
        "word/document.xml": (
            f'<w:document xmlns:w="{ns}/wordprocessingml/2006/main"><w:body><w:p>'
            f'<w:r><w:t xml:space="preserve">{before}</w:t></w:r>'
            f'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{after}</w:t></w:r>'
            "</w:p><w:sectPr/></w:body></w:document>"
        ),
    }
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for name, xml in parts.items():
            entry = ZipInfo(name)  # fixed timestamp and no compression
            entry.create_system = 3  # identical ZIP metadata on Windows and POSIX
            archive.writestr(entry, xml.encode())
    return data.getvalue()


def _render(text: str) -> dict[str, bytes]:
    before, separator, after = escape(text).partition("@")
    after = separator + after
    return {
        "txt": text.encode(),
        "html": (
            '<!doctype html><html><head><meta charset="utf-8"></head>'
            f"<body><p>{before}<strong>{after}</strong></p></body></html>"
        ).encode(),
        "docx": _docx(before, after),
        "pdf": build_pdf([text]),
    }


def materialize(directory: Path) -> list[dict]:
    """Write only fixed, verified documents. Keep all gold data out of the scan."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    directory.mkdir(parents=True, exist_ok=True)
    records = []
    for case in manifest["cases"]:
        key, text = case["case"], case["text"]
        if not re.fullmatch(r"[a-z0-9-]+", key):
            raise ValueError(f"Invalid case ID: {key}")
        broken = case.get("broken", False)
        files = {"docx": b"PK\x03\x04truncated"} if broken else _render(text)
        for extension, content in files.items():
            name = f"{key}.{extension}"
            digest = sha256(content).hexdigest()
            if digest != case["sha256"][extension]:
                raise ValueError(f"Comparison fixture checksum mismatch: {name}")
            with (directory / name).open("xb") as target:
                target.write(content)
            records.append(
                {
                    "case": key,
                    "id": name,
                    "text": text,
                    "annotations": case["annotations"],
                    "sha256": digest,
                    "broken": broken,
                }
            )
    return records
