"""SQLite database processor for extracting text from database files."""

import logging
import sqlite3
from collections.abc import Iterator

from core import skip_counters
from file_processors.base_processor import BaseFileProcessor

_logger = logging.getLogger(__name__)


class SqliteProcessor(BaseFileProcessor):
    """Processor for SQLite database files.

    Extracts text content from all tables in the database.
    Handles text columns and optionally BLOB fields.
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
            cursor = conn.cursor()

            try:
                # Get all table names
                cursor.execute(
                    """
                    SELECT name FROM sqlite_master
                    WHERE type='table' AND name NOT LIKE 'sqlite_%'
                """
                )
                tables = cursor.fetchall()

                for (table_name,) in tables:
                    try:
                        # Validate table name to prevent SQL injection
                        # Table names from sqlite_master should be safe, but validate anyway
                        if not table_name or not isinstance(table_name, str):
                            continue
                        # Ensure table name contains only safe characters (alphanumeric, underscore)
                        if not all(c.isalnum() or c == "_" for c in table_name):
                            skip_counters.record_skip("sqlite_table_name_unsupported")
                            continue

                        # Get column names for this table
                        # PRAGMA doesn't support parameters, but table_name is validated above
                        cursor.execute(f'PRAGMA table_info("{table_name}")')
                        columns = cursor.fetchall()

                        # Build SELECT query for text columns
                        text_columns = []
                        for col in columns:
                            col_name = col[1]
                            # Validate column name
                            if not col_name or not isinstance(col_name, str):
                                continue
                            if not all(c.isalnum() or c == "_" for c in col_name):
                                skip_counters.record_skip(
                                    "sqlite_column_name_unsupported"
                                )
                                continue
                            col_type = col[2].upper() if col[2] else ""
                            # Include TEXT, VARCHAR, CHAR, BLOB columns and columns
                            # with no declared type (SQLite allows untyped columns).
                            # Note: the empty string check must test col_type itself,
                            # not use "" as a substring pattern – every string contains
                            # "" as a substring, which would inadvertently match all
                            # column types including INTEGER, REAL, etc.
                            if not col_type or any(
                                t in col_type
                                for t in ["TEXT", "VARCHAR", "CHAR", "BLOB"]
                            ):
                                text_columns.append(col_name)

                        if not text_columns:
                            continue

                        # Select all text columns
                        # Note: SQLite doesn't support parameterized table/column names,
                        # but table_name and column names are validated above (alphanumeric/underscore only)
                        columns_str = ", ".join(f'"{col}"' for col in text_columns)
                        cursor.execute(f'SELECT {columns_str} FROM "{table_name}"')  # nosec B608

                        rows = cursor.fetchall()
                        for row in rows:
                            row_text_parts = []
                            for i, value in enumerate(row):
                                if value is not None:
                                    # Try to decode if bytes (BLOB)
                                    if isinstance(value, bytes):
                                        try:
                                            value = value.decode("utf-8")
                                        except UnicodeDecodeError:
                                            try:
                                                value = value.decode("latin-1")
                                            except UnicodeDecodeError:
                                                # Skip binary BLOBs
                                                col_name = (
                                                    text_columns[i]
                                                    if i < len(text_columns)
                                                    else "?"
                                                )
                                                _logger.debug(
                                                    "Skipping undecodable BLOB in %s.%s",
                                                    table_name,
                                                    col_name,
                                                )
                                                skip_counters.record_skip(
                                                    "sqlite_blob_undecodable"
                                                )
                                                continue
                                    row_text_parts.append(str(value))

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
