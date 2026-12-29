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
from dataclasses import dataclass, field
from typing import NamedTuple

from pbd_toolkit.core import skip_counters
from pbd_toolkit.file_processors.base_processor import BaseFileProcessor
from pbd_toolkit.file_processors.image_processor import ImageProcessor

_logger = logging.getLogger(__name__)

# Limits against decompression bombs and messages that contain themselves.
_MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024  # 50 MB per attachment
_MAX_ATTACHMENTS = 50  # per message
_MAX_DEPTH = 3  # attachment of an attachment of an attachment
_MAX_ROOT_ATTACHMENTS = 200
_MAX_ROOT_ATTACHMENT_BYTES = 256 * 1024 * 1024


@dataclass
class UnpackedBytes:
    """How much data the archives in one file have produced so far."""

    total: int = 0


@dataclass
class MailBudget:
    """Shared across one message tree, including mixed mail/archive containers."""

    attachments: int = 0
    bytes: int = 0


@dataclass(frozen=True)
class Nesting:
    """Position of a container inside other containers."""

    depth: int = 0
    # Shared by all levels: with a limit per archive, archives in archives could still
    # unpack to almost any size.
    unpacked: UnpackedBytes = field(default_factory=UnpackedBytes)
    mail: MailBudget = field(default_factory=MailBudget)

    def inner(self) -> Nesting:
        """Return the position of a container inside this one."""
        return Nesting(self.depth + 1, self.unpacked, self.mail)


class ContainerProcessor(BaseFileProcessor):
    """Base class for formats that contain other files."""

    @abstractmethod
    def extract_text(
        self, file_path: str, *, nesting: Nesting | None = None
    ) -> str | Iterator[str]:
        """Extract the text of the file and of the files in it.

        Args:
            file_path: Path of the container
            nesting: Set if the container is itself embedded in another one
        """


class Attachment(NamedTuple):
    """An attached file. ``payload`` is None if its content is not available."""

    payload: bytes | None
    filename: str | None
    content_type: str = ""


def may_descend(nesting: Nesting, label: str) -> bool:
    """Return whether files in this container may be read; record a skip if not."""
    if nesting.depth < _MAX_DEPTH:
        return True
    skip_counters.record_skip(f"{label}_too_deep")
    return False


def reserve_attachment(nesting: Nesting, label: str, position: int) -> bool:
    """Check count limits before accessing attachment data."""
    if position > _MAX_ATTACHMENTS:
        _logger.warning("Too many attachments; stopping at %d", _MAX_ATTACHMENTS)
        skip_counters.record_skip(f"{label}_limit_reached")
        return False
    if nesting.mail.attachments >= _MAX_ROOT_ATTACHMENTS:
        _logger.warning("Root attachment count limit reached")
        skip_counters.record_skip(f"{label}_root_limit_reached")
        return False
    nesting.mail.attachments += 1
    return True


def reserve_attachment_bytes(
    nesting: Nesting, label: str, size: int, *, charged: int = 0
) -> bool:
    """Charge declared/actual bytes conservatively before further processing."""
    if size > _MAX_ATTACHMENT_BYTES:
        _logger.warning(
            "Skipping oversized email attachment (%d MB)", size // (1024 * 1024)
        )
        skip_counters.record_skip(f"{label}_oversized")
        return False
    additional = max(0, size - charged)
    if nesting.mail.bytes + additional > _MAX_ROOT_ATTACHMENT_BYTES:
        _logger.warning("Root attachment byte limit reached")
        skip_counters.record_skip(f"{label}_root_bytes_exceeded")
        return False
    nesting.mail.bytes += additional
    return True


def read_attachments(
    attachments: Iterable[Attachment], label: str, nesting: Nesting
) -> list[str]:
    """Read attached files, enforcing shared limits and recording omissions."""
    parts: list[str] = []
    for count, (payload, filename, content_type) in enumerate(attachments, start=1):
        if not reserve_attachment(nesting, label, count):
            break
        if payload is None:
            skip_counters.record_skip(f"{label}_unreadable")
            continue
        if not reserve_attachment_bytes(nesting, label, len(payload)):
            continue
        text = read_embedded(payload, filename, content_type, label, nesting)
        if text and text.strip():
            parts.append(f"[Attachment: {filename or 'unnamed'}]\n{text}")
    return parts


def read_embedded(
    payload: bytes,
    filename: str | None,
    content_type: str,
    label: str,
    nesting: Nesting,
) -> str | None:
    """Return the text of one embedded file, or None if it cannot be read.

    Args:
        payload: Content of the file
        filename: Name of the file; only its extension is used
        content_type: MIME type, for files without a known extension
        label: Start of the reasons in ``skip_counters``
        nesting: Position of the container that holds the file
    """
    if not may_descend(nesting, label):
        return None

    # Lazy import: the registry imports the processors, which import this module.
    from pbd_toolkit.file_processors.registry import FileProcessorRegistry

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
            return None

        if isinstance(processor, ContainerProcessor):
            result = processor.extract_text(tmp_path, nesting=nesting.inner())
        else:
            result = processor.extract_text(tmp_path)
        return result if isinstance(result, str) else "\n".join(result)
    except Exception as exc:
        _logger.debug("Skipping unreadable embedded file (%s)", type(exc).__name__)
        skip_counters.record_skip(f"{label}_unreadable")
        return None
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError as exc:
                _logger.debug("Failed to remove temp file (%s)", type(exc).__name__)
                skip_counters.record_skip(f"{label}_cleanup_failed")
