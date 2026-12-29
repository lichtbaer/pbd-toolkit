"""Text and file processing orchestration for PII detection.

Architecture – multi-engine pipeline
-------------------------------------
Each file is processed by a chain of detection engines selected at runtime from
the user's configuration.  The engines are deliberately independent and additive:

  1. Regex engine  – fast, zero-dependency, catches structured PII (IBANs, emails,
     phone numbers) with near-perfect recall on well-formatted data.
  2. GLiNER / spaCy – local NER models that recognise named entities (persons,
     organisations, locations) and free-form sensitive categories.  Catches PII that
     has no fixed format.
  3. Vector engine – semantic similarity search using sentence-transformers and FAISS;
     useful as a triage pre-filter to skip expensive LLM calls on irrelevant chunks.
  4. PydanticAI (LLM) – catches context-dependent PII that rule-based engines miss
     (e.g. pseudonymous references, implicit health information).  Used last because
     it is the slowest and most expensive engine.

This "defense in depth" approach is intentional: no single engine is 100% accurate
across all document types and languages, so combining them maximises recall while
allowing operators to tune the precision/cost trade-off by enabling only the engines
they need.

Thread model
------------
``TextProcessor`` is not shared across threads.  Each scanner worker creates its own
instance.  However, the underlying ML models (GLiNER, spaCy, vector embedder) are
expensive to load and are cached at the class level by their respective engine
implementations.  Per-engine locks inside this processor serialise access to engines
that do not support concurrent inference (``thread_safe=False``).
"""

import re
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path

import docx.opc.exceptions

from pbd_toolkit.core import skip_counters
from pbd_toolkit.core.config import Config, EngineConfig
from pbd_toolkit.core.coverage import FileOutcome, FileStatus
from pbd_toolkit.core.engines import EngineRegistry
from pbd_toolkit.core.engines.base import DetectionEngine, DetectionResult
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.core.engines.registry import EngineRegistryLike
from pbd_toolkit.core.exceptions import EngineError
from pbd_toolkit.core.i18n import scan_error_label
from pbd_toolkit.core.matches import PiiMatchContainer
from pbd_toolkit.core.scan_options import EngineName
from pbd_toolkit.core.scanner import FileInfo
from pbd_toolkit.core.statistics import Statistics
from pbd_toolkit.file_processors import FileProcessorRegistry, image_privacy
from pbd_toolkit.file_processors.image_processor import ImageProcessor
from pbd_toolkit.file_processors.msg_processor import MsgProcessor
from pbd_toolkit.file_processors.registry import FileProcessorRegistryLike

_ASCII_CONTROL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")
# Remove ASCII control chars (except \n, \t, \r). This is what typically breaks NLP.
_ASCII_CONTROL_TRANSLATION = {
    i: None
    for i in list(range(0x00, 0x09)) + [0x0B, 0x0C] + list(range(0x0E, 0x20)) + [0x7F]
}

# Reported when a file was only partly analysed (--max-processing-time).
_LOCAL_TEXT_ENGINES = {"regex", "gliner", "spacy-ner"}
_TIMEOUT_ERROR = "Processing time limit reached"


def _is_blank_file(path: str) -> bool:
    """Return True if a file is empty or holds only whitespace."""
    try:
        with open(path, "rb") as file:
            return not file.read(4096).strip()
    except OSError:
        return False


