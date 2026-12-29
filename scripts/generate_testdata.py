"""Generate the P0 scan directory and its independent extraction/regex expectations."""

import argparse
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from email.message import EmailMessage
from email.policy import SMTP
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from docx import Document
from openpyxl import Workbook

from scripts.pdf_fixture import build_pdf

ROOT = Path(__file__).resolve().parents[1]
DATA = Path("Testdaten/synthetic_data_collection")
MANIFEST = Path("eval/p0.json")
ARCHIVE = Path("dist/pbd-testdaten-p0-v1.zip")
STAMP = datetime(2000, 1, 1)


def office_bytes(document) -> bytes:
    """Remove wall-clock times from Office ZIP headers and document properties."""
    source = BytesIO()
    document.save(source)
    result = BytesIO()
    with ZipFile(source) as src, ZipFile(result, "w") as dst:
        for name in src.namelist():
            content = src.read(name)
            if name == "docProps/core.xml":
                # openpyxl resets the modification date while saving.
                content = re.sub(
                    rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ",
                    b"2000-01-01T00:00:00Z",
                    content,
                )
            dst.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
    return result.getvalue()


def contact_files(positive: bool):
    """Yield extension, bytes, location, required and forbidden text for one pair member."""

    def contact(ext: str) -> str:
        return f"fall-{ext}@example.test" if positive else "Kontakt ausstehend"

    value = contact("txt")
    yield (
        "txt",
        f"Rückfrage\n{value}".encode(),
        "letzte Zeile",
        ["Rückfrage", value],
        [],
    )
    value = contact("csv")
    csv = f"Team;Email\nArchiv;offen\nService;{value}\n"
    yield "csv", csv.encode(), "Zeile 3, Spalte 2", [f"Email: {value}"], []
    value = contact("json")
    data = {"team": [{"kontakt": "offen"}, {"kontakt": value}]}
    yield "json", json.dumps(data, indent=2).encode(), "team[1].kontakt", [value], []
    value = contact("html")
    html = (
        '<!doctype html><meta charset="utf-8"><title>Service</title>\n'
        f"<p>{value}</p><!--intern-hidden--><script>/*script-hidden*/</script>\n"
    )
    yield "html", html.encode(), "Absatz", [value], ["intern-hidden", "script-hidden"]

    value = contact("pdf")
    cover = "Kontaktliste des Servicebereichs"
    yield "pdf", build_pdf([cover, f"Kontakt: {value}"]), "Seite 2", [cover, value], []

    value = contact("docx")
    doc = Document()
    doc.core_properties.author = "Synthetic"
    doc.core_properties.last_modified_by = "Synthetic"
    doc.add_paragraph("Ende")
    doc.add_paragraph("Anfang")
    table = doc.add_table(rows=2, cols=2)
    table.style = "Table Grid"
    table.cell(0, 0).text = "Team"
    table.cell(0, 1).text = "Email"
    table.cell(1, 0).text = "Service"
    table.cell(1, 1).text = value
    yield (
        "docx",
        office_bytes(doc),
        "Tabelle 1, Zelle B2",
        ["Ende\nAnfang", value],
        ["EndeAnfang"],
    )

    value = contact("xlsx")
    book = Workbook()
    book.properties.created = STAMP
    book.properties.creator = "Synthetic"
    book.active["A1"] = "Übersicht"
    sheet = book.create_sheet("Kontakte")
    sheet.append(["Team", "Email"])
    sheet.append(["Service", value])
    sheet.column_dimensions["B"].width = 32
    yield (
        "xlsx",
        office_bytes(book),
        "Kontakte!B2",
        ["Übersicht", f"Email: {value}"],
        [],
    )

    value = contact("eml")
    mail = EmailMessage(policy=SMTP)
    mail["Subject"] = "Servicekontakt"
    mail.set_content("Siehe Anhang.")
    mail.add_attachment(
        value.encode(),
        maintype="application",
        subtype="octet-stream",
        filename="kontakt.txt",
        cte="base64",
    )
    mail.set_boundary("pbd-synthetic-boundary")
    yield "eml", mail.as_bytes(), "Anhang kontakt.txt", ["Servicekontakt", value], []

    value = contact("zip")
    archive = BytesIO()
    with ZipFile(archive, "w") as z:
        z.writestr(ZipInfo("service/kontakt.txt"), value, compress_type=ZIP_DEFLATED)
    yield "zip", archive.getvalue(), "service/kontakt.txt", [value], []

    value = contact("sqlite")
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE info (titel TEXT)")
        db.execute("INSERT INTO info VALUES ('Kontaktliste')")
        db.execute("CREATE TABLE team (kontakt TEXT)")
        db.execute("INSERT INTO team VALUES (?)", (value,))
        db.commit()
        yield "sqlite", db.serialize(), "team.kontakt", ["Kontaktliste", value], []


def generate(root: Path, *, archive: bool = False) -> None:
    target = root / DATA
    target.mkdir(parents=True, exist_ok=True)
    docs = []

    def add(name, content, location, expected, forbidden, findings):
        (target / name).write_bytes(content)
        docs.append(
            {
                "file": f"../{DATA.as_posix()}/{name}",
                "location": location,
                "expected": expected,
                "forbidden": forbidden,
                "findings": [{"type": kind, "text": text} for kind, text in findings],
            }
        )

    for variant in ("positive", "negative"):
        # Stable per-format addresses keep a missing or misattributed finding visible.
        for ext, content, location, expected, forbidden in contact_files(
            variant == "positive"
        ):
            findings = []
            if variant == "positive":
                findings = [("EMAIL", f"fall-{ext}@example.test")]
            add(
                f"kontakt-{variant}.{ext}",
                content,
                location,
                expected,
                forbidden,
                findings,
            )

    iban = "DE89 3704 0044 0532 0130 00"
    bic = "COBADEFFXXX"
    for case, line, findings in [
        ("iban-valid", f"IBAN {iban}", [("IBAN", iban)]),
        ("iban-invalid", "IBAN DE88 3704 0044 0532 0130 00", []),
        ("bic-bank", f"BIC {bic}", [("BIC", bic)]),
        ("bic-isolated", bic, []),
    ]:
        add(f"{case}.txt", line.encode(), "Zeile 1", [line], [], findings)
    email, card = "fall-k@example.test", "4111 1111 1111 1111"
    add(
        "zahlung.csv",
        f"Email;Karte\n{email};{card}\n".encode(),
        "Zeile 2",
        [f"Email: {email}", f"Karte: {card}"],
        [],
        [("EMAIL", email), ("CREDIT_CARD", card)],
    )

    manifest = root / MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        json.dumps(
            {"profile": "regex", "status": "scanned_completely", "documents": docs},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    if archive:
        files = [DATA / Path(doc["file"]).name for doc in docs]
        write_archive(root, [*files, MANIFEST])


def write_archive(root: Path, files: list[Path]) -> None:
    target = root / ARCHIVE
    target.parent.mkdir(parents=True, exist_ok=True)
    checksums = []
    with ZipFile(target, "w") as package:
        for path in [*files, Path("README.md")]:
            source = ROOT / "eval/p0.md" if path.name == "README.md" else root / path
            content = source.read_bytes()
            name = path.as_posix()
            package.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
            checksums.append(f"{hashlib.sha256(content).hexdigest()}  {name}\n")
        package.writestr(ZipInfo("SHA256SUMS"), "".join(checksums))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=ROOT, help="Destination root (default: repository)"
    )
    parser.add_argument(
        "--archive", action="store_true", help="Also write a ZIP under dist/"
    )
    args = parser.parse_args()
    generate(args.root, archive=args.archive)
