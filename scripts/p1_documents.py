"""Small binary documents for the P1 format and container checks."""

import sqlite3
import struct
from contextlib import closing
from email.message import EmailMessage
from email.policy import SMTP
from io import BytesIO
from pathlib import Path
from xml.etree.ElementTree import canonicalize
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import xlwt
from docx import Document
from extract_msg import OleWriter
from odf.opendocument import OpenDocumentSpreadsheet, OpenDocumentText
from odf.table import Table, TableCell, TableRow
from odf.text import P
from openpyxl import Workbook

from scripts.generate_testdata import STAMP, office_bytes
from scripts.msg_fixture import _build_msg

IBAN = "DE89 3704 0044 0532 0130 00"
TAX_ID = "42857613967"
ROWS = (("Personal", "IBAN", "Steuer-ID", "Leer"), ("0007", IBAN, TAX_ID, ""))


def archive(files: dict[str, bytes]) -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as out:
        for name, data in files.items():
            compression = 0 if name == "mimetype" else ZIP_DEFLATED
            out.writestr(ZipInfo(name), data, compress_type=compression)
    return buf.getvalue()


def word() -> bytes:
    doc = Document()
    doc.core_properties.author = "Synthetic"
    doc.core_properties.last_modified_by = "Synthetic"
    doc.sections[0].header.paragraphs[0].text = "kopf@example.test"
    doc.sections[0].footer.paragraphs[0].text = "fuss@example.test"
    doc.add_heading("Bewerbung", level=1)
    para = doc.add_paragraph("Rückmeldung an ")
    para.add_run("buero").bold = True
    para.add_run("@example.test")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "archiv@example.test"
    return office_bytes(doc)


def opendocument(sheet: bool) -> bytes:
    if sheet:
        doc = OpenDocumentSpreadsheet()
        for title, rows in (("Info", (("Abrechnung",),)), ("Lohnliste", ROWS)):
            table = Table(name=title)
            for values in rows:
                row = TableRow()
                for value in values:
                    cell = TableCell(valuetype="string")
                    cell.addElement(P(text=value))
                    row.addElement(cell)
                table.addElement(row)
            doc.spreadsheet.addElement(table)
    else:
        doc = OpenDocumentText()
        doc.text.addElement(P(text="Arztbrief für die Praxis"))
        doc.text.addElement(P(text="Rückfragen: praxis@example.test"))
    data = BytesIO()
    doc.save(data)
    # odfpy can carry unused namespace declarations across calls.
    with ZipFile(data) as src:
        return archive(
            {
                name: canonicalize(src.read(name)).encode()
                if name.endswith(".xml")
                else src.read(name)
                for name in src.namelist()
            }
        )


def spreadsheet(legacy: bool) -> bytes:
    if legacy:
        book = xlwt.Workbook()
        book.add_sheet("Info").write(0, 0, "Abrechnung")
        sheet = book.add_sheet("Lohnliste")
        for i, row in enumerate(ROWS):
            for j, value in enumerate(row):
                sheet.write(i, j, value)
        data = BytesIO()
        book.save(data)
        return data.getvalue()

    book = Workbook()
    book.properties.created = STAMP
    book.active["A1"] = "Abrechnung"
    sheet = book.create_sheet("Lohnliste")
    for row in ROWS:
        sheet.append(row)
    sheet["E1"] = "Kontakt"
    sheet["E2"] = '="lohn"&"@example.test"'
    # openpyxl does not calculate formulas. Supply the saved string result
    # a reader using data_only=True should see, while keeping the formula.
    with ZipFile(BytesIO(office_bytes(book))) as src:
        files = {name: src.read(name) for name in src.namelist()}
    name = "xl/worksheets/sheet2.xml"
    files[name] = (
        files[name]
        .replace(b'<c r="E2">', b'<c r="E2" t="str">')
        .replace(b"</f><v></v>", b"</f><v>lohn@example.test</v>")
    )
    return archive(files)


def legacy_slides(path: Path) -> None:
    """Minimal PowerPoint Document stream with slide and notes containers."""
    writer = OleWriter()

    def container(kind, value):
        raw = value.encode("utf-16-le")
        atom = struct.pack("<HHI", 0, 4008, len(raw)) + raw
        return struct.pack("<HHI", 15, kind, len(atom)) + atom

    writer.addEntry(
        "PowerPoint Document",
        container(1006, "folie@example.test") + container(1008, "notiz@example.test"),
    )
    writer.write(str(path))


def database() -> bytes:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE info (name TEXT)")
        db.execute("INSERT INTO info VALUES ('Übersicht')")
        db.execute("CREATE TABLE crm (mail TEXT, note BLOB, other TEXT, code INTEGER)")
        db.execute(
            "INSERT INTO crm VALUES (?,?,NULL,12345)",
            ("crm@example.test", "Grüße an blob@example.test".encode()),
        )
        db.commit()
        return db.serialize()


def outlook(path: Path, document: bytes) -> None:
    child = BytesIO()
    # OleWriter accepts a binary stream as well as a local path.
    _build_msg(
        child,
        subject="Weiterleitung",
        body="kind@example.test",
        html=b"<p>Weitergeleitet</p>",
    )
    _build_msg(
        path,
        subject="Rückfrage",
        body="text@example.test",
        sender_name="Service",
        sender_email="absender@example.test",
        recipients=[("Empfang", "empfang@example.test", 1)],
        html=b"<p>html&#64;example.test</p>",
        attachments=[
            ("brief.docx", "brief.docx", "Brief", document),
            ("weiter.msg", "weiter.msg", "Weiterleitung", child.getvalue()),
        ],
    )


def message(body: str, attachments: dict[str, bytes], *, reply=False) -> bytes:
    mail = EmailMessage(policy=SMTP)
    mail["Subject"] = "Re: Anfrage" if reply else "Anfrage"
    mail.set_content(body)
    if reply:
        mail["From"] = "from@example.test"
        mail["To"] = "to@example.test"
        mail.add_alternative("<p>alternative@example.test</p>", subtype="html")
        mail.set_boundary("pbd-alternative")
    for name, payload in attachments.items():
        mail.add_attachment(
            payload, maintype="application", subtype="octet-stream", filename=name
        )
    if attachments:
        mail.set_boundary("pbd-mixed")
    return mail.as_bytes()