class TextProcessor:
    """Orchestrates PII detection across all enabled engines for a single scan session.

    One ``TextProcessor`` instance per scanner worker thread.  The instance owns
    references to the shared ``PiiMatchContainer`` (thread-safe) and the per-thread
    ``Statistics`` tracker.

    Engine lifecycle: engines are initialised lazily from ``EngineRegistry`` on first
    use and re-initialised if ``Config`` flags change (supports test scenarios where
    config is mutated post-construction).  ML model weights are cached at the engine
    class level, so constructing multiple ``TextProcessor`` instances does not reload
    models.
    """

    def __init__(
        self,
        config: Config,
        match_container: PiiMatchContainer,
        statistics: Statistics | None = None,
        file_processor_registry: FileProcessorRegistryLike | None = None,
        engine_registry: EngineRegistryLike | None = None,
    ):
        """Initialize text processor.

        Args:
            config: Configuration object with detection settings
            match_container: Container for storing detected PII matches
            statistics: Optional statistics tracker (uses config.ner_stats if None)
            file_processor_registry: Registry used to route a file to its
                processor. Defaults to the process-global
                ``FileProcessorRegistry``, so existing callers are unaffected.
            engine_registry: Registry used to instantiate detection engines.
                Defaults to the process-global ``EngineRegistry``. Pass a
                snapshot (or a test double) to pin an engine set that later
                registrations cannot change.
        """
        self.config = config
        self._scan = config.scan
        self._output = config.output
        self._runtime = config.runtime
        self.match_container = match_container
        self.statistics = statistics
        self.file_processor_registry: FileProcessorRegistryLike = (
            file_processor_registry
            if file_processor_registry is not None
            else FileProcessorRegistry
        )
        self.engine_registry: EngineRegistryLike = (
            engine_registry if engine_registry is not None else EngineRegistry
        )

        # Thread locks for thread-safe operations
        self._process_lock = threading.Lock()
        # Backward-compatibility: some tests expect a dedicated NER lock
        self._ner_lock = threading.Lock()

        # Initialize engines from registry (may be refreshed if config changes)
        self.engines: list[DetectionEngine] = []
        self._engine_locks: dict[str, threading.Lock] = {}
        self._init_engines(config.engine)

    def _init_engines(self, settings: EngineConfig) -> None:
        """(Re)initialize engines and per-engine locks from current config."""
        self.engines = []
        # Requested engines that cannot run; the scan must not start without them.
        self.unavailable_engines: list[str] = []
        self._engine_config = settings
        self._enabled_engines = self._engine_selection(settings)
        # Aliases (Ollama, OpenAI and multimodal) share one PydanticAI instance.
        for engine_name in dict.fromkeys(
            e.registry_name for e in self._enabled_engines
        ):
            engine = self.engine_registry.get_engine(engine_name, settings)
            if engine and engine.is_available():
                self.engines.append(engine)
                if settings.verbose and settings.logger:
                    settings.logger.debug(f"Engine '{engine_name}' loaded and enabled")
            else:
                self.unavailable_engines.append(engine_name)

        # Only create locks for engines that are *not* thread-safe (e.g. spaCy, GLiNER).
        # Thread-safe engines (regex, vector search) run without serialisation so that
        # multiple worker threads can call them concurrently for better throughput.
        self._engine_locks = {
            engine.name: threading.Lock()
            for engine in self.engines
            if not getattr(engine, "thread_safe", False)
        }

    @staticmethod
    def _engine_selection(config: Config | EngineConfig) -> tuple[EngineName, ...]:
        return tuple(e for e in EngineName if getattr(config, f"use_{e.option}"))

    def _ensure_engines_current(self) -> None:
        """Refresh the snapshot only when legacy callers change engine flags."""
        if self._engine_selection(self.config) != self._enabled_engines:
            self._init_engines(self.config.engine)

    @staticmethod
    def _update_ner_stats(stats, processing_time: float, results: list) -> None:
        """Update NER statistics for a single stats object.

        Callers MUST hold ``_process_lock`` before invoking this method.
        It mutates *stats* in-place without its own locking.
        """
        stats.total_chunks_processed += 1
        stats.total_processing_time += processing_time
        stats.total_entities_found += len(results)
        for result in results:
            entity_type = result.entity_type
            stats.entities_by_type[entity_type] = (
                stats.entities_by_type.get(entity_type, 0) + 1
            )

    def _handle_engine_error(
        self,
        engine_name: str,
        file_path: str,
        error: Exception,
        level: str = "warning",
        error_callback: Callable[[str, str], None] | None = None,
        *,
        _diagnostic_path: str | None = None,
    ) -> None:
        """Record an engine processing error in stats, logs and the error list."""
        if engine_name in ("gliner", "spacy-ner", "pydantic-ai"):
            with self._process_lock:
                self._runtime.ner_stats.errors += 1
                if self.statistics:
                    self.statistics.ner_stats.errors += 1
        if self.statistics:
            with self._process_lock:
                self.statistics.add_engine_usage(engine_name, errors=1)
        path = _diagnostic_path if _diagnostic_path is not None else file_path
        msg = self._runtime._("Engine '{}' error for {}: {}").format(
            engine_name, path, type(error).__name__
        )
        if _diagnostic_path is None:
            msg += f": {error}"
        log_fn = getattr(self._runtime.logger, level, self._runtime.logger.warning)
        log_fn(msg, exc_info=self._runtime.verbose and _diagnostic_path is None)
        cause = error.__cause__ if isinstance(error, EngineError) else None
        kind = type(cause or error).__name__
        self._add_error(f"{engine_name} error: {kind}", file_path, error_callback)

    @staticmethod
    def _split_into_chunks(text: str, chunk_size: int, overlap: int) -> list[str]:
        """Split *text* into overlapping segments of at most *chunk_size* characters.

        Adjacent chunks share *overlap* characters to prevent NLP models from missing
        entities that straddle a chunk boundary.  For example, a person's full name
        split across two chunks would be invisible to a model that sees each chunk
        independently.  The overlap ensures at least one chunk contains the entity whole.

        The overlap also matters for LLMs with context-window limits: a sentence that
        starts near the end of one chunk appears again at the start of the next, giving
        the model the surrounding context it needs for accurate classification.

        Args:
            text: The text to chunk.
            chunk_size: Maximum number of characters per chunk (must be > 0).
            overlap: Number of characters shared between adjacent chunks.

        Returns:
            List of text segments.
        """
        return [
            chunk
            for chunk, _offset in TextProcessor._split_into_chunks_with_offsets(
                text, chunk_size, overlap
            )
        ]

    @staticmethod
    def _split_into_chunks_with_offsets(
        text: str, chunk_size: int, overlap: int
    ) -> list[tuple[str, int]]:
        """Like :meth:`_split_into_chunks` but also returns each chunk's start offset.

        The offset is the chunk's position in *text*, used to translate chunk-local
        engine offsets back into document-global ones so that context extraction,
        context-based gating, and redaction all point at the right characters.
        """
        if chunk_size <= 0 or len(text) <= chunk_size:
            return [(text, 0)]

        overlap = max(0, min(overlap, chunk_size - 1))
        step = chunk_size - overlap
        chunks: list[tuple[str, int]] = []
        start = 0
        while start < len(text):
            chunks.append((text[start : start + chunk_size], start))
            start += step
        return chunks

    def process_text(
        self,
        text: str,
        file_path: str,
        *,
        _deadline: float | None = None,
        error_callback: Callable[[str, str], None] | None = None,
        _diagnostic_path: str | None = None,
        _image_metadata: dict | None = None,
    ) -> None:
        """Process text content with all enabled detection engines.

        Args:
            text: Text content to analyze
            file_path: Path to the file containing the text
            _deadline: Optional monotonic deadline (internal, set by process_file)
            error_callback: Optional callback for engine errors: (message, file_path)
            _diagnostic_path: Safe diagnostic label supplied by the file processor.
                When set, omit content, raw paths and exception details from logs.
            _image_metadata: Attach provenance and restrict this text to local
                detectors, including when a remote engine is enabled for other files.
        """
        if not text.strip():
            return

        # Ensure engines reflect current config flags
        self._ensure_engines_current()

        # Vector triage pre-filter: skip chunk if no PII signal detected
        if _image_metadata is None and self._engine_config.use_vector_triage:
            if not self._vector_triage_pass(text):
                return

        # Clean text to remove ASCII control characters that confuse NLP models (especially spaCy).
        # Fast path: if none are present, avoid O(n) Python-level filtering.
        if _ASCII_CONTROL_RE.search(text):
            text = text.translate(_ASCII_CONTROL_TRANSLATION)

        if not text.strip():
            return

        if self._runtime.verbose:
            self._runtime.logger.debug(
                "Processing text from %s (len=%d)",
                _diagnostic_path or file_path,
                len(text),
            )

        all_results = []

        # Determine text chunks for processing.  Chunking applies when
        # text_chunk_size > 0 AND the text exceeds that size.
        chunk_size = self._output.text_chunk_size
        chunk_overlap = self._output.text_chunk_overlap
        text_chunks = self._split_into_chunks_with_offsets(
            text, chunk_size, chunk_overlap
        )

        # Keep the detection API list-based while sharing immutable settings.
        labels = list(self._engine_config.ner_labels)
        # Run all enabled engines
        for engine in self.engines:
            if _image_metadata is not None and engine.name not in _LOCAL_TEXT_ENGINES:
                continue
            # Check per-file deadline before starting the next engine
            if _deadline is not None and time.monotonic() > _deadline:
                self._runtime.logger.warning(
                    self._runtime._(
                        "Per-file timeout reached for %s, skipping remaining engines"
                    ),
                    _diagnostic_path if _diagnostic_path is not None else file_path,
                )
                self._add_error(_TIMEOUT_ERROR, file_path, error_callback)
                break

            start_time = time.time()
            results = []
            for chunk, base_offset in text_chunks:
                if _deadline is not None and time.monotonic() >= _deadline:
                    self._add_error(_TIMEOUT_ERROR, file_path, error_callback)
                    break
                timed_out = False
                try:
                    chunk_results = self._run_engine_detect(
                        engine, chunk, labels=labels, deadline=_deadline
                    )
                except Exception as e:
                    # Keep what this engine found so far and report the gap.
                    self._handle_engine_error(
                        engine.name,
                        file_path,
                        e,
                        "warning"
                        if isinstance(e, (EngineError, RuntimeError))
                        else "error",
                        error_callback,
                        _diagnostic_path=_diagnostic_path,
                    )
                    if not isinstance(e, EngineError):
                        break  # e.g. out of memory: do not retry chunk by chunk
                    timed_out = isinstance(engine, RegexEngine) and isinstance(
                        e.__cause__, TimeoutError
                    )
                    chunk_results = e.partial_results
                # Translate chunk-local offsets to document-global offsets so the
                # match container's context extraction and gating use source_text
                # (the full pre-chunk text) consistently.
                if base_offset:
                    for r in chunk_results:
                        if getattr(r, "offset", None) is not None:
                            r.offset += base_offset
                if _image_metadata and engine.name in {"gliner", "spacy-ner"}:
                    chunk_results = [
                        r
                        for r in chunk_results
                        if image_privacy.plausible_ner(
                            _image_metadata["image_source"], r.text, r.entity_type
                        )
                    ]
                results.extend(chunk_results)
                if timed_out:
                    break

            processing_time = time.time() - start_time
            all_results.extend(results)

            # Update statistics for all AI/NER engines
            if engine.name in [
                "gliner",
                "spacy-ner",
                "ollama",
                "openai-compatible",
                "multimodal",
                "pydantic-ai",
            ]:
                with self._process_lock:
                    self._update_ner_stats(
                        self._runtime.ner_stats, processing_time, results
                    )
                    if self.statistics:
                        self._update_ner_stats(
                            self.statistics.ner_stats, processing_time, results
                        )

        # Add all results to match container and update per-engine statistics
        if all_results:
            if _image_metadata is not None:
                for result in all_results:
                    result.metadata.update(_image_metadata)
            # The container serialises aggregation. Whitelist workers must be
            # free to wait on their own deadlines without blocking other files.
            self.match_container.add_detection_results(
                all_results,
                file_path,
                source_text=text,
                context_chars=self._output.context_chars,
                deadline=_deadline,
                on_whitelist_error=lambda reason: self._add_error(
                    reason, file_path, error_callback
                ),
            )
            if self.statistics:
                with self._process_lock:
                    for result in all_results:
                        self.statistics.add_match(engine=result.engine_name)

    def _run_engine_detect(
        self,
        engine: DetectionEngine,
        text: str,
        labels: list[str] | None = None,
        image_path: str | None = None,
        deadline: float | None = None,
    ):
        """Run a single engine detect call with appropriate synchronization.

        Thread safety is handled by:
        - per-engine locks in this processor for engines marked thread_safe=False
        - engine-internal locks (if implemented by the engine)

        This helper is used for both text and image detection to avoid bypassing
        synchronization in the image path.
        """
        engine_lock = self._engine_locks.get(engine.name)
        lock_ctx = engine_lock if engine_lock is not None else nullcontext()
        with lock_ctx:
            start = time.perf_counter()  # Without the time spent waiting for the lock.
            try:
                if image_path is not None:
                    # Only ever called with the PydanticAI engine (see process_file),
                    # which is the sole DetectionEngine implementation accepting
                    # image_path; the Protocol itself does not declare it.
                    return engine.detect(text, labels, image_path=image_path)  # type: ignore[call-arg]
                if isinstance(engine, RegexEngine):
                    return engine.detect(text, labels, deadline=deadline)
                return engine.detect(text, labels)
            finally:
                seconds = time.perf_counter() - start
                if self.statistics:
                    with self._process_lock:
                        self.statistics.add_engine_usage(engine.name, seconds)

    def process_file(
        self,
        file_info: FileInfo,
        error_callback: Callable[[str, str], None] | None = None,
    ) -> bool:
        """Scan one file. Return True only if all of its content was analysed.

        See :meth:`analyse_file` for the arguments and the reason of a False.
        """
        outcome = self.analyse_file(file_info, error_callback)
        return outcome.status is FileStatus.COMPLETE

    def analyse_file(
        self,
        file_info: FileInfo,
        error_callback: Callable[[str, str], None] | None = None,
    ) -> FileOutcome:
        """Extract the text of a file, run all engines and report what was covered.

        Args:
            file_info: FileInfo object containing file path and extension
            error_callback: Optional callback function for error reporting.
                          Receives (error_message, file_path)
        """
        try:
            status, reasons = self._analyse_content(file_info, error_callback)
        finally:
            # File processors and the LLM engine record content skipped during
            # extraction/detection (e.g. an undecodable BLOB, an unparseable
            # attachment) against this thread's skip_counters rather than raising,
            # so one bad record does not fail the file. Drain them into the shared
            # per-scan Statistics here so they're visible in scan summaries.
            skipped = skip_counters.drain()
            if skipped and self.statistics:
                with self._process_lock:
                    for reason, count in skipped.items():
                        self.statistics.add_skip(reason, count)
        # A MSG may contain no readable text because all its fields were
        # skipped. Keep existing NO_TEXT semantics for other readers (e.g.
        # image-only PDF), but do not report an unreadable MSG as empty.
        if skipped and (
            status is FileStatus.COMPLETE
            or (
                status is FileStatus.NO_TEXT
                and any(reason.startswith("msg_") for reason in skipped)
            )
        ):
            status = FileStatus.PARTIAL
        return FileOutcome(status, (*reasons, *sorted(skipped)))

    def _analyse_content(
        self,
        file_info: FileInfo,
        error_callback: Callable[[str, str], None] | None,
    ) -> FileOutcome:
        """Do the work of :meth:`analyse_file`; skipped content is not considered."""
        text_found = False
        # An engine that is down fails once per page or chunk; list each error once.
        reported: dict[str, None] = {}

        def report_error(msg: str, path: str) -> None:
            if msg not in reported:
                reported[msg] = None
                self._add_error(msg, path, error_callback)

        def outcome(status: FileStatus) -> FileOutcome:
            return FileOutcome(status, tuple(reported))

        def fail(msg: str) -> FileOutcome:
            report_error(msg, full_path)
            return outcome(FileStatus.PARTIAL if text_found else FileStatus.FAILED)

        # Ensure engines reflect current config flags
        self._ensure_engines_current()

        full_path = file_info.path
        ext = file_info.extension
        mime_type = getattr(file_info, "mime_type", None) or ""

        # Notify the vector engine of the current file so that indexed chunks
        # carry the correct file path and hash (enables cross-document analysis
        # and incremental-scan support).
        if self._engine_config.vector_save_index:
            for engine in self.engines:
                if engine.name == "vector-search" and hasattr(
                    engine, "set_current_file"
                ):
                    _file_hash = ""
                    try:
                        import hashlib as _hashlib

                        _h = _hashlib.sha256()
                        with open(full_path, "rb") as _fh:
                            for _block in iter(lambda: _fh.read(65536), b""):
                                _h.update(_block)
                        _file_hash = _h.hexdigest()
                    except OSError:
                        pass
                    engine.set_current_file(full_path, _file_hash)
                    break

        # Get appropriate processor for this file type
        processor = self.file_processor_registry.get_processor(
            ext, full_path, mime_type
        )

        local_image = image_privacy.enabled(self._scan, ext)
        if processor is None and not local_image:
            if self._runtime.verbose:
                self._runtime.logger.debug(
                    f"Skipping unsupported file type: {full_path}"
                )
            return outcome(FileStatus.UNSUPPORTED)

        is_msg = isinstance(processor, MsgProcessor)
        diagnostic_path = "<IMAGE>" if local_image else "<MSG>" if is_msg else full_path
        file_start_time = time.monotonic()
        file_timeout = self._scan.max_processing_time_seconds
        deadline = file_start_time + file_timeout if file_timeout > 0 else None

        try:
            if local_image:
                self._process_image(full_path, ext.lower(), deadline, report_error)
                return outcome(FileStatus.PARTIAL if reported else FileStatus.COMPLETE)
            assert processor is not None
            # Handle image files with PydanticAI engine (supports multimodal)
            if isinstance(processor, ImageProcessor):
                if (
                    self._engine_config.use_multimodal
                    or self._engine_config.use_pydantic_ai
                    or self._engine_config.use_ollama
                    or self._engine_config.use_openai_compatible
                ):
                    # Get PydanticAI engine (handles multimodal detection)
                    pydantic_ai_engine = None
                    for engine in self.engines:
                        if engine.name == "pydantic-ai":
                            pydantic_ai_engine = engine
                            break

                    if pydantic_ai_engine:
                        # Process image with PydanticAI engine
                        try:
                            results = self._run_engine_detect(
                                pydantic_ai_engine,
                                "",
                                labels=list(self._engine_config.ner_labels),
                                image_path=full_path,
                            )
                        except EngineError as e:
                            self._handle_engine_error(
                                pydantic_ai_engine.name,
                                full_path,
                                e,
                                error_callback=report_error,
                            )
                            return outcome(FileStatus.FAILED)
                        if results:
                            self.match_container.add_detection_results(
                                results,
                                full_path,
                                deadline=deadline,
                                on_whitelist_error=lambda reason: report_error(
                                    reason, full_path
                                ),
                            )
                            if reported:
                                return outcome(FileStatus.PARTIAL)
                        if self._runtime.verbose:
                            self._runtime.logger.debug(
                                f"Processed image with PydanticAI engine: {full_path}"
                            )
                        return outcome(FileStatus.COMPLETE)
                    else:
                        if self._runtime.verbose:
                            self._runtime.logger.debug(
                                f"PydanticAI engine not available, skipping image: {full_path}"
                            )
                else:
                    if self._runtime.verbose:
                        self._runtime.logger.debug(
                            f"Multimodal detection not enabled, skipping image: {full_path}"
                        )
                return outcome(FileStatus.UNSUPPORTED)

            # Extract text: some processors yield chunks (PDF, SQLite, MBOX, ZIP),
            # others return a single string.
            result = processor.extract_text(full_path)
            if isinstance(result, str):
                if result.strip():
                    text_found = True
                    self.process_text(
                        result,
                        full_path,
                        _deadline=deadline,
                        error_callback=report_error,
                        _diagnostic_path=diagnostic_path if is_msg else None,
                    )
            else:
                # Iterator-based processor (PDF, SQLite, MBOX, ZIP)
                for text_chunk in result:
                    if deadline and time.monotonic() > deadline:
                        self._runtime.logger.warning(
                            self._runtime._(
                                "Per-file timeout (%ss) reached during text extraction: %s"
                            ),
                            file_timeout,
                            diagnostic_path,
                        )
                        report_error(_TIMEOUT_ERROR, full_path)
                        break
                    if text_chunk.strip():
                        text_found = True
                        self.process_text(
                            text_chunk,
                            full_path,
                            _deadline=deadline,
                            error_callback=report_error,
                            _diagnostic_path=diagnostic_path if is_msg else None,
                        )

            if self._runtime.verbose and not reported:
                self._runtime.logger.debug(f"Successfully processed: {diagnostic_path}")

            if reported:
                return outcome(FileStatus.PARTIAL)
            if not text_found and not _is_blank_file(full_path):
                return outcome(FileStatus.NO_TEXT)
            return outcome(FileStatus.COMPLETE)

        except docx.opc.exceptions.PackageNotFoundError:
            error_msg = "DOCX Empty Or Protected"
        except UnicodeDecodeError:
            error_msg = "Unicode Decode Error"
        except PermissionError:
            error_msg = "Permission denied"
        except FileNotFoundError:
            error_msg = "File not found"
        except Exception as excpt:
            error_msg = f"Unexpected error: {type(excpt).__name__}"
            if not is_msg and not local_image:
                error_msg += f": {excpt}"
            self._runtime.logger.error(
                "%s: %s",
                scan_error_label(error_msg, self._runtime._),
                diagnostic_path,
                exc_info=self._runtime.verbose and not is_msg and not local_image,
            )
            return fail(error_msg)

        self._runtime.logger.warning(
            "%s: %s", scan_error_label(error_msg, self._runtime._), diagnostic_path
        )
        return fail(error_msg)

    def _process_image(
        self,
        path: str,
        ext: str,
        deadline: float | None,
        report_error: Callable[[str, str], None],
    ) -> None:
        if not any(engine.name in _LOCAL_TEXT_ENGINES for engine in self.engines):
            skip_counters.record_skip("image_no_local_text_engine")
        signals = image_privacy.signals(Path(path), ext, self._scan, deadline)
        for index, signal in enumerate(signals):
            if index >= 1024:
                skip_counters.record_skip("image_signal_limit")
                break
            if deadline is not None and time.monotonic() >= deadline:
                report_error(_TIMEOUT_ERROR, path)
                break
            if len(signal.text) > image_privacy.MAX_TEXT:
                skip_counters.record_skip("image_text_limit")
            text = signal.text[: image_privacy.MAX_TEXT]
            if not signal.label:
                self.process_text(
                    text,
                    path,
                    _deadline=deadline,
                    error_callback=report_error,
                    _diagnostic_path="<IMAGE>",
                    _image_metadata=signal.metadata,
                )
                continue
            result = DetectionResult(
                text,
                signal.label,
                engine_name="image-privacy",
                metadata=signal.metadata,
            )
            self.match_container.add_detection_results(
                [result],
                path,
                deadline=deadline,
                on_whitelist_error=lambda reason: report_error(reason, path),
            )
            if self.statistics:
                with self._process_lock:
                    self.statistics.add_match(engine=result.engine_name)

    def _vector_triage_pass(self, text: str) -> bool:
        """Return True if the vector engine detects a PII signal in *text*.

        Used as a cheap pre-filter when ``config.use_vector_triage`` is True.
        If the vector engine is not available the method returns True so that
        other engines are not inadvertently skipped.
        """
        for engine in self.engines:
            if engine.name == "vector-search":
                return engine.triage_pass(text)  # type: ignore[attr-defined]
        # Vector engine not loaded – be conservative and let others run
        return True

    def finalize(self) -> None:
        """Run post-scan finalisation for all engines that support it.

        Currently used by VectorEngine to persist the FAISS index when
        ``--vector-save-index`` is configured.
        """
        for engine in self.engines:
            if hasattr(engine, "finalize"):
                try:
                    engine.finalize()
                except Exception as exc:
                    self._runtime.logger.warning(
                        self._runtime._("Engine '%s' finalize error: %s"),
                        engine.name,
                        exc,
                    )

    def _add_error(
        self,
        msg: str,
        path: str,
        error_callback: Callable[[str, str], None] | None = None,
    ) -> None:
        """Add an error message.

        Args:
            msg: Error message
            path: File path where error occurred
            error_callback: Optional callback function for error reporting
        """
        if error_callback:
            error_callback(msg, path)
