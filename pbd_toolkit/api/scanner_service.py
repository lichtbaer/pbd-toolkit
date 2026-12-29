"""Background scan service that wraps the existing scanning pipeline.

Scans are run in a ``ThreadPoolExecutor`` so the API can accept new
requests while scans are in progress.

Registry snapshots (issue #78)
------------------------------
Unlike the CLI — a short-lived process that registers processors and engines once
at import and then exits — this service lives for the whole lifetime of the API
server. Reading the process-global registries at dispatch time would mean every
scan sees whatever happens to be registered at that instant. Instead, each
``ScannerService`` captures one snapshot pair at construction and reuses it for
every scan it runs, so a scan's processor/engine set cannot shift underneath it.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

from pbd_toolkit.analytics.store import AnalyticsStore
from pbd_toolkit.api.scan_options import resolve_api_options
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.scan_options import ScanOptions

logger = logging.getLogger(__name__)


class ScannerService:
    """Manages background scan jobs using the existing scan pipeline."""

    def __init__(
        self,
        analytics_store: AnalyticsStore,
        max_workers: int = 2,
        allowed_scan_roots: list[str] | None = None,
    ) -> None:
        self._store = analytics_store
        # Registration is an import side effect of these two packages, so import
        # them *before* snapshotting. pbd_toolkit/api/app.py imports neither, so without this
        # the snapshots would capture empty registries and every API scan would
        # silently process zero files.
        import pbd_toolkit.core.engines  # noqa: F401  (import for registration side effect)
        import pbd_toolkit.file_processors  # noqa: F401  (import for registration side effect)
        from pbd_toolkit.core.engines.registry import EngineRegistry
        from pbd_toolkit.file_processors.registry import FileProcessorRegistry

        self._file_processor_registry = FileProcessorRegistry.snapshot()
        self._engine_registry = EngineRegistry.snapshot()
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="scan"
        )
        self._active: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._cache_dir: tempfile.TemporaryDirectory[str] | None = None
        # Resolve allowed scan roots to canonical absolute paths.
        if allowed_scan_roots:
            self._allowed_roots = [os.path.realpath(r) for r in allowed_scan_roots]
        else:
            self._allowed_roots = [os.path.realpath(os.getcwd())]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def _validate_scan_path(self, path: str) -> str:
        """Validate that the scan path is within allowed roots.

        Args:
            path: The requested scan path.

        Returns:
            The resolved canonical path.

        Raises:
            ValueError: If the path is outside allowed roots or not a directory.
        """
        resolved = os.path.realpath(path)
        if not os.path.isdir(resolved):
            raise ValueError(f"Path is not a directory: {path}")
        for root in self._allowed_roots:
            if resolved == root or resolved.startswith(root + os.sep):
                return resolved
        # Do not echo the configured roots: the message reaches API clients and
        # would disclose the server's directory layout.
        logger.warning(
            "Rejected scan path %r (resolved %r): outside allowed roots %s",
            path,
            resolved,
            self._allowed_roots,
        )
        raise ValueError(f"Path '{path}' is outside the allowed scan roots.")

    def _cache_path(self) -> str:
        """A private directory shared only by scans in this service's lifetime."""
        with self._lock:
            if self._cache_dir is None:
                parent = Path(tempfile.gettempdir()).resolve()
                if any(parent.is_relative_to(root) for root in self._allowed_roots):
                    raise ValueError(
                        "Incremental scans require server temporary storage outside the allowed scan roots."
                    )
                self._cache_dir = tempfile.TemporaryDirectory(
                    prefix="pbd-api-", dir=parent
                )
            return os.path.join(self._cache_dir.name, "scan.db")

    def start_scan(
        self,
        path: str,
        engines: list[str] | None = None,
        profile: str | None = None,
        deduplicate: bool | None = None,
        incremental: bool | None = None,
        text_chunk_size: int | None = None,
        min_confidence: float | None = None,
        context_chars: int | None = None,
        image_privacy: bool | None = None,
        image_ocr: bool | None = None,
        image_faces: bool | None = None,
        image_raw_size: str | None = None,
    ) -> str:
        """Validate and resolve the request before recording or submitting it."""
        path = self._validate_scan_path(path)
        options = resolve_api_options(
            path,
            engines,
            profile,
            deduplicate=deduplicate,
            incremental=incremental,
            text_chunk_size=text_chunk_size,
            min_confidence=min_confidence,
            image_privacy=image_privacy,
            image_ocr=image_ocr,
            image_raw_size=image_raw_size,
            image_faces=image_faces,
            context_chars=context_chars,
        )
        if options.incremental:
            options = replace(options, cache_path=self._cache_path())

        session_id = self._store.create_session(
            scan_path=path,
            config_summary=options.summary(),
            source="api",
        )
        with self._lock:
            self._active[session_id] = {"status": "running"}
        self._executor.submit(self._run_scan, session_id, options)
        return session_id

    def get_active_scans(self) -> dict[str, dict[str, Any]]:
        """Return a snapshot of currently active scans."""
        with self._lock:
            return dict(self._active)

    def shutdown(self) -> None:
        """Wait for running scans to finish."""
        self._executor.shutdown(wait=True)
        if self._cache_dir is not None:
            self._cache_dir.cleanup()
            self._cache_dir = None

    def _run_scan(self, session_id: str, options: ScanOptions) -> None:
        """Execute a resolved scan in a worker using the pinned registries."""
        try:
            from pbd_toolkit.core.scan_runner import ScanRequest, ScanRunner

            if not options.path or not os.path.isdir(options.path):
                self._store.fail_session(
                    session_id, f"Path is not a directory: {options.path}"
                )
                return

            scan_logger = logging.getLogger(f"scan.{session_id[:8]}")
            config = Config.from_options(options, logger=scan_logger)
            ScanRunner().run(
                ScanRequest.from_options(
                    options,
                    config=config,
                    logger=scan_logger,
                    worker_count=1,
                    require_cache=options.incremental,
                    analytics_store=self._store,
                    analytics_session_id=session_id,
                    file_processor_registry=self._file_processor_registry,
                    engine_registry=self._engine_registry,
                )
            )
        except Exception as exc:
            logger.error("Scan %s failed: %s", session_id[:8], exc, exc_info=True)
            try:
                self._store.record_exception(session_id, exc)
            except Exception as inner_exc:
                logger.error(
                    "Failed to mark session %s as failed: %s",
                    session_id[:8],
                    inner_exc,
                    exc_info=True,
                )
        finally:
            with self._lock:
                self._active.pop(session_id, None)
