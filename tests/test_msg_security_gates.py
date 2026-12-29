"""Regression contracts for the MSG privacy and completeness fixes."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pbd_toolkit.core import skip_counters
from pbd_toolkit.file_processors import embedded, msg_processor
from pbd_toolkit.file_processors.msg_processor import MsgProcessor
from tests.test_msg_security_unit import Message, attachment


class TestMsgSecurityGates(unittest.TestCase):
    def setUp(self):
        skip_counters.drain()
        self.addCleanup(skip_counters.drain)

    def extract(self, msg):
        with patch.object(
            msg_processor,
            "extract_msg",
            SimpleNamespace(Message=lambda _, **kwargs: msg),
        ):
            return MsgProcessor().extract_text("fixture.msg")

    def test_numeric_entities_preserve_visible_email(self):
        result = self.extract(Message(htmlBody=b"<p>email&#64;example.invalid</p>"))
        self.assertIn("email@example.invalid", result)

    def test_native_embedded_objects_share_attachment_limit(self):
        children = tuple(
            attachment(
                Message(body=f"child-{i}@example.invalid", attachments=()), f"{i}.msg"
            )
            for i in range(3)
        )
        with patch.object(embedded, "_MAX_ATTACHMENTS", 2):
            text = self.extract(Message(attachments=children))
        self.assertIn("child-0@example.invalid", text)
        self.assertIn("child-1@example.invalid", text)
        self.assertNotIn("child-2@example.invalid", text)
        self.assertEqual(skip_counters.drain(), {"msg_attachment_limit_reached": 1})

    def test_lazy_data_error_preserves_sibling(self):
        class BrokenAttachment:
            longFilename = "broken.msg"

            @property
            def data(self):
                raise ValueError("synthetic decoder error")

        msg = Message(
            attachments=(
                BrokenAttachment(),
                attachment(Message(body="sibling@example.invalid", attachments=())),
            )
        )
        self.assertIn("sibling@example.invalid", self.extract(msg))
        self.assertEqual(skip_counters.drain(), {"msg_attachment_unreadable": 1})
        self.assertTrue(msg.closed)

    def test_debug_diagnostics_do_not_repeat_pii_in_exception(self):
        class Broken(Message):
            @property
            def body(self):
                raise ValueError("synthetic private-canary@example.invalid")

        msg = Message(attachments=(attachment(Broken(attachments=())),))
        with self.assertLogs(msg_processor.__name__, level="DEBUG") as logs:
            self.extract(msg)
        self.assertNotIn("private-canary@example.invalid", "\n".join(logs.output))
        self.assertEqual(skip_counters.drain(), {"msg_body_unreadable": 1})

    def test_oversized_attachment_warning_does_not_repeat_filename(self):
        name = "private-filename@example.invalid.csv"
        msg = Message(attachments=(attachment(b"12", name),))
        with patch.object(embedded, "_MAX_ATTACHMENT_BYTES", 1):
            with self.assertLogs(embedded.__name__, level="WARNING") as logs:
                self.extract(msg)
        self.assertNotIn(name, "\n".join(logs.output))
        self.assertEqual(skip_counters.drain(), {"msg_attachment_oversized": 1})
