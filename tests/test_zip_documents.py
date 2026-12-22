"""Documents in ZIP archives are read by the processor for their type."""

import zipfile

import pytest

from pbd_toolkit.core import skip_counters
from pbd_toolkit.file_processors import embedded
from pbd_toolkit.file_processors.eml_processor import EmlProcessor
from pbd_toolkit.file_processors.zip_processor import ZipProcessor
from tests.test_mail_attachments import IBAN, _docx, _mail


def _read(tmp_path, name, data):
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(name, data)
    skip_counters.drain()
    return "".join(ZipProcessor().extract_text(str(path)))


def test_document_and_mail_are_read(tmp_path):
    document = _docx(f"Konto {IBAN}")
    for name, data in (
        ("Verträge/a.docx", document),
        ("a.eml", _mail(data=document, filename="a.docx").as_bytes()),
        ("a.rtf", r"{\rtf1 Konto DE89{}3704{}0044{}0532{}0130{}00}"),
    ):
        text = _read(tmp_path, name, data)
        assert IBAN in text
        assert f"[File in ZIP: {name}]" in text
        assert skip_counters.drain() == {}


def test_archive_in_a_mail_is_read(tmp_path):
    _read(tmp_path, "a.docx", _docx(f"Konto {IBAN}"))
    mail = _mail(data=(tmp_path / "a.zip").read_bytes(), filename="a.zip")
    (tmp_path / "a.eml").write_bytes(mail.as_bytes())
    assert IBAN in EmlProcessor().extract_text(str(tmp_path / "a.eml"))
    assert skip_counters.drain() == {}


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "cp1252"])
def test_text_is_decoded(tmp_path, encoding):
    assert "Jörg Müller" in _read(tmp_path, "a.log", "Jörg Müller".encode(encoding))
    assert skip_counters.drain() == {}


def test_unsupported_file_is_recorded_and_searched_for_strings(tmp_path):
    assert IBAN in _read(tmp_path, "a.doc", b"\xd0\xcf\0" + IBAN.encode())
    assert skip_counters.drain() == {"zip_entry_unsupported": 1}


def test_depth_limit_covers_all_containers(tmp_path, monkeypatch):
    monkeypatch.setattr(embedded, "_MAX_DEPTH", 1)
    mail = _mail(data=_docx(f"Konto {IBAN}"), filename="a.docx")
    assert IBAN not in _read(tmp_path, "a.eml", mail.as_bytes())
    assert skip_counters.drain() == {"eml_attachment_too_deep": 1}
