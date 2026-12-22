"""Attachments of all mail formats are read by the processor for their type."""

import io
import mailbox
import struct
from email.message import EmailMessage

import pytest

from pbd_toolkit.core import skip_counters
from pbd_toolkit.file_processors import embedded
from pbd_toolkit.file_processors.eml_processor import EmlProcessor
from pbd_toolkit.file_processors.mbox_processor import MboxProcessor
from pbd_toolkit.file_processors.msg_processor import MsgProcessor
from tests.test_file_processors_edge import (
    _build_msg,
    _msg_int_prop,
    _msg_str_prop,
    _utf16,
)

IBAN = "DE89370400440532013000"


@pytest.fixture(autouse=True)
def _drained():
    skip_counters.drain()


def _docx(text):
    docx = pytest.importorskip("docx")
    document = docx.Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _mail(**attachment):
    message = EmailMessage()
    message["From"] = "Jörg Müller <joerg@example.com>"
    message["Subject"] = "Größe"
    message.set_content("Hallo")
    if attachment:
        message.add_attachment(
            attachment["data"],
            maintype="application",
            subtype=attachment.get("subtype", "octet-stream"),
            filename=attachment.get("filename"),
        )
    return message


def _read(tmp_path, kind, message, data, filename):
    """Store the attachment in a mail of the given format and return the text."""
    if kind == "msg":
        path = _build_msg(
            tmp_path / "a.msg",
            subject="s",
            body="b",
            attachments=[(filename, filename, filename, data)],
        )
        return MsgProcessor().extract_text(path)
    if kind == "eml":
        (tmp_path / "a.eml").write_bytes(message.as_bytes())
        return EmlProcessor().extract_text(str(tmp_path / "a.eml"))
    box = mailbox.mbox(tmp_path / "a.mbox")
    box.add(message)
    box.close()
    return "\n".join(MboxProcessor().extract_text(str(tmp_path / "a.mbox")))


@pytest.mark.parametrize("kind", ["eml", "mbox", "msg"])
def test_document_is_read(tmp_path, kind):
    data = _docx(f"Konto {IBAN}")
    message = _mail(data=data, filename="Verträge Müller.docx")
    text = _read(tmp_path, kind, message, data, "Verträge Müller.docx")
    assert IBAN in text
    assert "Verträge Müller.docx" in text
    assert skip_counters.drain() == {}


@pytest.mark.parametrize("kind", ["eml", "mbox", "msg"])
def test_attached_mail_with_attachment_is_read(tmp_path, kind):
    data = _mail(data=_docx(f"Konto {IBAN}"), filename="a.docx").as_bytes()
    message = _mail(data=data, filename="weiter.eml")
    text = _read(tmp_path, kind, message, data, "weiter.eml")
    assert IBAN in text
    assert "joerg@example.com" in text
    assert skip_counters.drain() == {}


@pytest.mark.parametrize("kind", ["eml", "mbox", "msg"])
def test_unread_attachments_are_recorded(tmp_path, kind, monkeypatch):
    for name, data, reason in (
        ("a.xyz", b"\x01\x02", "unsupported"),
        ("a.png", b"\x89PNG", "unsupported"),
        ("a.docx", b"broken", "unreadable"),
    ):
        _read(tmp_path, kind, _mail(data=data, filename=name), data, name)
        (tmp_path / f"a.{kind}").unlink()
        assert skip_counters.drain() == {f"{kind}_attachment_{reason}": 1}
    monkeypatch.setattr(embedded, "_MAX_ATTACHMENT_BYTES", 1)
    _read(tmp_path, kind, _mail(data=b"12", filename="a.csv"), b"12", "a.csv")
    assert skip_counters.drain() == {f"{kind}_attachment_oversized": 1}


@pytest.mark.parametrize("kind", ["eml", "mbox"])
def test_attachment_without_name_is_read_by_type(tmp_path, kind):
    message = _mail()
    message.add_attachment(
        f"BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:{IBAN}\nEND:VEVENT\nEND:VCALENDAR",
        subtype="calendar",
        disposition="inline",
    )
    assert IBAN in _read(tmp_path, kind, message, b"", "")
    assert skip_counters.drain() == {}


