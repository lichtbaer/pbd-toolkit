"""File scanner for discovering and validating files."""

import fnmatch
import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from tqdm import tqdm

from pbd_toolkit.core.config import RuntimeConfig, ScanConfig
from pbd_toolkit.core.file_type_detector import FileTypeDetector
from pbd_toolkit.core.i18n import scan_error_label
from pbd_toolkit.file_processors import FileProcessorRegistry, image_privacy
from pbd_toolkit.file_processors.msg_processor import MsgProcessor
from pbd_toolkit.file_processors.registry import FileProcessorRegistryLike


@dataclass
class ScanResult:
    """Results from file scanning operation."""

    # Number of files found (all extensions)
    total_files_found: int = 0

    # Number of files actually processed (supported extensions)
    files_processed: int = 0

    # Extension counts: {".pdf": 42, ".txt": 10, ...}
    extension_counts: dict[str, int] = field(default_factory=dict)

    # Errors encountered: {"error_type": ["file1", "file2", ...]}
    errors: dict[str, list[str]] = field(default_factory=dict)

    # Skipped files grouped by reason (e.g., "password_protected", "too_large", "corrupt")
    skipped_files: dict[str, list[str]] = field(default_factory=dict)

    # Files without a reader, per extension
    unsupported_extensions: dict[str, int] = field(default_factory=dict)

    # Files matching an exclude pattern (files in excluded directories are not counted)
    excluded_files: int = 0

    # Directories whose content could not be listed
    unreadable_directories: list[str] = field(default_factory=list)

    # True if the scan ended because of stop_count
    stopped_early: bool = False

    def record_skipped(self, reason: str, file_path: str) -> None:
        """Record a skipped file with the reason it was skipped.

        Args:
            reason: Category of skip (e.g., "password_protected", "too_large", "corrupt")
            file_path: Path of the skipped file
        """
        if reason not in self.skipped_files:
            self.skipped_files[reason] = []
        self.skipped_files[reason].append(file_path)


@dataclass
class FileInfo:
    """Information about a file to be processed."""

    path: str
    extension: str
    size_mb: float | None = None
    mime_type: str | None = None


class _ScanContext(Protocol):
    """Compatibility input for callers that still pass the configuration facade."""

    @property
    def scan(self) -> ScanConfig: ...

    @property
    def runtime(self) -> RuntimeConfig: ...


