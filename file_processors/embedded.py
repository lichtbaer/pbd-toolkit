"""Read files that are stored inside other files, such as mail attachments.

An embedded file goes to the same processor as a file on disk. Everything that cannot be
read is recorded in ``skip_counters``, so that the containing file does not count as
completely scanned.
"""

from __future__ import annotations

import logging
import os
import tempfile
from abc import abstractmethod
from collections.abc import Iterable, Iterator
from typing import NamedTuple

from core import skip_counters
from file_processors.base_processor import BaseFileProcessor
from file_processors.image_processor import ImageProcessor

_logger = logging.getLogger(__name__)

# Limits against decompression bombs and messages that contain themselves.
_MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024  # 50 MB per attachment
_MAX_ATTACHMENTS = 50  # per message
_MAX_DEPTH = 3  # attachment of an attachment of an attachment


class ContainerProcessor(BaseFileProcessor):
    """Base class for formats that contain other files."""

    @abstractmethod
    def extract_text(self, file_path: str, *, depth: int = 0) -> str | Iterator[str]:
        """Extract the text of the file and of the files in it.

        Args:
            file_path: Path of the container
            depth: How many containers surround this one
        """


class Attachment(NamedTuple):
    """An attached file. ``payload`` is None if its content is not available."""

    payload: bytes | None
    filename: str | None
    content_type: str = ""


def may_descend(depth: int, label: str) -> bool:
    """Return whether containers at *depth* may be opened; record a skip if not."""
    if depth < _MAX_DEPTH:
        return True
    skip_counters.record_skip(f"{label}_too_deep")
    return False


def read_attachments(
    attachments: Iterable[Attachment], label: str, depth: int
) -> list[str]:
    """Return the text of each attachment of one message.

    Args:
        attachments: The attachments of the message
        label: Start of the reasons in ``skip_counters``, e.g. ``eml_attachment``
        depth: How many containers surround the message
    """
    parts: list[str] = []
    for count, (payload, filename, content_type) in enumerate(attachments, start=1):
        if count > _MAX_ATTACHMENTS:
            _logger.warning("Too many attachments; stopping at %d", _MAX_ATTACHMENTS)
            skip_counters.record_skip(f"{label}_limit_reached")
            break
        if payload is None:
            skip_counters.record_skip(f"{label}_unreadable")
            continue
        if len(payload) > _MAX_ATTACHMENT_BYTES:
            _logger.warning(
                "Skipping oversized email attachment (%d MB): %s",
                len(payload) // (1024 * 1024),
                filename or "<unnamed>",
            )
            skip_counters.record_skip(f"{label}_oversized")
            continue
        text = read_embedded(payload, filename, content_type, label, depth)
        if text.strip():
            parts.append(f"[Attachment: {filename or 'unnamed'}]\n{text}")
    return parts


def read_embedded(
    payload: bytes, filename: str | None, content_type: str, label: str, depth: int
) -> str:
    """Return the text of one embedded file, or "" if it cannot be read.

    Args:
        payload: Content of the file
        filename: Name of the file; only its extension is used
        content_type: MIME type, for files without a known extension
        label: Start of the reasons in ``skip_counters``
        depth: How many containers surround the one that holds the file
    """
    if not may_descend(depth, label):
        return ""

    # Lazy import: the registry imports the processors, which import this module.
    from file_processors.registry import FileProcessorRegistry

    extension = os.path.splitext(filename)[1].lower() if filename else ""
    tmp_path = None
    try:
        # Processors expect a path. The file is created with mode 0600.
        with tempfile.NamedTemporaryFile(
            suffix=extension or ".bin", delete=False
        ) as tmp:
            tmp_path = tmp.name
            tmp.write(payload)

        # The declared type is often generic or wrong, so the extension comes first.
        processor = FileProcessorRegistry.get_processor(
            extension, tmp_path
        ) or FileProcessorRegistry.get_processor(extension, tmp_path, content_type)
        if processor is None or isinstance(processor, ImageProcessor):
            skip_counters.record_skip(f"{label}_unsupported")
            return ""

        if isinstance(processor, ContainerProcessor):
            result = processor.extract_text(tmp_path, depth=depth + 1)
        else:
            result = processor.extract_text(tmp_path)
        return result if isinstance(result, str) else "\n".join(result)
    except Exception as exc:
        _logger.debug("Skipping unreadable embedded file %s: %s", filename, exc)
        skip_counters.record_skip(f"{label}_unreadable")
        return ""
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError as exc:
                _logger.debug("Failed to remove temp file %s: %s", tmp_path, exc)
