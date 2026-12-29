"""MSG file processor using extract-msg library."""

import logging
from inspect import getattr_static
from typing import Any

from pbd_toolkit.core import skip_counters
from pbd_toolkit.file_processors.embedded import (
    ContainerProcessor,
    Nesting,
    may_descend,
    read_embedded,
    reserve_attachment,
    reserve_attachment_bytes,
)
from pbd_toolkit.file_processors.msg_html import extract_html_text
from pbd_toolkit.file_processors.msg_layout import MsgLayout

try:
    import extract_msg
except Exception:  # pragma: no cover - optional dependency
    extract_msg = None  # type: ignore[assignment]


_logger = logging.getLogger(__name__)


class MsgProcessor(ContainerProcessor):
    """Processor for MSG (Microsoft Outlook Message) files.

    Extracts text from MSG files using the extract-msg library.
    Extracts headers (From, To, Subject, etc.), body content (both plain text and HTML),
    and the names and content of attachments for PII detection.
    """

    def extract_text(self, file_path: str, *, nesting: Nesting | None = None) -> str:
        """Extract text from an MSG file.

        Extracts:
        - Email headers (From, To, Cc, Bcc, Subject, etc.)
        - Body content (plain text and HTML)
        - Attachment filenames and content, including attached messages

        Args:
            file_path: Path to the MSG file
            nesting: Set if the file is embedded in another one

        Returns:
            Extracted text content from headers, body, and attachments

        Raises:
            ImportError: If extract-msg is not installed
            PermissionError: If file cannot be accessed
            FileNotFoundError: If file does not exist
            Exception: For other MSG processing errors
        """
        if extract_msg is None:
            raise ImportError(
                "extract-msg is required for MSG processing. "
                "Install it with: pip install extract-msg"
            )
        # Support tests that mock the module symbol with a callable that raises
        if callable(extract_msg):  # pragma: no cover
            try:
                extract_msg()
            except ImportError as e:
                raise ImportError(
                    "extract-msg is required for MSG processing. "
                    "Install it with: pip install extract-msg"
                ) from e

        try:
            # Opening with delayAttachments avoids materializing an entire tree
            # before our processor has enforced its own resource limits.
            msg = extract_msg.Message(file_path, delayAttachments=True)
            try:
                layout = (
                    MsgLayout.from_file(file_path)
                    if isinstance(msg, getattr(extract_msg, "MSGFile", ()))
                    else None
                )
                return self._message_text(msg, nesting or Nesting(), layout)
            finally:
                msg.close()
        except (FileNotFoundError, PermissionError, ImportError):
            raise
        except Exception as exc:
            # Keep raw exception text out of operational diagnostics.
            raise Exception("Error processing MSG file") from exc

    def _message_text(
        self,
        msg: Any,
        nesting: Nesting,
        layout: MsgLayout | None = None,
        prefix: tuple[str, ...] = (),
    ) -> str:
        """Return text; a skipped field/attachment always affects coverage."""
        parts: list[str] = []
        if layout is not None:
            layout.indices(prefix, "recip")

        # Header accessors can trigger recipient decoding. Isolate each accessor
        # rather than discarding good body text if a recipient is malformed.
        for field in (
            "from",
            "to",
            "cc",
            "bcc",
            "replyTo",
            "subject",
            "returnPath",
            "sender",
            "receivedRepresentingName",
            "displayTo",
            "displayCc",
            "displayBcc",
            "senderEmail",
            "senderEmailAddress",
            "senderName",
            "receivedRepresentingEmail",
            "receivedRepresentingEmailAddress",
            "sentRepresentingEmail",
            "sentRepresentingEmailAddress",
        ):
            try:
                value = getattr(msg, field, None)
                if value:
                    if isinstance(value, (list, tuple)):
                        parts.extend(str(v) for v in value if v)
                    else:
                        parts.append(str(value))
            except Exception as exc:
                _logger.debug("Unreadable MSG header (%s)", type(exc).__name__)
                skip_counters.record_skip("msg_header_unreadable")

        for field in ("body", "htmlBody"):
            try:
                value = getattr(msg, field, None)
                if value:
                    text = (
                        extract_html_text(value) if field == "htmlBody" else str(value)
                    )
                    if text.strip():
                        parts.append(text.strip())
            except Exception as exc:
                _logger.debug("Unreadable MSG body (%s)", type(exc).__name__)
                skip_counters.record_skip("msg_body_unreadable")

        parts.extend(self._attachment_texts(msg, nesting, layout, prefix))
        return " ".join(parts)

    def _attachment_texts(
        self,
        msg: Any,
        nesting: Nesting,
        layout: MsgLayout | None,
        prefix: tuple[str, ...],
    ) -> list[str]:
        """Read one attachment at a time, before data access enforce budgets."""
        texts: list[str] = []
        label = "msg_attachment"
        # For real OLE2 messages enumerate raw storage names rather than asking
        # extract-msg to eagerly materialize a possibly truncated collection.
        # Its public initAttachmentFunc initializes just one chosen storage.
        try:
            entries = (
                layout.indices(prefix, "attach")
                if layout is not None
                else getattr(msg, "attachments", ()) or ()
            )
        except Exception as exc:
            _logger.debug(
                "Unreadable MSG attachment collection (%s)", type(exc).__name__
            )
            skip_counters.record_skip(f"{label}_unreadable")
            return texts

        for position, entry in enumerate(entries, start=1):
            if not reserve_attachment(nesting, label, position):
                break
            if not may_descend(nesting, label):
                break
            declared = 0
            if layout is not None:
                declared = layout.attachment_size(prefix, entry)
                if not reserve_attachment_bytes(nesting, label, declared):
                    continue
            try:
                attachment = (
                    msg.initAttachmentFunc(msg, entry) if layout is not None else entry
                )
                name = None
                try:
                    name = getattr(attachment, "longFilename", None) or getattr(
                        attachment, "shortFilename", None
                    )
                    if name:
                        texts.append(str(name))
                    display_name = getattr(attachment, "displayName", None)
                    if display_name:
                        texts.append(str(display_name))
                except Exception as exc:
                    _logger.debug(
                        "Unreadable MSG attachment metadata (%s)", type(exc).__name__
                    )
                    skip_counters.record_skip(f"{label}_metadata_unreadable")
                data = getattr(attachment, "data", None)
                # getattr_static avoids triggering the child's lazy attachments
                # descriptor just to determine whether it is a nested message.
                is_embedded_msg = (
                    data is not None
                    and getattr_static(data, "attachments", None) is not None
                )
                if is_embedded_msg:
                    try:
                        child_prefix = (
                            layout.child_prefix(prefix, entry) if layout else ()
                        )
                        texts.append(
                            self._message_text(
                                data, nesting.inner(), layout, child_prefix
                            )
                        )
                    finally:
                        close = getattr(data, "close", None)
                        if callable(close):
                            close()
                    continue
                if not isinstance(data, bytes):
                    skip_counters.record_skip(f"{label}_unreadable")
                    continue
                if not reserve_attachment_bytes(
                    nesting, label, len(data), charged=declared
                ):
                    continue
                text = read_embedded(
                    data,
                    name,
                    getattr(attachment, "mimetype", None) or "",
                    label,
                    nesting,
                )
                if text and text.strip():
                    texts.append(f"[Attachment: {name or 'unnamed'}]\n{text}")
            except Exception as exc:
                _logger.debug(
                    "Skipping unreadable MSG attachment (%s)", type(exc).__name__
                )
                skip_counters.record_skip(f"{label}_unreadable")
        return texts

    def _extract_text_from_html(self, html_content: str) -> str:
        """Compatibility entry point for static HTML text extraction."""
        return extract_html_text(html_content)

    @staticmethod
    def can_process(extension: str) -> bool:  # type: ignore[override]  # registry inspects arity; see base_processor.can_process
        """Check if this processor can handle MSG files."""
        return extension.lower() == ".msg"
