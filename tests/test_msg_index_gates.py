"""Hardening gates for malformed but small synthetic MSG storage-index layouts.

0.60.0 scans consecutive indexes until a gap; a malformed MSG must not then
be reported complete. Separate from compatibility tests; no large fixtures.
"""

import struct

import pytest
from extract_msg import OleWriter
from extract_msg.exceptions import StandardViolationError

from pbd_toolkit.core import skip_counters
from pbd_toolkit.file_processors.msg_processor import MsgProcessor
from tests.test_file_processors_edge import (
    _msg_bin_prop,
    _msg_int_prop,
    _msg_str_prop,
    _utf16,
)

CANARY = "gap@example.invalid"


def build_index_fixture(path, kind, index, *, broken_first=False, storage_name=None):
    writer = OleWriter()
    indices = (0, index)
    recips = len(indices) if kind == "recip" else 0
    attaches = len(indices) if kind == "attach" else 0
    next_rec = index + 1 if recips else 0
    next_att = index + 1 if attaches else 0
    writer.addEntry(
        "__properties_version1.0",
        b"\0" * 8
        + struct.pack("<IIII", next_rec, next_att, recips, attaches)
        + b"\0" * 8
        + _msg_str_prop(0x0037, "index fixture"),
    )
    writer.addEntry("__substg1.0_0037001F", _utf16("index fixture"))
    writer.addEntry("__substg1.0_001A001F", _utf16("IPM.Note"))
    writer.addEntry("__nameid_version1.0", storage=True)
    for stream in ("00020102", "00030102", "00040102"):
        writer.addEntry(f"__nameid_version1.0/__substg1.0_{stream}", b"")
    for idx in indices:
        base = f"__{kind}_version1.0_#{idx:08X}"
        if idx == index and storage_name is not None:
            base = storage_name
        writer.addEntry(base, storage=True)
        address = "first@example.invalid" if idx == 0 else CANARY
        if broken_first and idx == 0:
            continue  # deliberately missing attachment properties and payload
        if kind == "recip":
            props = (
                _msg_str_prop(0x3001, "Fixture")
                + _msg_str_prop(0x39FE, address)
                + _msg_int_prop(0x0C15, 1)
                + _msg_int_prop(0x3000, idx)
            )
            writer.addEntry(f"{base}/__substg1.0_3001001F", _utf16("Fixture"))
            writer.addEntry(f"{base}/__substg1.0_39FE001F", _utf16(address))
            writer.addEntry(f"{base}/__substg1.0_3003001F", _utf16(address))
        else:
            data = f"email\n{address}\n".encode()
            name = f"attachment-{idx}.csv"
            props = (
                _msg_str_prop(0x3707, name)
                + _msg_str_prop(0x3704, name)
                + _msg_int_prop(0x3705, 1)
                + _msg_bin_prop(0x3701, data)
            )
            writer.addEntry(f"{base}/__substg1.0_3707001F", _utf16(name))
            writer.addEntry(f"{base}/__substg1.0_3704001F", _utf16(name))
            writer.addEntry(f"{base}/__substg1.0_37010102", data)
        writer.addEntry(f"{base}/__properties_version1.0", b"\0" * 8 + props)
    writer.write(str(path))
    return str(path)


@pytest.mark.parametrize("kind", ["recip", "attach"])
@pytest.mark.parametrize("index", [2, 2048])
def test_malformed_indexes_not_silently_complete(tmp_path, kind, index):
    skip_counters.drain()
    path = build_index_fixture(tmp_path / "indexes.msg", kind, index)
    try:
        try:
            text = MsgProcessor().extract_text(path)
        except Exception as exc:
            # Explicit parser rejection meets the safety contract. Unexpected
            # errors remain failures instead of being called a successful test.
            assert isinstance(exc, StandardViolationError) or isinstance(
                exc.__cause__, StandardViolationError
            )
            return
        skipped = skip_counters.drain()
        if index >= 2048:
            assert CANARY not in text, "out-of-standard storage was processed"
            assert skipped, "out-of-standard storage silently ignored"
        else:
            assert CANARY in text or skipped, "PII lost without incomplete scan"
    finally:
        skip_counters.drain()


def test_missing_first_attachment_does_not_hide_valid_sibling(tmp_path):
    skip_counters.drain()
    path = build_index_fixture(tmp_path / "broken.msg", "attach", 1, broken_first=True)
    try:
        assert CANARY in MsgProcessor().extract_text(path)
        assert skip_counters.drain()["msg_attachment_unreadable"] == 1
    finally:
        skip_counters.drain()
