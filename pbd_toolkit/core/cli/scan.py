"""The ``scan`` command and its adapter to the shared scan runner."""

import contextlib
import os
from pathlib import Path

import typer

from pbd_toolkit.core import bootstrap, constants, i18n
from pbd_toolkit.core.cli import engine_params, scan_params
from pbd_toolkit.core.cli.app import app
from pbd_toolkit.core.cli.common import (
    build_config,
    prepare_output,
    resolve_scan_options,
)
from pbd_toolkit.core.cli.scan_results import present_results
from pbd_toolkit.core.scan_options import ScanOptions


def _worker_count(args: ScanOptions) -> int:
    """Map the CLI mode to a worker budget. The runner owns the executor."""
    if args.jobs:
        return max(1, int(args.jobs))
    mode = (args.mode or "balanced").lower()
    if mode == "safe":
        return 1
    cpu_count = os.cpu_count() or 4
    if mode == "fast":
        return min(32, max(2, cpu_count * 4))
    return max(1, cpu_count)


@app.command()
def scan(
    ctx: typer.Context,
    path: str | None = scan_params.path,
    path_opt: str | None = scan_params.path_opt,
    regex: bool = engine_params.regex,
    ner: bool = engine_params.ner,
    spacy_ner: bool = engine_params.spacy_ner,
    spacy_model: str = engine_params.spacy_model,
    ollama: bool = engine_params.ollama,
    ollama_url: str = engine_params.ollama_url,
    ollama_model: str = engine_params.ollama_model,
    openai_compatible: bool = engine_params.openai_compatible,
    openai_api_base: str = engine_params.openai_api_base,
    openai_api_key: str | None = engine_params.openai_api_key,
    openai_model: str = engine_params.openai_model,
    multimodal: bool = engine_params.multimodal,
    multimodal_api_base: str | None = engine_params.multimodal_api_base,
    multimodal_api_key: str | None = engine_params.multimodal_api_key,
    multimodal_model: str = engine_params.multimodal_model,
    multimodal_timeout: int = engine_params.multimodal_timeout,
    pydantic_ai: bool = engine_params.pydantic_ai,
    pydantic_ai_provider: str = engine_params.pydantic_ai_provider,
    pydantic_ai_model: str | None = engine_params.pydantic_ai_model,
    pydantic_ai_api_key: str | None = engine_params.pydantic_ai_api_key,
    pydantic_ai_base_url: str | None = engine_params.pydantic_ai_base_url,
    vector_search: bool = engine_params.vector_search,
    vector_triage: bool = engine_params.vector_triage,
    vector_model: str = engine_params.vector_model,
    vector_threshold: float = engine_params.vector_threshold,
    vector_save_index: str | None = engine_params.vector_save_index,
    vector_load_index: str | None = engine_params.vector_load_index,
    vector_index_no_text: bool = engine_params.vector_index_no_text,
    vector_custom_exemplars: str | None = engine_params.vector_custom_exemplars,
    image_privacy: bool = engine_params.image_privacy,
    image_ocr: bool = engine_params.image_ocr,
    image_faces: bool = engine_params.image_faces,
    image_raw_size: str | None = engine_params.image_raw_size,
    use_magic_detection: bool = scan_params.use_magic_detection,
    magic_fallback: bool = scan_params.magic_fallback,
    outname: str | None = scan_params.outname,
    whitelist: str | None = scan_params.whitelist,
    stop_count: int | None = scan_params.stop_count,
    output_dir: str = scan_params.output_dir,
    format: str | None = scan_params.format,
    summary_format: str = scan_params.summary_format,
    mode: str = scan_params.mode,
    jobs: int | None = scan_params.jobs,
    no_header: bool = scan_params.no_header,
    deduplicate: bool = scan_params.deduplicate,
    confidence_fusion: bool = scan_params.confidence_fusion,
    structured_validation: bool = scan_params.structured_validation,
    text_chunk_size: int = scan_params.text_chunk_size,
    text_chunk_overlap: int = scan_params.text_chunk_overlap,
    statistics_mode: bool = scan_params.statistics_mode,
    statistics_strict: bool = scan_params.statistics_strict,
    statistics_output: str | None = scan_params.statistics_output,
    min_confidence: float = scan_params.min_confidence,
    context_chars: int = scan_params.context_chars,
    redact: bool = scan_params.redact,
    redact_dir: str | None = scan_params.redact_dir,
    pseudonymize: bool = scan_params.pseudonymize,
    pseudonymize_dir: str | None = scan_params.pseudonymize_dir,
    pseudonymize_key_file: str | None = scan_params.pseudonymize_key_file,
    webhook_url: str | None = scan_params.webhook_url,
    incremental: bool = scan_params.incremental,
    cache_path: str | None = scan_params.cache_path,
    verbose: bool = scan_params.verbose,
    quiet: bool = scan_params.quiet,
    config: Path | None = scan_params.config,
    analytics: bool = scan_params.analytics,
    analytics_db: str = scan_params.analytics_db,
    min_severity: str | None = scan_params.min_severity,
    fail_on_severity: str | None = scan_params.fail_on_severity,
    fail_on_incomplete: bool = scan_params.fail_on_incomplete,
    exclude: list[str] = scan_params.exclude,
    profile: str | None = scan_params.profile,
) -> None:
    """Scan directory for PII using specified detection methods.

    At least one detection method must be enabled (--regex, --ner, --spacy-ner,
    --ollama, --openai-compatible, --multimodal, or --pydantic-ai).
    """
    bootstrap.check_telemetry_settings()
    translate_func = bootstrap.setup_lang()
    args = resolve_scan_options(
        ctx,
        config=config,
        path_opt=path_opt,
        profile=profile,
        ollama=ollama,
        openai_compatible=openai_compatible,
        translate_func=translate_func,
    )
    paths = prepare_output(args)
    logger = bootstrap.setup_logger(
        args, outslug=paths.slug, output_dir=paths.directory
    )
    config_obj = build_config(args, logger, translate_func)

    # Writers open files immediately. Validate first so early exits cannot
    # leak a handle or leave a findings file for a scan that never started.
    from pbd_toolkit.core.writers import CsvWriter, create_output_writer

    output_writer = create_output_writer(
        args.output_format, paths.findings, include_header=not args.no_header
    )
    csv_writer = None
    csv_file_handle = None
    if isinstance(output_writer, CsvWriter):
        config_obj.csv_writer = csv_writer = output_writer.get_writer()
        config_obj.csv_file_handle = csv_file_handle = output_writer.file_handle

    # Analytics database (optional)
    analytics_store = None
    analytics_session_id = None
    if config_obj.output.analytics_enabled:
        db_path = config_obj.output.analytics_db_path
        try:
            from pbd_toolkit.analytics.store import AnalyticsStore

            analytics_store = AnalyticsStore(db_path=db_path, logger=logger)
            analytics_session_id = analytics_store.create_session(
                scan_path=config_obj.scan.path,
                config_summary=args.summary(),
                source="cli",
            )
            logger.info(translate_func("Analytics database enabled: %s") % db_path)
        except Exception as exc:
            logger.warning(
                translate_func("Failed to initialize analytics database: %s"), exc
            )

    from pbd_toolkit.core.exceptions import ModelError
    from pbd_toolkit.core.scan_runner import ScanRequest, ScanRunner

    try:
        run_result = ScanRunner().run(
            ScanRequest.from_options(
                args,
                config=config_obj,
                logger=logger,
                translate_func=translate_func,
                output_writer=output_writer,
                output_file_path=paths.findings,
                output_dir=paths.directory,
                outslug=paths.slug,
                csv_writer=csv_writer,
                csv_file_handle=csv_file_handle,
                worker_count=_worker_count(args),
                analytics_store=analytics_store,
                analytics_session_id=analytics_session_id,
            )
        )
    except ModelError as exc:
        # No scan took place: leave no empty findings file that looks like a result.
        output_writer.finalize()
        with contextlib.suppress(OSError):
            os.remove(paths.findings)
        if analytics_store is not None and analytics_session_id is not None:
            analytics_store.record_exception(analytics_session_id, exc)
        message = i18n.scan_error_label(str(exc), translate_func)
        logger.error("%s", message)
        typer.echo(
            translate_func("{}. The scan was not started.").format(message), err=True
        )
        raise typer.Exit(code=constants.EXIT_CONFIGURATION_ERROR) from exc
    except BaseException as exc:  # Also Ctrl+C
        if analytics_store is not None and analytics_session_id is not None:
            analytics_store.record_exception(analytics_session_id, exc)
        raise
    finally:
        if analytics_store is not None:
            analytics_store.close()

    present_results(run_result, args, config_obj, paths, translate_func)
