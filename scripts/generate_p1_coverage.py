"""Generate independent P1 format, coverage and reporting fixtures."""

import argparse
import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import gmtime

from PIL import Image

from scripts.msg_fixture import _build_msg
from scripts.p1_documents import (
    IBAN,
    TAX_ID,
    archive,
    database,
    legacy_slides,
    message,
    opendocument,
    outlook,
    spreadsheet,
    word,
)
from scripts.pdf_fixture import build_pdf

GUIDE = Path(__file__).resolve().parents[1] / "eval/p1-coverage.md"
CARD = "4111 1111 1111 1111"


def write_json(path: Path, data) -> None:
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())


def formats(root: Path) -> None:
    folder = root / "formats"
    folder.mkdir(exist_ok=True)
    docs = []

    def add(name, data, *expected, forbidden=()):
        path = folder / name
        if data is not None:
            path.write_bytes(data if isinstance(data, bytes) else data.encode())
        docs.append(
            {
                "file": f"formats/{name}",
                "expected": list(expected),
                "forbidden": list(forbidden),
            }
        )

    # Text, folded contacts and structured exports.
    add(
        "support.txt",
        "Rückfrage\r\n"
        + "x" * 65517
        + " start@example.test\r\nEnde: ende@example.test",
        "Rückfrage",
        "start@example.test",
        "ende@example.test",
    )
    for suffix in ("md", "markdown", "mdown", "mkd"):
        add(
            "notiz." + suffix,
            "# Rückmeldung\n\n**Mira Musterfeld**\n\n`support@example.test`",
            "Rückmeldung",
            "Mira Musterfeld",
            "support@example.test",
        )
    for suffix in ("htm", "html"):
        add(
            "formular." + suffix,
            "<p>sichtbar@example.test</p><!--kommentar@example.test--><script>hidden@example.test</script>",
            "sichtbar@example.test",
            forbidden=["kommentar@example.test", "hidden@example.test"],
        )
    add(
        "formular.xml",
        '<export mail="attribut@example.test"><team>element@example.test</team></export>',
        "attribut@example.test",
        "element@example.test",
    )
    export = {"teams": [{"contacts": ["liste@example.test"]}]}
    add("export.json", json.dumps(export), "liste@example.test")
    for suffix in ("yaml", "yml"):
        add(
            "export." + suffix,
            "teams:\n  - contacts:\n    - liste@example.test\n",
            "liste@example.test",
        )
    for suffix in ("ini", "properties", "cfg", "conf", "env"):
        add(
            "app." + suffix,
            "# ignore@example.test\noperator=admin@example.test\nip=192.0.2.42\npassword=INVALID-DEMO\n",
            "admin@example.test",
            "192.0.2.42",
            "INVALID-DEMO",
            forbidden=["ignore@example.test"],
        )
    add(
        "kontakte.vcf",
        "BEGIN:VCARD\r\nVERSION:3.0\r\nN:Musterfeld;Mira;;;\r\nFN:Mira Musterfeld\r\nTEL:+49 30 23125 001\r\nEMAIL:team@exam\r\n ple.test\r\nEND:VCARD\r\n",
        "team@example.test",
        "+49 30 23125 001",
    )
    calendar = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//pbD//P1//DE\r\n"
    for suffix in ("ics", "ical"):
        add(
            "besprechung." + suffix,
            calendar
            + "BEGIN:VEVENT\r\nUID:pbd-event\r\nDTSTAMP:20250101T120000Z\r\nDTSTART:20250102T120000Z\r\nLOCATION:Köln\r\nORGANIZER;CN=Team:mailto:orga@example.test\r\nATTENDEE;CN=Gast:mailto:gast@exa\r\n\tmple.test\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
            "Köln",
            "orga@example.test",
            "gast@example.test",
        )
    add(
        "belegung.ifb",
        calendar
        + "BEGIN:VFREEBUSY\r\nUID:raum-a\r\nDTSTAMP:20250101T120000Z\r\nFREEBUSY:20250102T120000Z/PT1H\r\nEND:VFREEBUSY\r\nEND:VCALENDAR\r\n",
        "raum-a",
    )
    for suffix in ("db", "sqlite", "sqlite3"):
        add(
            "crm." + suffix,
            database(),
            "Übersicht",
            "crm@example.test",
            "Grüße an blob@example.test",
            forbidden=["12345"],
        )

    for sep, encoding, name in [
        (",", "utf-8-sig", "komma"),
        (";", "cp1252", "semikolon"),
        ("\t", "utf-8", "tab"),
    ]:
        table = f'Team{sep}Mail\r\n"Müller{sep} West"{sep}lohn@example.test\r\n'
        add(
            name + ".csv",
            table.encode(encoding),
            f"Müller{sep} West",
            "Mail: lohn@example.test",
        )
    add("liste.xls", spreadsheet(True), "Abrechnung", "0007", IBAN, TAX_ID)
    add(
        "liste.xlsx",
        spreadsheet(False),
        "Abrechnung",
        "0007",
        IBAN,
        TAX_ID,
        "Kontakt: lohn@example.test",
        forbidden=['="lohn"'],
    )
    add("liste.ods", opendocument(True), "Abrechnung", "0007", IBAN, TAX_ID)
    add("arztbrief.odt", opendocument(False), "Arztbrief", "praxis@example.test")
    add(
        "vertrag.rtf",
        r"{\rtf1\ansi Vertrag\par \b kontakt@example.test\b0}",
        "Vertrag",
        "kontakt@example.test",
        forbidden=[r"\rtf1"],
    )
    legacy_slides(folder / "seminar.ppt")
    add("seminar.ppt", None, "folie@example.test", "notiz@example.test")
    pdf = build_pdf(["Vertrag zur Ansicht", "Kontakt: seite@example.test"])
    add("vertrag.pdf", pdf, "Vertrag zur Ansicht", "seite@example.test")
    doc = word()
    word_values = [
        "kopf@example.test",
        "fuss@example.test",
        "archiv@example.test",
        "buero@example.test",
    ]
    add("brief.docx", doc, *word_values)
    outlook(folder / "antwort.msg", doc)
    add(
        "antwort.msg",
        None,
        *word_values,
        "absender@example.test",
        "empfang@example.test",
        "text@example.test",
        "html@example.test",
        "kind@example.test",
    )
    email = message("plain@example.test", {"brief.docx": doc}, reply=True)
    mail_values = [
        "from@example.test",
        "to@example.test",
        "alternative@example.test",
        "plain@example.test",
        *word_values,
    ]
    add("antwort.eml", email, *mail_values)
    envelope = b"From service Sat Jan  1 00:00:00 2000\n"
    add(
        "eingang.mbox",
        envelope + message("anfrage@example.test", {}) + b"\n" + envelope + email,
        "anfrage@example.test",
        *mail_values,
    )
    mixed = archive(
        {
            "vertrag.pdf": pdf,
            "team.csv": b"email\nteam@example.test",
            "antwort.eml": email,
            "weiter.zip": archive({"info.txt": b"innen@example.test"}),
        }
    )
    add(
        "export.zip",
        mixed,
        "seite@example.test",
        "team@example.test",
        "innen@example.test",
        *mail_values,
    )
    write_json(root / "manifest.json", {"documents": docs})


