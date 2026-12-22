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
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pbd_toolkit.analytics.store import AnalyticsStore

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

    def start_scan(
        self,
        path: str,
        engines: list[str] | None = None,
        profile: str | None = None,
        deduplicate: bool = False,
        incremental: bool = False,
        text_chunk_size: int = 0,
        min_confidence: float = 0.0,
        context_chars: int = 0,
    ) -> str:
        """Submit a scan job and return the session ID immediately."""
        # Validate the path and continue with the *resolved* path: validating
        # one string and scanning another would let a symlink be re-pointed
        # outside the allowed roots between the check and the scan.
        path = self._validate_scan_path(path)

        config_summary = {
            "engines": engines or ["regex"],
            "profile": profile,
            "deduplicate": deduplicate,
            "incremental": incremental,
        }
        session_id = self._store.create_session(
            scan_path=path,
            config_summary=config_summary,
            source="api",
        )

        with self._lock:
            self._active[session_id] = {"status": "running"}

        self._executor.submit(
            self._run_scan,
            session_id=session_id,
            path=path,
            engines=engines or ["regex"],
            profile=profile,
            deduplicate=deduplicate,
            incremental=incremental,
            text_chunk_size=text_chunk_size,
            min_confidence=min_confidence,
            context_chars=context_chars,
        )

        return session_id

    def get_active_scans(self) -> dict[str, dict[str, Any]]:
        """Return a snapshot of currently active scans."""
        with self._lock:
            return dict(self._active)

    def shutdown(self) -> None:
        """Wait for running scans to finish."""
        self._executor.shutdown(wait=True)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _run_scan(
        self,
        session_id: str,
        path: str,
        engines: list[str],
        profile: str | None,
        deduplicate: bool,
        incremental: bool,
        text_chunk_size: int,
        min_confidence: float,
        context_chars: int,
    ) -> None:
        """Execute the scan pipeline in a worker thread."""
        try:
            # Validate path
            if not os.path.isdir(path):
                self._store.fail_session(session_id, f"Path is not a directory: {path}")
                return

            # Build CLI-compatible args namespace
            import argparse

            args = argparse.Namespace(
                path=path,
                regex="regex" in engines,
                ner="gliner" in engines,
                spacy_ner="spacy" in engines,
                ollama="ollama" in engines,
                openai_compatible="openai" in engines,
                pydantic_ai="pydantic-ai" in engines,
                vector_search="vector" in engines,
                multimodal=False,
                verbose=False,
                outname=None,
                whitelist=None,
                stop_count=None,
                deduplicate=deduplicate,
                incremental=incremental,
                text_chunk_size=text_chunk_size,
                text_chunk_overlap=200,
                context_chars=context_chars,
                min_confidence=min_confidence,
                format="json",
                no_header=False,
                use_magic_detection=False,
                magic_fallback=True,
                # Defaults for engine-specific settings
                spacy_model="de_core_news_lg",
                ollama_url="http://localhost:11434",
                ollama_model="llama3.2",
                openai_api_base="https://api.openai.com/v1",
                openai_api_key=os.environ.get("OPENAI_API_KEY"),
                openai_model="gpt-4o-mini",
                pydantic_ai_provider="openai",
                pydantic_ai_model=None,
                pydantic_ai_api_key=None,
                pydantic_ai_base_url=None,
                vector_model="sentence-transformers/all-MiniLM-L6-v2",
                vector_threshold=0.75,
                vector_save_index=None,
                vector_load_index=None,
                vector_custom_exemplars=None,
                cache_path=None,
            )

            # Apply the scan profile with the same semantics as the CLI: a
            # profile value only fills in request values that are still at
            # their default, explicit request values win.  Profile keys that
            # have no meaning for an API scan (output format, summary format,
            # quiet, statistics_mode, mode) are merged but not acted upon.
            if profile:
                from pbd_toolkit.core.config_loader import ConfigLoader
                from pbd_toolkit.core.profiles import get_profile

                args = ConfigLoader.merge_with_args(get_profile(profile), args)
                deduplicate = bool(getattr(args, "deduplicate", deduplicate))
                text_chunk_size = int(getattr(args, "text_chunk_size", text_chunk_size))
                context_chars = int(getattr(args, "context_chars", context_chars))
                min_confidence = float(getattr(args, "min_confidence", min_confidence))

            scan_logger = logging.getLogger(f"scan.{session_id[:8]}")

            from pbd_toolkit.core.config import Config
            from pbd_toolkit.core.scan_runner import ScanRequest, ScanRunner

            # Create config (this also loads regex patterns, NER models, etc.)
            config_obj = Config.from_args(
                args=args,
                logger=scan_logger,
                csv_writer=None,
                csv_file_handle=None,
                translate_func=lambda x: x,
            )
            config_obj.enable_deduplication = deduplicate
            config_obj.text_chunk_size = text_chunk_size
            config_obj.text_chunk_overlap = int(
                getattr(args, "text_chunk_overlap", 200)
            )
            config_obj.context_chars = context_chars
            config_obj.min_confidence = min_confidence
            min_severity = getattr(args, "min_severity", None)
            if min_severity:
                config_obj.min_severity = str(min_severity).upper()
            fail_on_severity = getattr(args, "fail_on_severity", None)
            if fail_on_severity:
                fail_on_severity = str(fail_on_severity).upper()
                config_obj.fail_on_severity = fail_on_severity

            # Delegate to the shared ScanRunner so the API and the CLI exercise
            # one orchestration path (issue #76). The API runs each scan inside
            # its own ThreadPoolExecutor, so the runner stays single-threaded
            # (worker_count=1). The analytics store is shared and long-lived, so
            # the API — not the runner — owns session completion/close.
            run_result = ScanRunner().run(
                ScanRequest(
                    config=config_obj,
                    logger=scan_logger,
                    output_writer=None,
                    output_format="json",
                    enable_deduplication=deduplicate,
                    min_confidence=min_confidence,
                    fail_on_severity=fail_on_severity,
                    worker_count=1,
                    analytics_store=self._store,
                    analytics_session_id=session_id,
                    finalize_analytics_session=False,
                    file_processor_registry=self._file_processor_registry,
                    engine_registry=self._engine_registry,
                )
            )

            statistics = run_result.statistics

            # Complete session
            self._store.complete_session(
                session_id=session_id,
                total_files=statistics.total_files_found,
                files_processed=statistics.files_processed,
                total_matches=statistics.matches_found,
                total_errors=statistics.total_errors,
                duration_sec=statistics.duration_seconds,
            )

            # Record per-engine stats
            for engine_name, match_count in statistics.matches_by_engine.items():
                self._store.record_engine_stats(
                    session_id=session_id,
                    engine=engine_name,
                    matches_found=match_count,
                )

            # Record per-file-type stats
            for ext, ext_count in statistics.extension_counts.items():
                self._store.record_file_type_stats(
                    session_id=session_id,
                    extension=ext,
                    files_scanned=ext_count,
                )

        except Exception as exc:
            logger.error("Scan %s failed: %s", session_id[:8], exc, exc_info=True)
            try:
                self._store.fail_session(session_id, str(exc))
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