class FileScanner:
    """Scans directories for files and validates them.

    This class handles:
    - Recursive directory walking
    - File validation (path traversal, size limits)
    - Extension counting
    - Error collection
    - Progress tracking
    """

    def __init__(
        self,
        config: ScanConfig | _ScanContext,
        file_processor_registry: FileProcessorRegistryLike | None = None,
        *,
        runtime: RuntimeConfig | None = None,
    ) -> None:
        """Use scan settings and the run's logger, verbosity and translator.

        A registry snapshot pins the supported extensions for this scan.
        Legacy callers may pass a facade with scan and runtime groups.
        """
        if not isinstance(config, ScanConfig):
            if runtime is None:
                runtime = config.runtime
            config = config.scan
        self.scan_config = config
        runtime = runtime or RuntimeConfig()
        self._logger = runtime.logger or logging.getLogger(__name__)
        self._verbose = runtime.verbose
        self._ = runtime._
        self.file_processor_registry: FileProcessorRegistryLike = (
            file_processor_registry
            if file_processor_registry is not None
            else FileProcessorRegistry
        )
        self._error_lock = threading.Lock()
        self._extension_counts: dict[str, int] = {}
        self._errors: dict[str, list[str]] = {}

        # Initialize file type detector if enabled
        use_magic = self.scan_config.use_magic_detection
        self.file_type_detector = (
            FileTypeDetector(enabled=use_magic) if use_magic else None
        )

    def _is_excluded(self, file_path: str) -> bool:
        """Return True if *file_path* matches any configured exclude pattern.

        Patterns support fnmatch glob syntax and are matched against:
        - the full path
        - the path relative to the scan root (when available)
        - individual path components (for simple directory names like 'tests/')

        Args:
            file_path: Absolute or relative file/directory path to test.

        Returns:
            True if the path should be excluded from scanning.
        """
        patterns = self.scan_config.exclude_patterns
        if not patterns:
            return False
        for pattern in patterns:
            # Normalize: strip trailing slash so 'tests/' matches the dir name
            pat = pattern.rstrip("/")
            # 1. Full path match (supports **/*.bak style patterns)
            if fnmatch.fnmatch(file_path, pat):
                return True
            if fnmatch.fnmatch(file_path, f"*/{pat}"):
                return True
            # 2. Any path component matches a simple name pattern
            parts = file_path.replace("\\", "/").split("/")
            if any(fnmatch.fnmatch(part, pat) for part in parts):
                return True
        return False

    def scan(
        self,
        path: str,
        file_callback: Callable[[FileInfo], object] | None = None,
        stop_count: int | None = None,
    ) -> ScanResult:
        """Scan directory recursively and process files.

        Args:
            path: Root directory to scan
            file_callback: Optional callback function called for each valid file.
                          Receives FileInfo object. If None, files are only counted.
            stop_count: Optional limit on number of files to process

        Returns:
            ScanResult with statistics and errors
        """
        # Lazy import avoids overhead in the common sequential (no-callback) case.
        import concurrent.futures

        total_files_found = 0
        # "Processed" counts only files that are eligible for processing, i.e.
        # supported by a registered file processor (extension/mime-type based).
        files_processed = 0
        excluded_files = 0
        unsupported_extensions: dict[str, int] = {}
        unreadable_directories: list[str] = []
        stopped_early = False

        def on_walk_error(error: OSError) -> None:
            # os.walk ignores such directories silently by default.
            directory = str(error.filename or path)
            unreadable_directories.append(directory)
            error_msg = "Directory not readable"
            self._logger.warning(
                "%s: %s", scan_error_label(error_msg, self._), directory
            )
            self._add_error(error_msg, directory)

        pending_futures: list[concurrent.futures.Future] = []
        future_to_path: dict[concurrent.futures.Future, str] = {}
        # Prevent unbounded growth of pending futures when scanning large trees.
        # This is especially important for multi-worker runs where file_callback
        # submits to a ThreadPoolExecutor and returns futures.
        max_pending_futures = self.scan_config.max_pending_futures

        # Estimate total files for progress bar (if verbose and no stop_count)
        # This can double runtime on huge directory trees, so it's opt-in.
        # Enable via env var: PII_TOOLKIT_PROGRESS_ESTIMATE=1
        total_files_estimate = None
        if (
            not stop_count
            and self._verbose
            and os.environ.get("PII_TOOLKIT_PROGRESS_ESTIMATE") == "1"
        ):
            self._logger.debug("Counting files for progress estimation...")
            try:
                total_files_estimate = sum(len(files) for _, _, files in os.walk(path))
                self._logger.debug(f"Estimated total files: {total_files_estimate}")
            except Exception as e:
                self._logger.warning(self._("Failed to count files: %s"), e)

        # Initialize progress bar (verbose-only).
        # Note: tqdm telemetry is disabled by default in recent versions.
        # For additional privacy, set TQDM_DISABLE_TELEMETRY=1 environment variable.
        progress_bar = None
        if self._verbose:
            progress_bar = tqdm(
                total=total_files_estimate if total_files_estimate else None,
                desc=self._("Processing files"),
                unit=self._("file"),
            )

        try:
            # Walk all files and subdirectories
            for root, dirs, files in os.walk(path, onerror=on_walk_error):
                # Prune excluded subdirectories in-place (prevents descent)
                dirs[:] = [
                    d for d in dirs if not self._is_excluded(os.path.join(root, d))
                ]

                for filename in files:
                    total_files_found += 1

                    full_path = os.path.join(root, filename)

                    # Skip files matching exclude patterns
                    if self._is_excluded(full_path):
                        excluded_files += 1
                        continue

                    ext = os.path.splitext(full_path)[1].lower()

                    # Count extension (thread-safe)
                    with self._error_lock:
                        self._extension_counts[ext] = (
                            self._extension_counts.get(ext, 0) + 1
                        )

                    # Validate file path
                    is_valid, error_msg = self.scan_config.validate_file_path(full_path)
                    if not is_valid:
                        if error_msg:
                            label = scan_error_label(error_msg, self._)
                            if "Path traversal" in error_msg:
                                self._logger.warning(
                                    self._("Security: %s - %s"), label, full_path
                                )
                            else:
                                self._logger.warning("%s - %s", label, full_path)
                            self._add_error(error_msg, full_path)
                        continue

                    # Get file size if possible
                    file_size_mb = None
                    try:
                        file_size_mb = os.path.getsize(full_path) / (1024 * 1024)
                    except OSError as e:
                        self._logger.debug(
                            "Could not determine file size for %s: %s", full_path, e
                        )

                    # Detect MIME type using magic numbers if enabled
                    mime_type = None
                    if self.file_type_detector:
                        # Use magic detection if:
                        # 1. File has no extension, OR
                        # 2. magic_detection_fallback is enabled AND the extension is unsupported
                        magic_fallback = self.scan_config.magic_detection_fallback
                        ext_supported = bool(ext) and (
                            self.file_processor_registry.get_processor(ext) is not None
                        )
                        should_detect = (not ext) or (
                            bool(magic_fallback) and not ext_supported
                        )
                        if should_detect:
                            mime_type = self.file_type_detector.detect_type(full_path)
                            # If file has no extension but we detected a type, update extension
                            if not ext and mime_type:
                                detected_ext = (
                                    self.file_type_detector.get_extension_from_mime(
                                        mime_type
                                    )
                                )
                                if detected_ext:
                                    ext = detected_ext
                                    if self._verbose:
                                        self._logger.debug(
                                            f"Inferred extension from MIME type: {ext}"
                                        )

                    # Determine whether the file is eligible (supported) before invoking callback.
                    # This keeps "files_processed" aligned with "qualified/analyzed" semantics.
                    mime_type_str = mime_type or ""
                    processor = self.file_processor_registry.get_processor(
                        ext, full_path, mime_type_str
                    )
                    if processor is None and not image_privacy.enabled(
                        self.scan_config, ext
                    ):
                        # Unsupported file type: skip processing (but keep extension counts).
                        unsupported_extensions[ext] = (
                            unsupported_extensions.get(ext, 0) + 1
                        )
                        continue

                    # The selected processor, not the extension, determines the
                    # diagnostic policy (also for MSG discovered through magic).
                    diagnostic_path = (
                        "<MSG>" if isinstance(processor, MsgProcessor) else full_path
                    )
                    if mime_type and self._verbose:
                        self._logger.debug(
                            "Detected MIME type for %s: %s", diagnostic_path, mime_type
                        )
                    # Log file processing in verbose mode
                    if self._verbose:
                        if file_size_mb is not None:
                            self._logger.debug(
                                f"Processing file {total_files_found}: {diagnostic_path} ({file_size_mb:.2f} MB)"
                            )
                        else:
                            self._logger.debug(
                                f"Processing file {total_files_found}: {diagnostic_path} (size unknown)"
                            )

                    # Create FileInfo and call callback
                    file_info = FileInfo(
                        path=full_path,
                        extension=ext,
                        size_mb=file_size_mb,
                        mime_type=mime_type_str or None,
                    )

                    if file_callback:
                        try:
                            ret = file_callback(file_info)
                            files_processed += 1
                            # If the callback returns a Future, wait for it before
                            # returning from scan, otherwise the CLI may finalize
                            # output before processing completes.
                            if isinstance(ret, concurrent.futures.Future):
                                pending_futures.append(ret)
                                future_to_path[ret] = full_path
                                # Bound memory usage: periodically drain completed futures.
                                if len(pending_futures) >= max_pending_futures:
                                    try:
                                        done, not_done = concurrent.futures.wait(
                                            pending_futures,
                                            return_when=concurrent.futures.FIRST_COMPLETED,
                                        )
                                        pending_futures = list(not_done)
                                        # Surface unexpected exceptions as scan errors (best-effort).
                                        for fut in done:
                                            try:
                                                fut.result()
                                            except Exception as e:
                                                fpath = future_to_path.get(
                                                    fut, "<unknown>"
                                                )
                                                error_msg = f"Callback async error: {type(e).__name__}: {str(e)}"
                                                self._logger.error(
                                                    "%s: %s",
                                                    scan_error_label(error_msg, self._),
                                                    fpath,
                                                    exc_info=self._verbose,
                                                )
                                                if fpath != "<unknown>":
                                                    self._add_error(error_msg, fpath)
                                                else:
                                                    self._add_error(error_msg, "")
                                    except Exception as drain_exc:
                                        # Keep scanning even if draining fails, but log for debuggability.
                                        self._logger.warning(
                                            self._(
                                                "Failed to drain pending futures: %s: %s"
                                            ),
                                            type(drain_exc).__name__,
                                            drain_exc,
                                            exc_info=self._verbose,
                                        )
                        except Exception as e:
                            error_msg = f"Callback error: {type(e).__name__}: {str(e)}"
                            self._logger.error(
                                "%s: %s",
                                scan_error_label(error_msg, self._),
                                full_path,
                                exc_info=self._verbose,
                            )
                            self._add_error(error_msg, full_path)
                    else:
                        files_processed += 1

                    # Update progress bar
                    if progress_bar is not None:
                        progress_bar.update(1)
                        progress_bar.set_postfix(
                            {
                                self._("processed"): files_processed,
                                self._("errors"): len(self._errors),
                            }
                        )

                    # Check stop count
                    if stop_count and files_processed >= stop_count:
                        stopped_early = True
                        break

                # Check stop count (break outer loop)
                if stopped_early:
                    break

        finally:
            # Close progress bar
            if progress_bar is not None:
                progress_bar.close()

        # Ensure any async processing has completed before we return.
        if pending_futures:
            try:
                concurrent.futures.wait(pending_futures)
                # Surface unexpected exceptions as scan errors (best-effort).
                for fut in pending_futures:
                    try:
                        fut.result()
                    except Exception as e:
                        full_path = future_to_path.get(fut, "<unknown>")
                        error_msg = (
                            f"Callback async error: {type(e).__name__}: {str(e)}"
                        )
                        self._logger.error(
                            "%s: %s",
                            scan_error_label(error_msg, self._),
                            full_path,
                            exc_info=self._verbose,
                        )
                        if full_path != "<unknown>":
                            self._add_error(error_msg, full_path)
                        else:
                            self._add_error(error_msg, "")
            except Exception as wait_exc:
                # If waiting itself fails, log and continue with scan result.
                self._logger.warning(
                    self._("Failed to wait for pending futures at scan end: %s: %s"),
                    type(wait_exc).__name__,
                    wait_exc,
                    exc_info=self._verbose,
                )

        # Build and return result
        return ScanResult(
            total_files_found=total_files_found,
            files_processed=files_processed,
            extension_counts=self._extension_counts.copy(),
            errors=self._errors.copy(),
            unsupported_extensions=unsupported_extensions,
            excluded_files=excluded_files,
            unreadable_directories=unreadable_directories,
            stopped_early=stopped_early,
        )

    def _add_error(self, msg: str, path: str) -> None:
        """Add an error message for a specific file path.

        Thread-safe error tracking.

        Args:
            msg: Error message describing the type of error
            path: File path where the error occurred
        """
        with self._error_lock:
            if msg not in self._errors:
                self._errors[msg] = [path]
            else:
                self._errors[msg].append(path)