def coverage(root: Path) -> None:
    folder = root / "coverage"
    folder.mkdir(exist_ok=True)
    statuses = {}

    def add(name, content, status, *emails, reason=None):
        (folder / name).write_bytes(content)
        statuses[name] = {"status": status, "emails": list(emails), "reason": reason}

    broken = b"%PDF-1.4 truncated"
    add(
        "partial.zip",
        archive({"broken.pdf": broken, "retained.txt": b"zip@example.test"}),
        "partly_scanned",
        "zip@example.test",
        reason="zip_entry_unreadable",
    )
    add(
        "partial.eml",
        message(
            "mail@example.test",
            {"broken.pdf": broken, "later.txt": b"later@example.test"},
        ),
        "partly_scanned",
        "mail@example.test",
        "later@example.test",
        reason="eml_attachment_unreadable",
    )
    add("broken.docx", b"Invalid document", "failed")
    add("broken.zip", b"Invalid archive", "failed")
    add("empty.txt", b"", "scanned_completely")
    image_pdf = BytesIO()
    Image.new("RGB", (32, 32), "white").save(
        image_pdf, "PDF", creationDate=gmtime(0), modDate=gmtime(0)
    )
    add("image.pdf", image_pdf.getvalue(), "no_text_found")
    msg = BytesIO()
    _build_msg(
        msg,
        subject="Anhang",
        body="msg@example.test",
        html=b"<p>Hinweis</p>",
        attachments=[
            ("broken.pdf", "broken.pdf", "PDF", broken),
            ("weiter.txt", "weiter.txt", "Text", b"weiter@example.test"),
        ],
    )
    add(
        "partial.msg",
        msg.getvalue(),
        "partly_scanned",
        "msg@example.test",
        "weiter@example.test",
        reason="msg_attachment_unreadable",
    )
    add("unbekannt.xyz", b"unknown", "unsupported_type")
    add("ausnahme.bak", b"skip@example.test", "excluded")
    add("clean.txt", b"Alles in Ordnung", "scanned_completely")
    add("final.txt", b"final@example.test", "scanned_completely", "final@example.test")
    write_json(root / "coverage.json", statuses)


