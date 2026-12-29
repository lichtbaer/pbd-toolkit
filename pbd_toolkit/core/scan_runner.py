"""Shared scan orchestration service used by both the CLI and the REST API.

``ScanRunner`` owns the scan pipeline: building the match container, statistics,
application context, running the scanner/processor (including concurrency),
post-scan finalisation, analytics completion, output writing, and computing the
exit-code decision.  It deliberately performs **no** presentation: it never calls
``typer.echo`` / ``typer.Exit`` and never prints a console summary.  Callers
(``pbd_toolkit/core/cli.py`` and ``pbd_toolkit/api/scanner_service.py``) supply a fully-built
:class:`~pbd_toolkit.core.config.Config` plus runtime/output options via :class:`ScanRequest`
and receive a :class:`ScanRunResult` they can present or persist as they see fit.

Post-scan *side effects* (redaction, pseudonymisation, webhook) are driven by
the caller, not the runner: :class:`ScanRunResult` exposes ``matches_by_file``
/ ``file_risk_scores`` / ``severity_counts`` so callers can hand the result to
the independently testable handlers in ``pbd_toolkit/core/post_scan.py`` (issue #80)
without re-plumbing scan internals.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, TextIO

import typer

from pbd_toolkit.core import constants, scan_reporting
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.context import ApplicationContext
from pbd_toolkit.core.coverage import FileOutcome, FileStatus, ScanCoverage
from pbd_toolkit.core.exceptions import ModelError
from pbd_toolkit.core.llm_endpoints import remote_destinations
from pbd_toolkit.core.matches import PiiMatch, PiiMatchContainer
from pbd_toolkit.core.processor import TextProcessor
from pbd_toolkit.core.regex_runtime import regex_session
from pbd_toolkit.core.scan_options import ScanOptions
from pbd_toolkit.core.scanner import FileInfo, FileScanner
from pbd_toolkit.core.statistics import Statistics
from pbd_toolkit.core.statistics_aggregator import StatisticsAggregator
from pbd_toolkit.core.writers import OutputWriter
from pbd_toolkit.file_processors.msg_processor import MsgProcessor

if TYPE_CHECKING:
    from pbd_toolkit.core.engines.registry import EngineRegistryLike
    from pbd_toolkit.core.protocols import AnalyticsStoreProtocol, CsvRowWriter
    from pbd_toolkit.file_processors.registry import FileProcessorRegistryLike

_SEVERITY_LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


@dataclass
class ScanRequest:
    """Explicit, typed input to :meth:`ScanRunner.run`.

    Both front ends use ``from_options`` to keep runtime controls in sync with
    the resolved settings passed to ``Config.from_options``.
    """

    # Core, already-built objects.
    config: Config
    logger: logging.Logger
    translate_func: Callable[[str], str] = field(default=lambda x: x)

    # Output wiring (caller builds the writer via ``create_output_writer``).
    output_writer: OutputWriter | None = None
    output_format: str = "csv"
    output_file_path: str | None = None
    output_dir: str | None = None
    outslug: str | None = None
    csv_writer: CsvRowWriter | None = None
    csv_file_handle: TextIO | None = None

    # PiiMatchContainer construction flags.
    enable_deduplication: bool = False
    enable_confidence_fusion: bool = False
    validate_structured_findings: bool = True
    min_confidence: float = 0.0

    # Concurrency (issue #79): explicit worker count; API forces 1.
    worker_count: int = 1

    # Incremental cache.
    incremental: bool = False
    cache_path: str | None = None
    require_cache: bool = False  # API jobs must not silently run in a different mode.

    # Statistics aggregator.
    statistics_mode: bool = False
    statistics_strict: bool = False
    statistics_output: str | None = None

    # Analytics: the runner stores the result; the caller creates and closes the
    # store and records failures.
    analytics_store: AnalyticsStoreProtocol | None = None
    analytics_session_id: str | None = None

    # CI/CD gate decision data.
    fail_on_severity: str | None = None
    fail_on_incomplete: bool = False

    # Registry injection (issue #78): pin the processor/engine set for this scan
    # instead of reading whatever the process-global registries look like at the
    # moment each file is dispatched. ``None`` keeps the global registries, which
    # is what the CLI wants (it registers once at import and never mutates them);
    # the API passes snapshots taken when its ``ScannerService`` was constructed.
    file_processor_registry: FileProcessorRegistryLike | None = None
    engine_registry: EngineRegistryLike | None = None

    @classmethod
    def from_options(
        cls,
        options: ScanOptions,
        *,
        config: Config,
        logger: logging.Logger,
        **services: Any,
    ) -> ScanRequest:
        """Wire shared scan controls once. Each caller supplies its own I/O and workers."""
        output = config.output
        return cls(
            config=config,
            logger=logger,
            output_format=options.output_format,
            enable_deduplication=options.deduplicate,
            enable_confidence_fusion=options.confidence_fusion,
            validate_structured_findings=options.structured_validation,
            min_confidence=output.min_confidence,
            incremental=options.incremental,
            cache_path=config.scan.cache_path,
            statistics_mode=options.statistics_mode,
            statistics_strict=options.statistics_strict,
            statistics_output=options.statistics_output,
            fail_on_severity=output.fail_on_severity,
            fail_on_incomplete=options.fail_on_incomplete,
            **services,
        )


@dataclass
class ScanRunResult:
    """Stable output of :meth:`ScanRunner.run`.

    Exposes summary data, the application context and live statistics.
    Pass ``context.for_reporting()`` to the presentation helpers.
    """

    # Raw scan statistics.
    total_files_found: int
    files_processed: int
    matches_found: int
    total_errors: int
    extension_counts: dict[str, int]
    duration_seconds: float

    # Findings summary.
    file_risk_scores: dict[str, str]
    matches_by_file: dict[str, list[PiiMatch]]
    severity_counts: dict[str, int]

    # Output.
    output_file_path: str | None
    statistics_output_path: str | None

    # Aggregated errors (type -> file list).
    errors: dict[str, list[str]]

    # Exit-code decision data — computed but NOT acted upon by the runner.
    findings_above_threshold: bool
    exit_code: int

    # Live objects for caller-side presentation / persistence.
    context: ApplicationContext
    statistics: Statistics

    # What was and was not read.
    coverage: ScanCoverage = field(default_factory=ScanCoverage)


class ScanRunner:
    """Owns the scan pipeline shared by the CLI and the REST API."""

    @staticmethod
    def _log_analysis_start(
        context: ApplicationContext, output_dir: str | None
    ) -> None:
        """Emit the informational analysis-start log lines.

        This is orchestration-level logging that previously lived inline in
        ``pbd_toolkit/core/cli.py``.  It uses ``logger.info``/``logger.debug`` (never
        ``typer``) so it stays presentation-neutral and shared by all callers.
        """
        logger = context.logger
        scan = context.config.scan
        engine = context.config.engine
        logger.info(context._("Analysis"))
        logger.info("====================\n")
        logger.info(
            context._("Analysis started at {}\n").format(context.statistics.start_time)
        )

        if engine.use_regex:
            logger.info(context._("Regex-based search is active."))
        else:
            logger.info(context._("Regex-based search is *not* active."))

        if engine.use_ner:
            logger.info(context._("AI-based search is active."))
            if engine.verbose:
                logger.debug(f"NER Model: {constants.NER_MODEL_NAME}")
                logger.debug(f"NER Threshold: {engine.ner_threshold}")
                logger.debug(f"NER Labels: {engine.ner_labels}")
        else:
            logger.info(context._("AI-based search is *not* active."))

        for content, host in remote_destinations(engine):
            if content == "images":
                logger.warning(context._("Scanned images will be sent to %s"), host)
            else:
                logger.warning(context._("Scanned text will be sent to %s"), host)

        if engine.verbose:
            logger.debug(f"Search path: {scan.path}")
            logger.debug(f"Output directory: {output_dir}")
            if scan.whitelist_path:
                logger.debug(f"Whitelist file: {scan.whitelist_path}")
                logger.debug(
                    f"Whitelist entries: {len(context.match_container.whitelist)}"
                )

        logger.info("\n")

    @regex_session()
    def run(self, request: ScanRequest) -> ScanRunResult:
        """Execute a complete scan and return decision data (never raises ``typer.Exit``).

        Raises:
            ModelError: If a requested detection engine is not available.
        """
        config = request.config
        scan = config.scan
        engine = config.engine
        output = config.output
        runtime = config.runtime
        logger = request.logger

        # --- Match container ---------------------------------------------------
        pmc = PiiMatchContainer(
            enable_deduplication=request.enable_deduplication
            or request.enable_confidence_fusion,
            enable_confidence_fusion=request.enable_confidence_fusion,
            validate_structured_findings=request.validate_structured_findings,
            min_confidence=request.min_confidence,
            min_severity=output.min_severity,
            dedup_max_entries=output.dedup_max_entries,
            max_whitelist_regex_len=scan.max_whitelist_regex_len,
        )
        pmc.set_csv_writer(request.csv_writer)
        pmc.set_output_format(request.output_format)
        pmc.set_output_writer(request.output_writer)

        # --- Statistics --------------------------------------------------------
        statistics = Statistics()
        statistics.start()

        statistics_aggregator: StatisticsAggregator | None = None
        if request.statistics_mode:
            statistics_aggregator = StatisticsAggregator(
                strict=request.statistics_strict
            )

        # --- Application context ----------------------------------------------
        context = ApplicationContext(
            config=config,
            logger=logger,
            statistics=statistics,
            match_container=pmc,
            output_writer=request.output_writer,
            translate_func=request.translate_func,
            csv_writer=request.csv_writer,
            csv_file_handle=request.csv_file_handle,
            output_format=request.output_format,
            output_file_path=request.output_file_path,
        )

        # --- Whitelist ---------------------------------------------------------
        import os

        if scan.whitelist_path and os.path.isfile(scan.whitelist_path):
            with open(scan.whitelist_path, encoding="utf-8") as file:
                pmc.whitelist = file.read().splitlines()
            pmc._compile_whitelist_pattern()

        # --- Analysis header logging (informational, mirrors legacy CLI) ------
        self._log_analysis_start(context, request.output_dir)

        coverage = context.coverage

        # --- Error tracking ----------------------------------------------------
        errors: dict[str, list[str]] = {}
        _error_lock = threading.Lock()

        def add_error(msg: str, path: str) -> None:
            with _error_lock:
                errors.setdefault(msg, []).append(path)

        # --- Incremental cache -------------------------------------------------
        scan_cache = None
        if request.incremental and engine.vector_save_index:
            # The saved index must contain every file, also unchanged ones.
            logger.warning(
                context._(
                    "Incremental scanning is ignored because a vector index is saved"
                )
            )
        elif request.incremental:
            from pbd_toolkit.core.scan_cache import ScanCache, scan_fingerprint

            _cache_path = request.cache_path or os.path.join(
                request.output_dir or ".", ".pbd_scan_cache.db"
            )
            scan_cache = ScanCache(
                cache_path=_cache_path,
                logger=logger,
                fingerprint=scan_fingerprint(
                    config,
                    whitelist=pmc.whitelist,
                    min_confidence=request.min_confidence,
                    validate_structured_findings=request.validate_structured_findings,
                ),
            )
            if request.require_cache and not scan_cache.available:
                raise RuntimeError("Incremental scan cache unavailable")
            _cache_stats = scan_cache.stats()
            logger.info(
                context._("Incremental scanning enabled. Cache: %s (%s entries)"),
                _cache_path,
                _cache_stats["total_entries"],
            )

        # --- Processor + scanner ----------------------------------------------
        text_processor = TextProcessor(
            config,
            pmc,
            statistics=statistics,
            file_processor_registry=request.file_processor_registry,
            engine_registry=request.engine_registry,
        )
        if text_processor.unavailable_engines:
            # Scanning without a requested engine would report its data types as
            # absent. The registry has already logged the reason for each engine.
            if scan_cache is not None:
                scan_cache.close()
            raise ModelError(
                "Requested detection engine(s) not available: "
                + ", ".join(text_processor.unavailable_engines)
            )
        scanner = FileScanner(
            scan,
            runtime=runtime,
            file_processor_registry=request.file_processor_registry,
        )

        worker_count = max(1, int(request.worker_count))
        _stats_lock = threading.Lock()
        diagnostic_paths: dict[str, str] = {}

        def _process_file_impl(file_info: FileInfo) -> None:
            selected = text_processor.file_processor_registry.get_processor(
                file_info.extension, file_info.path, file_info.mime_type or ""
            )
            if isinstance(selected, MsgProcessor):
                with _stats_lock:
                    diagnostic_paths[file_info.path] = "<MSG>"
            if scan_cache is not None and scan_cache.is_unchanged(file_info.path):
                if runtime.verbose:
                    logger.debug(
                        "Incremental: skipping unchanged file %s",
                        diagnostic_paths.get(file_info.path, file_info.path),
                    )
                with _stats_lock:
                    statistics.files_unchanged += 1
                outcome = FileOutcome(FileStatus.UNCHANGED)
            else:
                state = scan_cache.file_state(file_info.path) if scan_cache else None
                outcome = text_processor.analyse_file(
                    file_info, error_callback=add_error
                )
                # Files with findings are scanned again next time, so that every
                # report and gate sees them and the cache holds no PII.
                if (
                    scan_cache is not None
                    and state is not None
                    and outcome.status is FileStatus.COMPLETE
                    and not pmc.has_matches(file_info.path)
                ):
                    scan_cache.mark_scanned(file_info.path, state)

            coverage.record(file_info.path, file_info.extension, outcome)

            if statistics_aggregator and outcome.status is not FileStatus.UNSUPPORTED:
                with _stats_lock:
                    statistics_aggregator.add_file_scanned(
                        file_info.path, was_analyzed=True
                    )
                    if engine.use_regex:
                        statistics_aggregator.add_file_processed(
                            file_info.path, "regex"
                        )
                    if engine.use_ner:
                        statistics_aggregator.add_file_processed(
                            file_info.path, "gliner"
                        )
                    if engine.use_spacy_ner:
                        statistics_aggregator.add_file_processed(
                            file_info.path, "spacy-ner"
                        )
                    if engine.use_pydantic_ai:
                        statistics_aggregator.add_file_processed(
                            file_info.path, "pydantic-ai"
                        )

        executor = None
        if worker_count <= 1:

            def process_file(file_info: FileInfo) -> object:
                _process_file_impl(file_info)
                return None
        else:
            import concurrent.futures

            executor = concurrent.futures.ThreadPoolExecutor(max_workers=worker_count)

            def process_file(file_info: FileInfo) -> object:
                return executor.submit(_process_file_impl, file_info)

        # --- Scan --------------------------------------------------------------
        try:
            scan_result = scanner.scan(
                path=scan.path,
                file_callback=process_file,
                stop_count=scan.stop_count,
            )
        finally:
            if executor is not None:
                try:
                    executor.shutdown(wait=True)
                except Exception as exc:
                    logger.warning(
                        context._("Error shutting down scan worker pool: %s"), exc
                    )
            if scan_cache is not None:
                scan_cache.close()

        # --- Post-scan finalisation -------------------------------------------
        text_processor.finalize()

        # The scanner also passes on images that no selected engine can analyse.
        files_processed = scan_result.files_processed - coverage.count(
            FileStatus.UNSUPPORTED
        )
        coverage.add_unsupported(scan_result.unsupported_extensions.items())
        coverage.add_count(FileStatus.EXCLUDED, scan_result.excluded_files)
        coverage.unreadable_directories = scan_result.unreadable_directories
        coverage.stopped_early = scan_result.stopped_early
        # Files the scanner rejected or whose processing crashed. Errors of files that
        # were processed are not in this list; they were recorded above.
        failed_paths = {p for paths in scan_result.errors.values() for p in paths}
        failed_paths.difference_update(scan_result.unreadable_directories)
        coverage.add_count(FileStatus.FAILED, len(failed_paths))

        statistics.update_from_scan_result(
            total_files=scan_result.total_files_found,
            files_processed=files_processed,
            extension_counts=scan_result.extension_counts,
            errors=scan_result.errors,
        )

        for error_type, file_list in scan_result.errors.items():
            errors.setdefault(error_type, []).extend(file_list)

        # Before the analytics session is finalised, so that it stores this count.
        statistics.total_errors = sum(len(v) for v in errors.values())
        statistics.matches_found = len(pmc.pii_matches)

        file_risk_scores, matches_by_file = scan_reporting.compute_file_risk_scores(pmc)

        if statistics_aggregator:
            for match in pmc.pii_matches:
                statistics_aggregator.add_match(match)

        statistics.stop()

        reporting = context.for_reporting()
        scan_reporting.finalize_analytics(
            request.analytics_store, request.analytics_session_id, reporting, logger
        )

        scan_reporting.log_scan_results(
            reporting,
            errors,
            scan_result=scan_result,
            diagnostic_paths=diagnostic_paths,
        )

        # --- Output writing ----------------------------------------------------
        write_error_code = 0
        output_metadata = scan_reporting.build_output_metadata(
            reporting, errors, file_risk_scores, matches_by_file
        )
        try:
            scan_reporting.write_output(
                reporting, output_metadata, request.csv_file_handle
            )
        except typer.Exit as exc:
            # ``write_output`` raises ``typer.Exit`` on ``OutputError``.  The runner
            # must not surface CLI control flow — translate it into an exit code.
            write_error_code = getattr(exc, "exit_code", constants.EXIT_GENERAL_ERROR)
            logger.error(
                context._("Output writing failed (exit code %s)"), write_error_code
            )

        # --- Statistics output -------------------------------------------------
        statistics_output_path: str | None = None
        if statistics_aggregator is not None:
            statistics_output_path = request.statistics_output or (
                f"{request.output_dir or ''}{request.outslug or ''}_statistics.json"
            )
            scan_reporting.write_statistics_output(
                reporting,
                statistics_aggregator,
                statistics_output_path,
                request.outslug or "",
            )

        # --- Severity counts + CI/CD gate -------------------------------------
        severity_counts = {
            sev: sum(1 for m in pmc.pii_matches if m.severity == sev)
            for sev in _SEVERITY_LEVELS
        }

        findings_above_threshold = False
        if request.fail_on_severity:
            from pbd_toolkit.core.severity import _LEVEL_WEIGHT

            threshold_weight = _LEVEL_WEIGHT.get(request.fail_on_severity.upper(), 2)
            findings_above_threshold = any(
                _LEVEL_WEIGHT.get(m.severity or "", 0) >= threshold_weight
                for m in pmc.pii_matches
            )

        if write_error_code:
            exit_code = write_error_code
        elif findings_above_threshold:
            exit_code = constants.EXIT_FINDINGS_ABOVE_THRESHOLD
        elif request.fail_on_incomplete and not coverage.is_complete:
            exit_code = constants.EXIT_SCAN_INCOMPLETE
        else:
            exit_code = constants.EXIT_SUCCESS

        return ScanRunResult(
            total_files_found=statistics.total_files_found,
            files_processed=statistics.files_processed,
            matches_found=statistics.matches_found,
            total_errors=statistics.total_errors,
            extension_counts=dict(statistics.extension_counts),
            duration_seconds=statistics.duration_seconds,
            file_risk_scores=file_risk_scores,
            matches_by_file=matches_by_file,
            severity_counts=severity_counts,
            output_file_path=request.output_file_path,
            statistics_output_path=statistics_output_path,
            errors=errors,
            findings_above_threshold=findings_above_threshold,
            exit_code=exit_code,
            context=context,
            statistics=statistics,
            coverage=coverage,
        )
