"""SQLite database processor for extracting text from database files."""

import logging
import sqlite3
from collections.abc import Iterator

from pbd_toolkit.core import skip_counters
from pbd_toolkit.file_processors.base_processor import (
    BaseFileProcessor,
    decode_with_fallback,
)

_logger = logging.getLogger(__name__)


class SqliteProcessor(BaseFileProcessor):
    """Processor for SQLite database files.

    Extracts text content from all tables in the database.
    Reads text values and BLOBs from columns of any name and declared type.
    """

    def extract_text(self, file_path: str) -> Iterator[str]:
        """Extract text from SQLite database.

        Args:
            file_path: Path to the SQLite database file

        Yields:
            Text content from database tables

        Raises:
            sqlite3.Error: If database cannot be accessed
            PermissionError: If file cannot be accessed
            FileNotFoundError: If file does not exist
        """
        try:
            conn = sqlite3.connect(file_path)
            # Older programs also store text in other encodings than UTF-8.
            conn.text_factory = decode_with_fallback
            cursor = conn.cursor()

            try:
                # Get all table names
                cursor.execute(
                    """
                    SELECT name FROM sqlite_master
                    WHERE type='table' AND name NOT LIKE 'sqlite!_%' ESCAPE '!'
                """
                )
                tables = cursor.fetchall()

                for (table_name,) in tables:
                    try:
                        # Quoted, so any name is safe. All columns are read, because
                        # SQLite stores text in columns of any declared type.
                        quoted_name = table_name.replace('"', '""')
                        cursor.execute(f'SELECT * FROM "{quoted_name}"')  # nosec B608
                        column_names = [column[0] for column in cursor.description]

                        for row in cursor:
                            row_text_parts = []
                            for i, value in enumerate(row):
                                # Numbers are left out: without context, they would
                                # mostly cause false findings.
                                if isinstance(value, (str, bytes)):
                                    # Try to decode if bytes (BLOB)
                                    if isinstance(value, bytes):
                                        try:
                                            value = value.decode("utf-8")
                                        except UnicodeDecodeError:
                                            try:
                                                value = value.decode("latin-1")
                                            except UnicodeDecodeError:
                                                # Skip binary BLOBs
                                                _logger.debug(
                                                    "Skipping undecodable BLOB in %s.%s",
                                                    table_name,
                                                    column_names[i],
                                                )
                                                skip_counters.record_skip(
                                                    "sqlite_blob_undecodable"
                                                )
                                                continue
                                    row_text_parts.append(value)

                            if row_text_parts:
                                yield (
                                    f"[Table: {table_name}]\n"
                                    + " | ".join(row_text_parts)
                                    + "\n"
                                )
                    except sqlite3.Error as e:
                        # Skip tables that can't be read
                        _logger.debug(
                            "SQLite error reading table %s: %s", table_name, e
                        )
                        skip_counters.record_skip("sqlite_table_read_error")
                        continue
                    except (UnicodeDecodeError, ValueError) as e:
                        # Skip tables with encoding or value errors
                        _logger.debug("Error processing table %s: %s", table_name, e)
                        skip_counters.record_skip("sqlite_table_processing_error")
                        continue
            finally:
                conn.close()
        except sqlite3.Error:
            raise
        except (PermissionError, FileNotFoundError):
            raise

    @staticmethod
    def can_process(extension: str, file_path: str = "", mime_type: str = "") -> bool:
        """Check if this processor can handle the file.

        Args:
            extension: File extension
            file_path: Full path to the file
            mime_type: Detected MIME type

        Returns:
            True if file is a SQLite database, False otherwise
        """
        if extension.lower() in [".sqlite", ".sqlite3", ".db"]:
            return True

        if mime_type:
            return mime_type in [
                "application/x-sqlite3",
                "application/vnd.sqlite3",
                "application/x-sqlite",
            ]

        # Check file header if file_path is provided
        if file_path:
            try:
                with open(file_path, "rb") as f:
                    header = f.read(16)
                    # SQLite files start with "SQLite format 3"
                    if header.startswith(b"SQLite format 3"):
                        return True
            except (OSError, ValueError) as e:
                _logger.debug("Could not read file header for %s: %s", file_path, e)
                pass

        return False