def routing(root: Path) -> None:
    folder = root / "routing"
    folder.mkdir(exist_ok=True)
    for name in ("log.txt", "test.log", "README", ".env"):
        (folder / name).write_bytes(b"contact=route@example.test\n")
    (folder / "report.unknown").write_bytes(build_pdf(["pdf@example.test"]))
    Image.new("RGB", (4, 4), "white").save(folder / "sample.tif")


def reports(root: Path) -> None:
    folder = root / "reports-input"
    folder.mkdir(exist_ok=True)
    (folder / "kunde.txt").write_text(
        f"Team: team@example.test\nBüro: kontakt@example.test\nMail: kontakt@example.test\nIBAN {IBAN}\nKarte: {CARD}\n",
        encoding="utf-8",
    )
    (folder / "team.csv").write_bytes(
        b"Team;Email\nArchiv;kontakt@example.test\nPost;team@example.test\n"
    )
    (root / "whitelist.txt").write_bytes(b"team@example.test\n")
    write_json(
        root / "reports.json",
        {
            "kunde.txt": [
                ["EMAIL", "team@example.test", "MEDIUM"],
                ["EMAIL", "kontakt@example.test", "MEDIUM"],
                ["EMAIL", "kontakt@example.test", "MEDIUM"],
                ["IBAN", IBAN, "HIGH"],
                ["CREDIT_CARD", CARD, "CRITICAL"],
            ],
            "team.csv": [
                ["EMAIL", "kontakt@example.test", "MEDIUM"],
                ["EMAIL", "team@example.test", "MEDIUM"],
            ],
        },
    )


def generate(root: Path) -> None:
    root.mkdir(exist_ok=True, parents=True)
    for group in (formats, coverage, routing, reports):
        group(root)


def package(path: Path) -> None:
    with TemporaryDirectory() as temp:
        root = Path(temp)
        generate(root)
        files = {
            p.relative_to(root).as_posix(): p.read_bytes()
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }
        files["README.md"] = GUIDE.read_bytes()
        files["SHA256SUMS"] = "".join(
            f"{sha256(data).hexdigest()}  {name}\n" for name, data in files.items()
        ).encode()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(archive(files))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist/p1-coverage"))
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    generate(args.output)
    if args.archive:
        package(args.archive)
