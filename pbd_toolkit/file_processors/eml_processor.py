"""EML file processor using Python's built-in email module."""

import email
import logging
from collections.abc import Iterator
from email.header import decode_header, make_header
from email.message import Message
from email.policy import default

from pbd_toolkit.file_processors.embedded import (
    Attachment,
    ContainerProcessor,
    Nesting,
    read_attachments,
)

_logger = logging.getLogger(__name__)

_PII_HEADERS = (
    "From",
    "To",
    "Cc",
    "Bcc",
    "Reply-To",
    "Subject",
    "Return-Path",
    "Sender",
    "Received",
)

# Parts that only sign the message and hold no content of their own.
_SIGNATURE_TYPES = (
    "application/pgp-signature",
    "application/pkcs7-signature",
    "application/x-pkcs7-signature",
)


def header_text(msg: Message, name: str) -> str:
    """Return a header with encoded words decoded, or "" if it is missing."""
    try:
        return str(msg.get(name) or "")
    except Exception as exc:
        # The parser of the standard library fails on some malformed headers.
        _logger.debug("Using undecoded %s header: %s", name, exc)
        values = [v for key, v in msg.raw_items() if key.lower() == name.lower()]
        return str(values[0]) if values else ""


def _filename(part: Message) -> str | None:
    name = part.get_filename()
    if name and "=?" in name:
        # Not allowed there by the standard, but common.
        try:
            return str(make_header(decode_header(name)))
        except Exception as exc:
            _logger.debug("Using undecoded attachment name: %s", exc)
    return name


def _nested_headers(part: Message) -> str:
    """Return the headers inside a ``message/*`` part.

    These are the headers of a forwarded message, or the addresses in a delivery status,
    which consists of headers only.
    """
    forwarded = part.get_content_type() == "message/rfc822"
    return "\n".join(
        f"{name}: {header_text(inner, name)}"
        for inner in part.get_payload()
        if isinstance(inner, Message)
        for name in (_PII_HEADERS if forwarded else dict.fromkeys(inner.keys()))
        if name in inner
    )


def iter_attachments(msg: Message) -> Iterator[Attachment]:
    """Yield everything in *msg* that ``extract_body_text`` does not cover.

    That includes parts without a file name, such as invitations.
    """
    for part in msg.walk():
        content_type = part.get_content_type()
        if (
            part.is_multipart()
            or content_type in ("text/plain", "text/html")
            or content_type in _SIGNATURE_TYPES
        ):
            continue
        payload = part.get_payload(decode=True)
        yield Attachment(
            payload if isinstance(payload, bytes) else None,
            _filename(part),
            content_type,
        )


class EmlProcessor(ContainerProcessor):
    """Processor for EML (Email Message) files.

    Extracts text from EML files using Python's built-in email module.
    Extracts headers (From, To, Subject, etc.), body content (plain text and HTML),
    and recursively extracts text from attachments by routing each attachment back
    through the file-processor registry (so a PDF or spreadsheet attached to an email
    is scanned for PII just like a standalone file).
    """

    def extract_text(self, file_path: str, *, nesting: Nesting | None = None) -> str:
        """Extract text from an EML file.

        Args:
            file_path: Path to the EML file
            nesting: Set if the file is embedded in another one

        Returns:
            Extracted text content from headers, body and attachments

        Raises:
            email.errors.MessageError: If file is not a valid email message
            UnicodeDecodeError: If file encoding cannot be decoded
            PermissionError: If file cannot be accessed
            FileNotFoundError: If file does not exist
            Exception: For other EML processing errors
        """
        text_parts: list[str] = []

        try:
            with open(file_path, "rb") as eml_file:
                msg = email.message_from_bytes(eml_file.read(), policy=default)

            # Extract headers (these often contain PII)
            for name in _PII_HEADERS:
                value = header_text(msg, name)
                if value:
                    text_parts.append(value)

            # Extract body content
            body_text = self.extract_body_text(msg)
            if body_text:
                text_parts.append(body_text)

            # Recursively extract text from attachments
            text_parts.extend(
                read_attachments(
                    iter_attachments(msg), "eml_attachment", nesting or Nesting()
                )
            )

        except FileNotFoundError:
            raise
        except PermissionError:
            raise
        except Exception as e:
            # Re-raise with context
            raise Exception(f"Error processing EML file: {str(e)}") from e

        return " ".join(text_parts)

    def extract_body_text(self, msg: Message) -> str:
        """Extract text from email body, handling multipart messages.

        Args:
            msg: Email message object

        Returns:
            Extracted text from body
        """
        text_parts: list[str] = []

        if msg.is_multipart():
            # Handle multipart messages (may contain both plain text and HTML)
            for part in msg.walk():
                content_type = part.get_content_type()

                if part.is_multipart():
                    if part.get_content_maintype() == "message":
                        text_parts.append(_nested_headers(part))

                elif content_type == "text/plain":
                    payload = part.get_payload(decode=True)
                    if isinstance(payload, bytes):
                        try:
                            # Try to decode with charset from part
                            charset = part.get_content_charset() or "utf-8"
                            text = payload.decode(charset, errors="replace")
                            text_parts.append(text)
                        except (UnicodeDecodeError, LookupError):
                            # Fallback to utf-8 with error replacement
                            text = payload.decode("utf-8", errors="replace")
                            text_parts.append(text)

                elif content_type == "text/html":
                    # Extract text from HTML (simple approach - just get the text)
                    payload = part.get_payload(decode=True)
                    if isinstance(payload, bytes):
                        try:
                            charset = part.get_content_charset() or "utf-8"
                            html_content = payload.decode(charset, errors="replace")
                        except (UnicodeDecodeError, LookupError) as exc:
                            # Unknown/unsupported charset name: fall back to utf-8
                            # rather than silently dropping the whole HTML body,
                            # matching the text/plain branch above.
                            _logger.debug(
                                "Falling back to utf-8 for text/html part (charset=%r): %s",
                                charset,
                                exc,
                            )
                            html_content = payload.decode("utf-8", errors="replace")
                        # Simple HTML tag removal (basic approach)
                        # For better results, could use BeautifulSoup, but keeping it simple
                        import re

                        # Remove HTML tags
                        text = re.sub(r"<[^>]+>", " ", html_content)
                        # Clean up whitespace
                        text = " ".join(text.split())
                        if text.strip():
                            text_parts.append(text)
        else:
            # Single part message
            payload = msg.get_payload(decode=True)
            if isinstance(payload, bytes):
                try:
                    charset = msg.get_content_charset() or "utf-8"
                    text = payload.decode(charset, errors="replace")
                    text_parts.append(text)
                except (UnicodeDecodeError, LookupError):
                    text = payload.decode("utf-8", errors="replace")
                    text_parts.append(text)

        return " ".join(text_parts)

    @staticmethod
    def can_process(extension: str) -> bool:  # type: ignore[override]  # registry inspects arity; see base_processor.can_process
        """Check if this processor can handle EML files."""
        return extension.lower() == ".eml"
