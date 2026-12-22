"""ZIP archive processor for extracting and scanning contents."""

import logging
import os
import zipfile
from collections.abc import Iterator

from core import skip_counters
from file_processors.base_processor import BaseFileProcessor, decode_with_fallback

_logger = logging.getLogger(__name__)

# Maximum total uncompressed bytes to read from a single ZIP archive.
# This guards against ZIP bomb attacks (e.g. 42.zip) where a tiny
# compressed file expands to gigabytes of data.
_MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024  # 512 MB

# Maximum uncompressed size for a single file inside the archive.
_MAX_SINGLE_FILE_BYTES = 100 * 1024 * 1024  # 100 MB

# Maximum compression ratio (uncompressed / compressed) before treating the
# entry as a potential ZIP bomb.  Legitimate text files rarely exceed 20:1.
_MAX_COMPRESSION_RATIO = 100

# Chunk size for the bounded read below.
_READ_CHUNK = 1024 * 1024


def _read_bounded(stream, limit: int) -> bytes | None:
    """Read at most *limit* bytes from *stream*; return ``None`` if it has more.

    The declared ``ZipInfo.file_size`` comes from the archive itself and is
    therefore attacker-controlled.  CPython's ``zipfile`` does stop at the
    declared size and raises on a CRC mismatch, but that is an implementation
    detail we do not want the memory bound to depend on: this helper enforces
    the limit on the bytes actually produced, independent of any header field.
    """
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = stream.read(min(_READ_CHUNK, limit + 1 - total))
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _is_binary(content: bytes) -> bool:
    """Return True for content that needs a reader of its own (PDF, Office, image, …)."""
    return b"\0" in content or content.startswith(b"%PDF-")