@pytest.mark.parametrize("kind", ["eml", "mbox"])
def test_signature_is_not_missing_content(tmp_path, kind):
    message = _mail(data=b"\x30\x80", subtype="pkcs7-signature", filename="smime.p7s")
    _read(tmp_path, kind, message, b"", "")
    assert skip_counters.drain() == {}


def test_delivery_status_shows_the_recipient(tmp_path):
    raw = (
        b"From: a@example.com\nContent-Type: multipart/report; boundary=b\n\n"
        b"--b\nContent-Type: message/delivery-status\n\n"
        b"Reporting-MTA: dns; mx.example.com\n\n"
        b"Final-Recipient: rfc822; opfer@example.com\n\n--b--\n"
    )
    (tmp_path / "a.eml").write_bytes(raw)
    assert "opfer@example.com" in EmlProcessor().extract_text(str(tmp_path / "a.eml"))
    assert skip_counters.drain() == {}


def test_mbox_decodes_headers_and_unknown_charsets(tmp_path):
    raw = (
        b"From a@example.com Mon Jan 01 00:00:00 2024\n"
        b"From: =?utf-8?q?J=C3=B6rg_M=C3=BCller?= <joerg@example.com>\n"
        b"Content-Type: multipart/mixed; boundary=b\n\n"
        b"--b\nContent-Type: text/plain; charset=x-unknown\n\n" + IBAN.encode()
    )
    (tmp_path / "a.mbox").write_bytes(raw + b"\n--b--\n")
    (text,) = MboxProcessor().extract_text(str(tmp_path / "a.mbox"))
    assert "Jörg Müller" in text and IBAN in text


def test_unparseable_mbox_message_is_read_as_raw_text(tmp_path, monkeypatch):
    def fail(*args):
        raise ValueError("defect")

    monkeypatch.setattr(MboxProcessor, "_process_message", fail)
    (tmp_path / "a.mbox").write_text(f"From a\nSubject: s\n\n{IBAN}\n")
    assert IBAN in "".join(MboxProcessor().extract_text(str(tmp_path / "a.mbox")))
    assert skip_counters.drain() == {"mbox_message_unparseable": 1}


def _msg_with_embedded_msg(path, body):
    """Write an MSG file whose only attachment is another Outlook message."""
    from extract_msg import OleWriter

    writer = OleWriter()
    counts = struct.pack("<IIII", 0, 1, 0, 1)
    props = b"\0" * 8 + counts + b"\0" * 8 + _msg_str_prop(0x0037, "outer")
    writer.addEntry("__properties_version1.0", props)
    writer.addEntry("__substg1.0_0037001F", _utf16("outer"))
    writer.addEntry("__substg1.0_001A001F", _utf16("IPM.Note"))
    writer.addEntry("__nameid_version1.0", storage=True)
    for stream in ("00020102", "00030102", "00040102"):
        writer.addEntry(f"__nameid_version1.0/__substg1.0_{stream}", b"")
    base = "__attach_version1.0_#00000000"
    writer.addEntry(base, storage=True)
    method = _msg_int_prop(0x3705, 5)  # afEmbeddedMessage
    writer.addEntry(f"{base}/__properties_version1.0", b"\0" * 8 + method)
    inner = f"{base}/__substg1.0_3701000D"
    writer.addEntry(inner, storage=True)
    props = b"\0" * 24 + _msg_str_prop(0x1000, body)
    writer.addEntry(f"{inner}/__properties_version1.0", props)
    writer.addEntry(f"{inner}/__substg1.0_1000001F", _utf16(body))
    writer.addEntry(f"{inner}/__substg1.0_001A001F", _utf16("IPM.Note"))
    writer.write(str(path))


def test_outlook_message_in_outlook_message(tmp_path, monkeypatch):
    path = tmp_path / "a.msg"
    _msg_with_embedded_msg(path, f"Konto {IBAN}")
    assert IBAN in MsgProcessor().extract_text(str(path))
    assert skip_counters.drain() == {}

    monkeypatch.setattr(embedded, "_MAX_DEPTH", 0)
    assert IBAN not in MsgProcessor().extract_text(str(path))
    assert skip_counters.drain() == {"msg_attachment_too_deep": 1}


def test_no_temporary_files_remain(tmp_path, monkeypatch):
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    for name in ("a.csv", "a.docx", "a.xyz"):
        _read(tmp_path, "eml", _mail(data=b"x", filename=name), b"x", name)
    assert list(temp.iterdir()) == []
