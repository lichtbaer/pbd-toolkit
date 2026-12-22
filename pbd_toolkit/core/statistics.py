"""Statistics tracking for PII analysis."""

import datetime
from dataclasses import dataclass, field


@dataclass
class NerStats:
    """Statistics for NER processing."""

    total_chunks_processed: int = 0
    total_entities_found: int = 0
    total_processing_time: float = 0.0
    entities_by_type: dict[str, int] = field(default_factory=dict)
    errors: int = 0


@dataclass
class EngineUsage:
    """Time and errors of one detection engine."""

    seconds: float = 0.0
    errors: int = 0


@dataclass
class Statistics:
    """Central statistics tracking for PII analysis.

    This class tracks:
    - File scanning statistics
    - Processing statistics
    - NER statistics
    - Performance metrics
    - Timing information
    """

    # File statistics
    total_files_found: int = 0
    files_processed: int = 0
    # Part of files_processed: skipped by --incremental, no finding last time.
    files_unchanged: int = 0
    extension_counts: dict[str, int] = field(default_factory=dict)

    # Processing statistics
    matches_found: int = 0
    total_errors: int = 0
    errors_by_type: dict[str, int] = field(default_factory=dict)
    # Per-engine match counts (engine_name -> number of matches found)
    matches_by_engine: dict[str, int] = field(default_factory=dict)
    # Detection time and errors per engine; contains every engine that ran
    engine_usage: dict[str, EngineUsage] = field(default_factory=dict)
    # Content skipped without failing the whole file/scan (e.g. an undecodable
    # BLOB, an unparseable email attachment, an LLM response that didn't match
    # the expected schema) — reason -> number of skipped records.
    skipped_content: dict[str, int] = field(default_factory=dict)

    # NER statistics
    ner_stats: NerStats = field(default_factory=NerStats)

    # Timing
    start_time: datetime.datetime | None = None
    end_time: datetime.datetime | None = None

    def start(self) -> None:
        """Start timing."""
        self.start_time = datetime.datetime.now()

    def stop(self) -> None:
        """Stop timing."""
        self.end_time = datetime.datetime.now()

    @property
    def duration(self) -> datetime.timedelta:
        """Get duration of analysis.

        Returns:
            Duration as timedelta, or zero if not started/stopped
        """
        if self.start_time and self.end_time:
            return self.end_time - self.start_time
        return datetime.timedelta(0)

    @property
    def duration_seconds(self) -> float:
        """Get duration in seconds.

        Returns:
            Duration in seconds, or 0.0 if not started/stopped
        """
        return max(self.duration.total_seconds(), 0.001)  # Avoid division by zero

    @property
    def files_per_second(self) -> float:
        """Calculate files processed per second.

        Returns:
            Throughput in files per second, or 0.0 if no files processed
        """
        if self.files_processed == 0 or self.duration_seconds == 0:
            return 0.0
        return round(self.files_processed / self.duration_seconds, 2)

    @property
    def avg_ner_time_per_chunk(self) -> float:
        """Calculate average NER processing time per chunk.

        Returns:
            Average time in seconds, or 0.0 if no chunks processed
        """
        if self.ner_stats.total_chunks_processed == 0:
            return 0.0
        return (
            self.ner_stats.total_processing_time / self.ner_stats.total_chunks_processed
        )

    def add_file_found(self, extension: str) -> None:
        """Record that a file was found.

        Args:
            extension: File extension (e.g., '.pdf', '.txt')
        """
        self.total_files_found += 1
        self.extension_counts[extension] = self.extension_counts.get(extension, 0) + 1

    def add_file_processed(self) -> None:
        """Record that a file was processed."""
        self.files_processed += 1

    def add_match(self, engine: str | None = None) -> None:
        """Record that a PII match was found.

        Args:
            engine: Optional name of the engine that found the match.
        """
        self.matches_found += 1
        if engine:
            self.matches_by_engine[engine] = self.matches_by_engine.get(engine, 0) + 1

    def add_engine_usage(
        self, engine: str, seconds: float = 0.0, errors: int = 0
    ) -> None:
        """Add detection time and errors of one engine.

        Args:
            engine: Name of the engine.
            seconds: Time spent in the engine.
            errors: Number of failed calls.
        """
        usage = self.engine_usage.setdefault(engine, EngineUsage())
        usage.seconds += seconds
        usage.errors += errors

    def add_error(self, error_type: str) -> None:
        """Record an error.

        Args:
            error_type: Type/category of error
        """
        self.total_errors += 1
        self.errors_by_type[error_type] = self.errors_by_type.get(error_type, 0) + 1

    def add_skip(self, reason: str, count: int = 1) -> None:
        """Record that *count* records/entries were skipped during extraction.

        Unlike :meth:`add_error`, this is for content silently dropped while the
        containing file/scan otherwise succeeds (e.g. one undecodable BLOB out of
        many rows) — visibility into recall loss that wouldn't otherwise surface.

        Args:
            reason: Short, stable category for the skip (e.g. ``"sqlite_blob_undecodable"``).
            count: Number of skipped records to add (default 1).
        """
        self.skipped_content[reason] = self.skipped_content.get(reason, 0) + count

    def update_from_scan_result(
        self,
        total_files: int,
        files_processed: int,
        extension_counts: dict[str, int],
        errors: dict[str, list[str]],
    ) -> None:
        """Update statistics from scan result.

        Args:
            total_files: Total number of files found
            files_processed: Number of files processed
            extension_counts: Dictionary mapping extensions to counts
            errors: Dictionary mapping error types to file lists
        """
        self.total_files_found = total_files
        self.files_processed = files_processed
        self.extension_counts = extension_counts.copy()

        # Count errors (count files, not error types)
        for error_type, file_list in errors.items():
            self.errors_by_type[error_type] = len(file_list)
            self.total_errors += len(file_list)

    def get_summary_dict(self) -> dict:
        """Get summary as dictionary for output.

        Returns:
            Dictionary with all statistics
        """
        return {
            "files_scanned": self.total_files_found,
            "files_analyzed": self.files_processed,
            "files_unchanged": self.files_unchanged,
            "matches_found": self.matches_found,
            "matches_by_engine": dict(
                sorted(
                    self.matches_by_engine.items(),
                    key=lambda item: item[1],
                    reverse=True,
                )
            )
            if self.matches_by_engine
            else None,
            "errors": self.total_errors,
            "skipped_content": dict(
                sorted(
                    self.skipped_content.items(),
                    key=lambda item: item[1],
                    reverse=True,
                )
            )
            if self.skipped_content
            else None,
            "throughput_files_per_sec": self.files_per_second,
            "file_extensions": dict(
                sorted(
                    self.extension_counts.items(),
                    key=lambda item: item[1],
                    reverse=True,
                )
            ),
            "ner_statistics": (
                {
                    "chunks_processed": self.ner_stats.total_chunks_processed,
                    "entities_found": self.ner_stats.total_entities_found,
                    "total_processing_time": self.ner_stats.total_processing_time,
                    "avg_time_per_chunk": self.avg_ner_time_per_chunk,
                    "entities_by_type": self.ner_stats.entities_by_type,
                    "errors": self.ner_stats.errors,
                }
                if self.ner_stats.total_chunks_processed > 0
                else None
            ),
        }