class ZipProcessor(BaseFileProcessor):
    """Processor for ZIP archive files.

    Extracts the text of every decodable entry.  Entry names are only used as
    labels in the yielded text, never as filesystem paths, so ``../`` names
    cannot escape anywhere.  Nested archives are not recursed into: an inner
    ZIP is binary and is skipped like any other undecodable entry.
    Password-protected entries are skipped with a warning.
    """

    def extract_text(self, file_path: str) -> Iterator[str]:
        """Extract text from all files in ZIP archive.

        Args:
            file_path: Path to the ZIP file

        Yields:
            Text content from each file in the archive

        Raises:
            zipfile.BadZipFile: If file is not a valid ZIP
            PermissionError: If file cannot be accessed
            FileNotFoundError: If file does not exist
        """
        try:
            with zipfile.ZipFile(file_path, "r") as zip_ref:
                # Get list of files in archive
                file_list = zip_ref.namelist()

                total_uncompressed = 0

                for filename in file_list:
                    # Skip directories
                    if filename.endswith("/"):
                        continue

                    # Skip hidden files and system files
                    basename = os.path.basename(filename)
                    if basename.startswith("."):
                        if basename != ".DS_Store" and not basename.startswith("._"):
                            skip_counters.record_skip("zip_entry_hidden")
                        continue

                    # Guard against ZIP bombs: check declared uncompressed size
                    # before reading. ZipInfo.file_size is the uncompressed size.
                    try:
                        info = zip_ref.getinfo(filename)
                    except KeyError:
                        continue

                    if info.file_size > _MAX_SINGLE_FILE_BYTES:
                        _logger.warning(
                            "Skipping oversized file in ZIP (%d MB > %d MB limit): %s/%s",
                            info.file_size // (1024 * 1024),
                            _MAX_SINGLE_FILE_BYTES // (1024 * 1024),
                            file_path,
                            filename,
                        )
                        skip_counters.record_skip("zip_entry_too_large")
                        continue

                    # Detect ZIP bombs via suspicious compression ratio.
                    if (
                        info.compress_size > 0
                        and info.file_size / info.compress_size > _MAX_COMPRESSION_RATIO
                    ):
                        _logger.warning(
                            "Skipping suspicious compression ratio in ZIP (%.0f:1): %s/%s",
                            info.file_size / info.compress_size,
                            file_path,
                            filename,
                        )
                        skip_counters.record_skip("zip_entry_suspicious_ratio")
                        continue

                    # Cheap pre-check on the declared size; the authoritative
                    # accounting below uses the bytes actually read.
                    if total_uncompressed + info.file_size > _MAX_UNCOMPRESSED_BYTES:
                        _logger.warning(
                            "ZIP archive total uncompressed size exceeds %d MB limit, stopping: %s",
                            _MAX_UNCOMPRESSED_BYTES // (1024 * 1024),
                            file_path,
                        )
                        skip_counters.record_skip("zip_size_limit_reached")
                        break

                    try:
                        # Extract file content
                        with zip_ref.open(filename) as file_in_zip:
                            # Try to read as text
                            try:
                                remaining_budget = min(
                                    _MAX_SINGLE_FILE_BYTES,
                                    _MAX_UNCOMPRESSED_BYTES - total_uncompressed,
                                )
                                content = _read_bounded(file_in_zip, remaining_budget)
                                if content is None:
                                    _logger.warning(
                                        "Skipping ZIP entry whose actual size exceeds "
                                        "the declared size / read budget: %s/%s",
                                        file_path,
                                        filename,
                                    )
                                    skip_counters.record_skip("zip_entry_too_large")
                                    # Anything over budget counts against the
                                    # archive total so a series of liars cannot
                                    # keep the loop busy.
                                    total_uncompressed += remaining_budget
                                    if total_uncompressed >= _MAX_UNCOMPRESSED_BYTES:
                                        break
                                    continue
                                total_uncompressed += len(content)
                                if _is_binary(content):
                                    # Decoded below like text, which finds little.
                                    skip_counters.record_skip("zip_entry_binary")
                                try:
                                    text = decode_with_fallback(content)
                                except UnicodeDecodeError:
                                    _logger.debug(
                                        "Skipping binary/undecodable file in ZIP: %s/%s",
                                        file_path,
                                        filename,
                                    )
                                    skip_counters.record_skip("zip_entry_unreadable")
                                    continue

                                # Yield text with filename context
                                yield f"[File in ZIP: {filename}]\n{text}\n"
                            except Exception as exc:
                                # Skip files that can't be read
                                _logger.debug(
                                    "Skipping file in ZIP due to error: %s/%s: %s",
                                    file_path,
                                    filename,
                                    exc,
                                )
                                skip_counters.record_skip("zip_entry_unreadable")
                                continue
                    except zipfile.BadZipFile:
                        # Skip corrupted files in archive
                        skip_counters.record_skip("zip_entry_unreadable")
                        continue
                    except RuntimeError:
                        # Password-protected file
                        _logger.warning(
                            "Skipping password-protected file in ZIP: %s/%s",
                            file_path,
                            filename,
                        )
                        skip_counters.record_skip("zip_entry_encrypted")
                        continue
                    except Exception as exc:
                        # Other errors, skip this file
                        _logger.debug(
                            "Skipping file in ZIP due to error: %s/%s: %s",
                            file_path,
                            filename,
                            exc,
                        )
                        skip_counters.record_skip("zip_entry_unreadable")
                        continue
        except zipfile.BadZipFile:
            raise
        except Exception:
            # Re-raise as ProcessingError would be caught by caller
            raise

    @staticmethod
    def can_process(extension: str, file_path: str = "", mime_type: str = "") -> bool:
        """Check if this processor can handle the file.

        Args:
            extension: File extension
            file_path: Full path to the file
            mime_type: Detected MIME type

        Returns:
            True if file is a ZIP archive, False otherwise
        """
        if extension.lower() == ".zip":
            return True

        if mime_type:
            return mime_type in ["application/zip", "application/x-zip-compressed"]

        return False
