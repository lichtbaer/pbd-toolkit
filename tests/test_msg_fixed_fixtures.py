"""Cross-version tests: generate a corpus once, then read the identical bytes."""

import os
from pathlib import Path

import pytest

from pbd_toolkit.core import skip_counters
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
        recipients=[("Fixture", "recipient@example.invalid", 1)],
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
    build_index_fixture(directory / "gap.msg", "attach", 2)


@pytest.fixture
def corpus(tmp_path):
    fixed = os.environ.get("PBD_MSG_FIXTURES_DIR")
    if fixed:
        return Path(fixed)
    build_corpus(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    ("name", "markers", "partial"),
    [
        (
            "headers.msg",
            ("plain", "sender", "recipient", "htmlemail", "file"),
            False,
        ),
        ("native.msg", ("child",), False),
        ("by-value.msg", ("outer", "child"), False),
        ("gap.msg", ("first", "gap"), True),
    ],
)
def test_fixed_corpus(corpus, name, markers, partial):
    skip_counters.drain()
    try:
        text = MsgProcessor().extract_text(str(corpus / name))
        assert all(f"{marker}@example.invalid" in text for marker in markers)
        reasons = skip_counters.drain()
        if partial:
            assert reasons == {"msg_attachment_index_invalid": 1}
        else:
            assert reasons == {}
    finally:
        skip_counters.drain()
