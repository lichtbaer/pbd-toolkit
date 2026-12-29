"""Shared synthetic Outlook MSG writer. Uses no external message templates."""

import struct


def _utf16(text: str) -> bytes:
    return text.encode("utf-16-le")


def _msg_prop(tag: int, ptype: int, value: bytes, flags: int = 6) -> bytes:
    """One 16-byte fixed-length entry of an MSG ``__properties_version1.0`` stream."""
    return struct.pack("<HHI", ptype, tag, flags) + value


def _msg_str_prop(tag: int, text: str) -> bytes:
    return _msg_prop(tag, 0x001F, struct.pack("<II", len(_utf16(text)) + 2, 0))


def _msg_bin_prop(tag: int, data: bytes) -> bytes:
    return _msg_prop(tag, 0x0102, struct.pack("<II", len(data), 0))


def _msg_int_prop(tag: int, value: int) -> bytes:
    return _msg_prop(tag, 0x0003, struct.pack("<II", value, 0))


def _build_msg(
    path,
    *,
    subject: str,
    body: str,
    sender_name: str | None = None,
    sender_email: str | None = None,
    html: bytes | None = None,
    recipients: list[tuple[str, str, int]] | None = None,
    attachments: list[tuple[str, str, str, bytes]] | None = None,
) -> str:
    """Write a genuine OLE2 ``.msg`` file with ``extract_msg.OleWriter``.

    ``recipients`` entries are ``(display_name, smtp_address, recipient_type)`` with
    type 1 = To, 2 = Cc, 3 = Bcc.  ``attachments`` entries are
    ``(long_filename, short_filename, display_name, data)``.
    """
    from extract_msg import OleWriter

    recipients = recipients or []
    attachments = attachments or []
    writer = OleWriter()

    header = (
        b"\x00" * 8
        + struct.pack(
            "<IIII",
            len(recipients),
            len(attachments),
            len(recipients),
            len(attachments),
        )
        + b"\x00" * 8
    )
    props = header + _msg_str_prop(0x0037, subject) + _msg_str_prop(0x1000, body)
    writer.addEntry("__substg1.0_0037001F", _utf16(subject))
    writer.addEntry("__substg1.0_1000001F", _utf16(body))
    if sender_name is not None:
        props += _msg_str_prop(0x0C1A, sender_name)
        writer.addEntry("__substg1.0_0C1A001F", _utf16(sender_name))
    if sender_email is not None:
        props += _msg_str_prop(0x5D01, sender_email)
        writer.addEntry("__substg1.0_5D01001F", _utf16(sender_email))
    if html is not None:
        props += _msg_bin_prop(0x1013, html)
        writer.addEntry("__substg1.0_10130102", html)
    writer.addEntry("__properties_version1.0", props)

    # Named-property streams must exist (even empty) for attachments to load.
    writer.addEntry("__nameid_version1.0", storage=True)
    for stream_id in ("00020102", "00030102", "00040102"):
        writer.addEntry(f"__nameid_version1.0/__substg1.0_{stream_id}", b"")

    for idx, (name, address, rtype) in enumerate(recipients):
        base = f"__recip_version1.0_#{idx:08X}"
        writer.addEntry(base, storage=True)
        rprops = (
            b"\x00" * 8
            + _msg_str_prop(0x3001, name)
            + _msg_str_prop(0x39FE, address)
            + _msg_int_prop(0x0C15, rtype)
            + _msg_int_prop(0x3000, idx)
        )
        writer.addEntry(f"{base}/__properties_version1.0", rprops)
        writer.addEntry(f"{base}/__substg1.0_3001001F", _utf16(name))
        writer.addEntry(f"{base}/__substg1.0_39FE001F", _utf16(address))
        writer.addEntry(f"{base}/__substg1.0_3003001F", _utf16(address))

    for idx, (long_name, short_name, display_name, data) in enumerate(attachments):
        base = f"__attach_version1.0_#{idx:08X}"
        writer.addEntry(base, storage=True)
        aprops = (
            b"\x00" * 8
            + _msg_str_prop(0x3707, long_name)
            + _msg_str_prop(0x3704, short_name)
            + _msg_str_prop(0x3001, display_name)
            + _msg_bin_prop(0x3701, data)
            + _msg_int_prop(0x3705, 1)
        )
        writer.addEntry(f"{base}/__properties_version1.0", aprops)
        writer.addEntry(f"{base}/__substg1.0_3707001F", _utf16(long_name))
        writer.addEntry(f"{base}/__substg1.0_3704001F", _utf16(short_name))
        writer.addEntry(f"{base}/__substg1.0_3001001F", _utf16(display_name))
        writer.addEntry(f"{base}/__substg1.0_37010102", data)

    writer.write(path if hasattr(path, "write") else str(path))
    return str(path)
