"""Small synthetic extraction fixtures for additional P1 file processors."""

from email.message import EmailMessage
from io import BytesIO
from xml.etree.ElementTree import canonicalize
from zipfile import ZipFile, ZipInfo

from odf.opendocument import OpenDocumentText
from odf.text import H, P
from pptx import Presentation
from pptx.util import Inches


def stable_zip(source: BytesIO, *, odt: bool = False) -> bytes:
    """Preserve compression (including ODT mimetype) but drop ZIP timestamps."""
    output = BytesIO()
    with ZipFile(source) as src, ZipFile(output, "w") as dst:
        for entry in src.infolist():
            content = src.read(entry)
            # odfpy accumulates unused namespace declarations across calls.
            # Only canonicalize XML produced locally by the ODT writer.
            if odt and entry.filename.endswith(".xml"):
                content = canonicalize(content).encode()
            dst.writestr(
                ZipInfo(entry.filename),
                content,
                compress_type=entry.compress_type,
            )
    return output.getvalue()


def letter(value: str) -> bytes:
    doc = OpenDocumentText()
    doc.text.addElement(H(outlinelevel=1, text="Rückmeldung zum Antrag"))
    doc.text.addElement(
        P(text="Bitte richten Sie Ihre Antwort an die zuständige Stelle.")
    )
    doc.text.addElement(P(text=f"Kontakt: {value}"))
    stream = BytesIO()
    doc.save(stream)
    return stable_zip(stream, odt=True)


def slides(value: str) -> bytes:
    deck = Presentation()
    deck.core_properties.author = "Synthetic"
    deck.core_properties.last_modified_by = "Synthetic"
    for title in ("Einweisung", "Rückfragen"):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_textbox(
            Inches(1), Inches(1), Inches(7), Inches(1)
        ).text = title
    slide.notes_slide.notes_text_frame.text = f"Nur im Vortrag nennen: {value}"
    stream = BytesIO()
    deck.save(stream)
    return stable_zip(stream)


def mailbox(value: str) -> bytes:
    first = EmailMessage()
    first["Subject"] = "Anfrage zum Versand"
    first.set_content("Wer betreut den Versand?")
    reply = EmailMessage()
    reply["Subject"] = "Re: Anfrage zum Versand"
    reply.set_content("Siehe Anhang.")
    reply.add_attachment(
        value.encode(),
        maintype="application",
        subtype="octet-stream",
        filename="kontakt.txt",
        cte="base64",
    )
    reply.set_boundary("pbd-mail-boundary")
    delimiter = b"From service Sat Jan  1 00:00:00 2000\n"
    return delimiter + first.as_bytes() + b"\n" + delimiter + reply.as_bytes()


def fixtures(positive: bool):
    """Render a contact or a neutral placeholder at the same target location."""

    def contact(ext: str):
        return f"p1-{ext}@example.test" if positive else "offen"

    yield "odt", letter(contact("odt")), ["Rückmeldung zum Antrag"], []
    yield "pptx", slides(contact("pptx")), ["Rückfragen", "Nur im Vortrag nennen"], []
    yield (
        "mbox",
        mailbox(contact("mbox")),
        ["Wer betreut den Versand?", "Siehe Anhang."],
        [],
    )
    card = "BEGIN:VCARD\r\nVERSION:3.0\r\nN:Service;;;;\r\nFN:Service\r\n"
    if positive:
        card += f"EMAIL;TYPE=WORK:{contact('vcf')}\r\n"
    else:
        card += "NOTE:offen\r\n"
    yield "vcf", (card + "END:VCARD\r\n").encode(), ["Service"], ["BEGIN:VCARD"]
    calendar = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//pbD//P1//DE\r\nBEGIN:VEVENT\r\n"
        "UID:pbd-event\r\nDTSTAMP:20250101T120000Z\r\nDTSTART:20250201T120000Z\r\n"
        "SUMMARY:Teamrunde\r\n"
    )
    calendar += (
        f"ATTENDEE:mailto:{contact('ics')}\r\n" if positive else "DESCRIPTION:offen\r\n"
    )
    yield (
        "ics",
        (calendar + "END:VEVENT\r\nEND:VCALENDAR\r\n").encode(),
        ["Teamrunde"],
        ["BEGIN:VEVENT"],
    )
    yield (
        "ini",
        f"[service]\n# hidden@example.test\nmail={contact('ini')}\n".encode(),
        ["[service]"],
        ["hidden@example.test"],
    )
    yield (
        "yaml",
        f"teams:\n  - name: Support\n    details:\n      mail: {contact('yaml')}\n".encode(),
        ["Support"],
        [],
    )
    yield (
        "md",
        f"# Hotline\n\n```\nmail={contact('md')}\n```\n".encode(),
        ["Hotline"],
        [],
    )
    yield (
        "rtf",
        (r"{\rtf1\ansi\b Service\b0\par " + contact("rtf") + "}").encode(),
        ["Service"],
        [r"\rtf1"],
    )
    csv = f'Team;Kontakt\r\n"Müller; Service";{contact("csv")}\r\n'
    yield "csv", csv.encode("cp1252"), ["Team: Müller; Service", "Kontakt: "], []
