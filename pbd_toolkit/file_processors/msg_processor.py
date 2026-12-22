"""MSG file processor using extract-msg library."""

import logging
import re
from typing import Any

from pbd_toolkit.core import skip_counters
from pbd_toolkit.file_processors.embedded import (
    Attachment,
    ContainerProcessor,
    Nesting,
    may_descend,
    read_attachments,
)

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
            msg = extract_msg.Message(file_path)
            try:
                return self._message_text(msg, nesting or Nesting())
            finally:
                msg.close()
        except (FileNotFoundError, PermissionError, ImportError):
            raise
        except Exception as e:
            # Re-raise with context
            raise Exception(f"Error processing MSG file: {str(e)}") from e

    def _message_text(self, msg: Any, nesting: Nesting) -> str:
        """Return the text of an opened message and its attachments."""
        text_parts: list[str] = []

        # Extract headers (these often contain PII)
        headers_to_extract = [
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
        ]

        for header_name in headers_to_extract:
            header_value = getattr(msg, header_name, None)
            if header_value:
                # Handle both string and list values
                if isinstance(header_value, list):
                    text_parts.extend([str(v) for v in header_value if v])
                else:
                    text_parts.append(str(header_value))

        # Extract body content
        # Try plain text first
        if hasattr(msg, "body") and msg.body:
            body_text = msg.body
            if body_text.strip():
                text_parts.append(body_text.strip())

        # Try HTML body if available
        if hasattr(msg, "htmlBody") and msg.htmlBody:
            # extract-msg returns the HTML body as raw bytes.
            raw_html_body = msg.htmlBody
            html_body = (
                raw_html_body.decode("utf-8", errors="replace")
                if isinstance(raw_html_body, bytes)
                else str(raw_html_body)
            )
            # Extract text from HTML (remove tags)
            text = self._extract_text_from_html(html_body)
            if text.strip():
                text_parts.append(text.strip())

        # Extract attachment metadata (filenames may contain PII)
        if hasattr(msg, "attachments") and msg.attachments:
            for attachment in msg.attachments:
                # Extract attachment filename
                if hasattr(attachment, "longFilename") and attachment.longFilename:
                    text_parts.append(attachment.longFilename)
                elif hasattr(attachment, "shortFilename") and attachment.shortFilename:
                    text_parts.append(attachment.shortFilename)

                # Extract attachment display name if available
                if hasattr(attachment, "displayName") and attachment.displayName:
                    text_parts.append(attachment.displayName)

            text_parts.extend(self._attachment_texts(msg.attachments, nesting))

        # Extract other properties that might contain PII
        # Email addresses from various properties
        email_properties = [
            "senderEmail",
            "senderEmailAddress",
            "senderName",
            "receivedRepresentingEmail",
            "receivedRepresentingEmailAddress",
            "sentRepresentingEmail",
            "sentRepresentingEmailAddress",
        ]

        for prop_name in email_properties:
            prop_value = getattr(msg, prop_name, None)
            if prop_value:
                text_parts.append(str(prop_value))

        return " ".join(text_parts)

    def _attachment_texts(self, attachments: list[Any], nesting: Nesting) -> list[str]:
        """Return the text of files and messages attached to a message."""
        texts: list[str] = []
        files: list[Attachment] = []
        for attachment in attachments:
            data = getattr(attachment, "data", None)
            if hasattr(data, "attachments"):
                # An attached Outlook item, already opened by extract-msg.
                if may_descend(nesting, "msg_attachment"):
                    try:
                        texts.append(self._message_text(data, nesting.inner()))
                    except Exception as exc:
                        _logger.debug("Skipping unreadable attached message: %s", exc)
                        skip_counters.record_skip("msg_attachment_unreadable")
                continue
            name = getattr(attachment, "longFilename", None) or getattr(
                attachment, "shortFilename", None
            )
            files.append(
                Attachment(
                    data if isinstance(data, bytes) else None,
                    name,
                    getattr(attachment, "mimetype", None) or "",
                )
            )
        return texts + read_attachments(files, "msg_attachment", nesting)

    def _extract_text_from_html(self, html_content: str) -> str:
        """Extract plain text from HTML content.

        Removes HTML tags and extracts text content.
        Uses simple regex approach for basic HTML tag removal.

        Args:
            html_content: HTML content as string

        Returns:
            Plain text extracted from HTML
        """
        if not html_content:
            return ""

        # Remove HTML tags
        text = re.sub(r"<[^>]+>", " ", html_content)

        # Decode HTML entities (basic ones)
        html_entities = {
            "&nbsp;": " ",
            "&amp;": "&",
            "&lt;": "<",
            "&gt;": ">",
            "&quot;": '"',
            "&apos;": "'",
        }
        for entity, char in html_entities.items():
            text = text.replace(entity, char)

        # Clean up whitespace
        text = " ".join(text.split())

        return text

    @staticmethod
    def can_process(extension: str) -> bool:  # type: ignore[override]  # registry inspects arity; see base_processor.can_process
        """Check if this processor can handle MSG files."""
        return extension.lower() == ".msg"
