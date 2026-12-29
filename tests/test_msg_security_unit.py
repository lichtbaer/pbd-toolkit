"""Network-free unit contracts; real processor, fake extract-msg objects."""

import socket
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pbd_toolkit.core import skip_counters
from pbd_toolkit.file_processors import embedded, msg_processor
from pbd_toolkit.file_processors.msg_processor import MsgProcessor


class Message(SimpleNamespace):
    closed = False

    def close(self):
        self.closed = True


def attachment(data, name="child.msg"):
    return SimpleNamespace(data=data, longFilename=name)


class TestMsgSecurityUnit(unittest.TestCase):
    def setUp(self):
        skip_counters.drain()
        self.addCleanup(skip_counters.drain)
        for obj, attr in (
            (socket.socket, "connect"),
            (socket.socket, "connect_ex"),
            (socket, "getaddrinfo"),
            (subprocess, "Popen"),
        ):
            ctx = patch.object(obj, attr, side_effect=AssertionError("unexpected I/O"))
            guard = ctx.start()
            self.addCleanup(ctx.stop)
            self.addCleanup(guard.assert_not_called)

    def extract(self, msg):
        with patch.object(
            msg_processor,
            "extract_msg",
            SimpleNamespace(Message=lambda _, **kwargs: msg),
        ):
            return MsgProcessor().extract_text("fixture.msg")

    def test_raw_html_no_render_and_keep_visible_text(self):
        msg = Message(
            htmlBody=b'<p>visible@example.invalid</p><img src="https://tracking.invalid/pixel">',
            attachments=(),
        )
        self.assertIn("visible@example.invalid", self.extract(msg))
        self.assertTrue(msg.closed)
        self.assertEqual(skip_counters.drain(), {})

    def test_tuple_headers_and_nested_attachment_collection(self):
        inner = Message(body="nested@example.invalid", attachments=())
        msg = Message(
            to=["recipient@example.invalid", None], attachments=(attachment(inner),)
        )
        result = self.extract(msg)
        self.assertIn("recipient@example.invalid", result)
        self.assertIn("nested@example.invalid", result)
        self.assertTrue(msg.closed)
        self.assertEqual(skip_counters.drain(), {})

    def test_depth_limit_is_reported_for_native_embedded_messages(self):
        child = Message(body="too-deep@example.invalid", attachments=())
        parent = Message(body="outer@example.invalid", attachments=(attachment(child),))
        with patch.object(embedded, "_MAX_DEPTH", 0):
            text = self.extract(parent)
        self.assertIn("outer@example.invalid", text)
        self.assertNotIn("too-deep@example.invalid", text)
        self.assertEqual(skip_counters.drain(), {"msg_attachment_too_deep": 1})
        self.assertTrue(parent.closed)

    def test_bad_nested_body_preserves_sibling_and_marks_partial(self):
        class Broken(Message):
            @property
            def body(self):
                raise ValueError("synthetic decoder error")

        msg = Message(
            attachments=(
                attachment(Broken(attachments=())),
                attachment(Message(body="sibling@example.invalid", attachments=())),
            )
        )
        self.assertIn("sibling@example.invalid", self.extract(msg))
        self.assertEqual(skip_counters.drain(), {"msg_body_unreadable": 1})
        self.assertTrue(msg.closed)

    def test_close_on_header_failure_preserves_body(self):
        class Broken(Message):
            @property
            def subject(self):
                raise ValueError("synthetic decoder error")

        msg = Broken(body="body@example.invalid")
        self.assertIn("body@example.invalid", self.extract(msg))
        self.assertEqual(skip_counters.drain(), {"msg_header_unreadable": 1})
        self.assertTrue(msg.closed)

    def test_root_budget_across_native_branches(self):
        leaf = Message(body="leaf@example.invalid", attachments=())
        branch = Message(attachments=(attachment(leaf),))
        root = Message(attachments=(attachment(branch), attachment(branch)))
        with patch.object(embedded, "_MAX_ROOT_ATTACHMENTS", 2):
            text = self.extract(root)
        self.assertIn("leaf@example.invalid", text)
        self.assertEqual(
            skip_counters.drain(), {"msg_attachment_root_limit_reached": 1}
        )

    def test_native_descriptor_is_not_read_at_depth_limit(self):
        class Child(Message):
            @property
            def attachments(self):
                raise AssertionError("should not materialize child attachments")

        root = Message(attachments=(attachment(Child()),))
        with patch.object(embedded, "_MAX_DEPTH", 0):
            self.extract(root)
        self.assertEqual(skip_counters.drain(), {"msg_attachment_too_deep": 1})

    def test_collection_error_preserves_body_and_records_skip(self):
        class Broken(Message):
            @property
            def attachments(self):
                raise ValueError("private-collection@example.invalid")

        root = Broken(body="body@example.invalid")
        with self.assertLogs(msg_processor.__name__, level="DEBUG") as logs:
            text = self.extract(root)
        self.assertIn("body@example.invalid", text)
        self.assertNotIn("private-collection@example.invalid", "\n".join(logs.output))
        self.assertEqual(skip_counters.drain(), {"msg_attachment_unreadable": 1})

    def test_shared_byte_budget_counts_actual_bytes(self):
        from pbd_toolkit.file_processors.embedded import Nesting

        root = Nesting()
        with patch.object(embedded, "_MAX_ROOT_ATTACHMENT_BYTES", 5):
            self.assertTrue(
                embedded.reserve_attachment_bytes(root, "msg_attachment", 3)
            )
            self.assertFalse(
                embedded.reserve_attachment_bytes(root.inner(), "msg_attachment", 3)
            )
        self.assertEqual(
            skip_counters.drain(), {"msg_attachment_root_bytes_exceeded": 1}
        )

    def test_metadata_failure_does_not_prevent_file_payload_scan(self):
        class BadMetadata:
            @property
            def longFilename(self):
                raise ValueError("synthetic metadata failure")

            data = b"synthetic"

        with patch.object(
            msg_processor, "read_embedded", return_value="payload@example.invalid"
        ):
            text = self.extract(Message(attachments=(BadMetadata(),)))
        self.assertIn("payload@example.invalid", text)
        self.assertEqual(
            skip_counters.drain(), {"msg_attachment_metadata_unreadable": 1}
        )

    def test_layout_count_and_size_gate_precede_initialization(self):
        from pbd_toolkit.file_processors.embedded import Nesting
        from pbd_toolkit.file_processors.msg_layout import MsgLayout

        one = "__attach_version1.0_#00000000"
        two = "__attach_version1.0_#00000001"
        layout = MsgLayout.from_directory(
            [(one,), (two,)], [((one, "data"), 10), ((two, "data"), 1)]
        )
        with (
            patch.object(embedded, "_MAX_ATTACHMENT_BYTES", 2),
            patch.object(embedded, "_MAX_ATTACHMENTS", 1),
        ):
            with patch.object(Message, "initAttachmentFunc", create=True) as init:
                MsgProcessor()._message_text(Message(), Nesting(), layout)
                init.assert_not_called()
        self.assertEqual(
            skip_counters.drain(),
            {
                "msg_attachment_oversized": 1,
                "msg_attachment_limit_reached": 1,
            },
        )

    def test_static_html_encoding_inline_entities_and_attributes(self):
        from pbd_toolkit.file_processors.msg_html import extract_html_text

        raw = (
            '<meta charset="windows-1252"><p>Grüße <b>email</b>&#64;example.invalid</p>'
            '<a href="mailto:contact@example.invalid" title="Fiktiv">Kontakt</a>'
        ).encode("cp1252")
        text = extract_html_text(raw)
        self.assertIn("Grüße email@example.invalid", text)
        self.assertIn("contact@example.invalid", text)
        self.assertIn("Fiktiv", text)

    def test_layout_indices_are_local_case_insensitive_and_bounded(self):
        from pbd_toolkit.file_processors.msg_layout import MsgLayout

        prefix = ("__attach_version1.0_#00000000", "__substg1.0_3701000d")
        layout = MsgLayout.from_directory(
            [
                (prefix[0].upper(),),
                (*prefix, "__attach_version1.0_#00000000"),
                (*prefix, "__attach_version1.0_#00000002"),
                (*prefix, "__attach_version1.0_#00000800"),
            ],
            [],
        )
        self.assertEqual(len(layout.indices((), "attach")), 1)
        self.assertEqual(len(layout.indices(prefix, "attach")), 2)
        self.assertEqual(skip_counters.drain(), {"msg_attachment_index_invalid": 1})
