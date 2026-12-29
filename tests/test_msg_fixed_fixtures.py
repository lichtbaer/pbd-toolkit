"""Identical real OLE2 bytes, exact regex findings and explicit coverage outcomes."""

import os
from importlib.metadata import version
from pathlib import Path

import pytest
from extract_msg.exceptions import StandardViolationError

from pbd_toolkit.core import skip_counters
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.file_processors.msg_processor import MsgProcessor
from tests.test_file_processors_edge import _build_msg
from tests.test_mail_attachments import _msg_with_embedded_msg
from tests.test_msg_index_gates import build_index_fixture


def build_corpus(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    _build_msg(
        directory / "headers.msg",
        subject="Synthetic PII",
        body="plain@example.invalid",
        sender_name="Fictional Person",
        sender_email="sender@example.invalid",
        recipients=[
            ("Fixture", "recipient@example.invalid", 1),
            ("Fixture", "cc@example.invalid", 2),
            ("Fixture", "bcc@example.invalid", 3),
        ],
        html=b"<p>html<b>email</b>&#64;example.invalid</p>",
        attachments=[
            ("test.csv", "test.csv", "Test", b"email\nfile@example.invalid\n")
        ],
    )
    native = directory / "native.msg"
    _msg_with_embedded_msg(native, "child@example.invalid")
    _build_msg(
        directory / "by-value.msg",
        subject="Outer",
        body="outer@example.invalid",
        attachments=[("nested.msg", "nested.msg", "Nested", native.read_bytes())],
    )
    _build_msg(
        directory / "plain-only.msg",
        subject="Fixture",
        body="plainonly@example.invalid",
    )
    _build_msg(
        directory / "html-only.msg",
        subject="Fixture",
        body="",
        html=(
            '<meta charset="windows-1252"><p>Grüße html<b>only</b>&#64;example.invalid</p>'
            '<a href="mailto:contact@example.invalid">Kontakt</a>'
        ).encode("cp1252"),
    )
    for kind in ("attach", "recip"):
        for index in (1, 2, 2047, 2048):
            build_index_fixture(directory / f"{kind}-{index}.msg", kind, index)
        build_index_fixture(
            directory / f"{kind}-malformed.msg",
            kind,
            2,
            storage_name=f"__{kind}_version1.0_#NOTHEX00",
        )
    build_index_fixture(directory / "broken-first.msg", "attach", 1, broken_first=True)


@pytest.fixture
def corpus(tmp_path):
    fixed = os.environ.get("PBD_MSG_FIXTURES_DIR")
    if fixed:
        return Path(fixed)
    build_corpus(tmp_path)
    return tmp_path


def exact_findings(text):
    config = Config()
    config._load_regex_pattern()
    config.use_regex = True
    results = RegexEngine(config).detect(text)
    assert all(text[r.offset : r.offset + len(r.text)] == r.text for r in results)
    return {(r.entity_type, r.text) for r in results}


def expected_emails(*markers):
    return {("REGEX_EMAIL", f"{marker}@example.invalid") for marker in markers}


@pytest.mark.parametrize(
    ("name", "markers"),
    [
        (
            "headers.msg",
            ("plain", "sender", "recipient", "cc", "bcc", "htmlemail", "file"),
        ),
        ("native.msg", ("child",)),
        ("by-value.msg", ("outer", "child")),
        ("plain-only.msg", ("plainonly",)),
        ("html-only.msg", ("htmlonly", "contact")),
        ("attach-1.msg", ("first", "gap")),
        ("recip-1.msg", ("first", "gap")),
    ],
)
def test_fixed_valid_corpus(corpus, name, markers):
    text = MsgProcessor().extract_text(str(corpus / name))
    assert exact_findings(text) == expected_emails(*markers)
    assert skip_counters.drain() == {}
    if name == "html-only.msg":
        assert "Grüße htmlonly@example.invalid" in text


@pytest.mark.parametrize("kind", ["attach", "recip"])
@pytest.mark.parametrize("index", [2, 2047, 2048, "malformed"])
def test_fixed_malformed_corpus(corpus, kind, index):
    try:
        text = MsgProcessor().extract_text(str(corpus / f"{kind}-{index}.msg"))
    except Exception as exc:
        # New parsers can reject the out-of-standard recipient before any
        # content is extracted. It is an explicit FAILED outcome, not COMPLETE.
        assert kind == "recip" and index == 2048
        assert isinstance(exc, StandardViolationError) or isinstance(
            exc.__cause__, StandardViolationError
        )
        return
    reason = "attachment" if kind == "attach" else "recipient"
    assert skip_counters.drain() == {f"msg_{reason}_index_invalid": 1}
    # 0.60 switched recipients to a consecutive-index iterator. Older readers
    # recover sparse recipients; current readers must flag the missing content.
    legacy_recipients = kind == "recip" and version("extract-msg") in {
        "0.58.3",
        "0.59.0",
    }
    recovered_gap = (isinstance(index, int) and index < 2048) or legacy_recipients
    if kind == "recip" and not legacy_recipients:
        recovered_gap = False
    if index == "malformed":
        recovered_gap = legacy_recipients
    markers = ("first", "gap") if recovered_gap else ("first",)
    assert exact_findings(text) == expected_emails(*markers)


def test_fixed_broken_first_attachment_keeps_sibling(corpus):
    text = MsgProcessor().extract_text(str(corpus / "broken-first.msg"))
    assert exact_findings(text) == expected_emails("gap")
    assert skip_counters.drain() == {"msg_attachment_unreadable": 1}
