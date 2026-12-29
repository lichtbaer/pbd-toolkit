import argparse
import datetime
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pbd_toolkit.core import constants
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.config_loader import ConfigLoader
from pbd_toolkit.core.private_files import PrivateFileHandler
from pbd_toolkit.core.scan_options import ScanOptions
from pbd_toolkit.core.writers import OutputWriter, create_output_writer

""" Setup language handling by referring to the environment variable LANGUAGE and loading the corresponding
    locales file. """


def __setup_lang() -> Callable[[str], str]:
    """Initialize internationalization based on LANGUAGE environment variable.

    Deprecated: use :func:`pbd_toolkit.core.i18n.get_translator` directly. Kept as a
    thin delegate so existing call sites keep working unchanged.

    Returns:
        Translation function
    """
    from pbd_toolkit.core.i18n import get_translator

    return get_translator()


""" Setup CLI argument parsing. """


def __setup_args(translate_func: Callable[[str], str]) -> argparse.Namespace:
    """Parse command line arguments.

    Args:
        translate_func: Translation function for help texts

    Returns:
        Parsed arguments
    """
    parser = argparse.ArgumentParser(
        prog=translate_func("pbD Toolkit"),
        description=translate_func(
            "Scan directories for personally identifiable information"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    # Version
    parser.add_argument(
        "--version", "-V", action="version", version=f"%(prog)s {constants.VERSION}"
    )

    # Required arguments
    parser.add_argument(
        "--path",
        action="store",
        required=True,
        help=translate_func("Root directory under which to recursively search for PII"),
    )

    # Analysis methods (at least one required, validated later)
    parser.add_argument(
        "--regex",
        action="store_true",
        help=translate_func("Use regular expressions for analysis"),
    )
    parser.add_argument(
        "--ner",
        action="store_true",
        help=translate_func(
            "Use AI-based Named Entity Recognition for analysis (GLiNER)"
        ),
    )

    # Additional NER engines
    parser.add_argument(
        "--spacy-ner",
        action="store_true",
        help=translate_func("Use spaCy NER models for detection"),
    )
    parser.add_argument(
        "--spacy-model",
        default=ScanOptions.spacy_model,
        choices=["de_core_news_sm", "de_core_news_md", "de_core_news_lg"],
        help=translate_func("spaCy model to use (default: de_core_news_lg)"),
    )

    # LLM engines
    parser.add_argument(
        "--ollama",
        action="store_true",
        help=translate_func("Use Ollama LLM for detection"),
    )
    parser.add_argument(
        "--ollama-url",
        default=ScanOptions.ollama_url,
        help=translate_func("Ollama API base URL (default: http://localhost:11434)"),
    )
    parser.add_argument(
        "--ollama-model",
        default=ScanOptions.ollama_model,
        help=translate_func("Ollama model to use (default: llama3.2)"),
    )

    parser.add_argument(
        "--openai-compatible",
        action="store_true",
        help=translate_func("Use OpenAI-compatible API for detection"),
    )
    parser.add_argument(
        "--openai-api-base",
        default=ScanOptions.openai_api_base,
        help=translate_func("OpenAI-compatible API base URL"),
    )
    parser.add_argument(
        "--openai-api-key",
        help=translate_func("OpenAI API key (or set OPENAI_API_KEY env var)"),
    )
    parser.add_argument(
        "--openai-model",
        default=ScanOptions.openai_model,
        help=translate_func("OpenAI model to use (default: gpt-4o-mini)"),
    )

    # Multimodal image detection
    parser.add_argument(
        "--multimodal",
        action="store_true",
        help=translate_func("Use multimodal models for image PII detection"),
    )
    parser.add_argument(
        "--multimodal-api-base",
        help=translate_func("Multimodal API base URL (defaults to --openai-api-base)"),
    )
    parser.add_argument(
        "--multimodal-api-key",
        help=translate_func(
            "Multimodal API key (defaults to --openai-api-key or OPENAI_API_KEY)"
        ),
    )
    parser.add_argument(
        "--multimodal-model",
        default=ScanOptions.multimodal_model,
        help=translate_func("Multimodal model to use (default: gpt-4-vision-preview)"),
    )
    parser.add_argument(
        "--multimodal-timeout",
        type=int,
        default=ScanOptions.multimodal_timeout,
        help=translate_func("Multimodal API timeout in seconds (default: 60)"),
    )

    # PydanticAI unified engine (replaces ollama, openai-compatible, multimodal)
    parser.add_argument(
        "--pydantic-ai",
        action="store_true",
        help=translate_func(
            "Use PydanticAI unified LLM engine (recommended, replaces --ollama, --openai-compatible, --multimodal)"
        ),
    )
    parser.add_argument(
        "--pydantic-ai-provider",
        choices=["ollama", "openai", "anthropic"],
        default=ScanOptions.pydantic_ai_provider,
        help=translate_func("LLM provider for PydanticAI (default: openai)"),
    )
    parser.add_argument(
        "--pydantic-ai-model",
        help=translate_func(
            "Model name for PydanticAI (auto-determined from provider if not specified)"
        ),
    )
    parser.add_argument(
        "--pydantic-ai-api-key",
        help=translate_func(
            "API key for PydanticAI (or use provider-specific env vars)"
        ),
    )
    parser.add_argument(
        "--pydantic-ai-base-url",
        help=translate_func("Base URL for PydanticAI (for custom endpoints)"),
    )

    # Vector search engine
    parser.add_argument(
        "--vector-search",
        action="store_true",
        help=translate_func(
            "Use vector-based semantic similarity for PII detection "
            "(requires: pip install sentence-transformers)"
        ),
    )
    parser.add_argument(
        "--vector-triage",
        action="store_true",
        help=translate_func(
            "Use vector search as a pre-filter: only chunks with a PII signal "
            "are forwarded to other engines (saves LLM API calls)"
        ),
    )
    parser.add_argument(
        "--vector-model",
        default=ScanOptions.vector_model,
        help=translate_func(
            "Sentence-transformers model for vector search "
            "(default: all-MiniLM-L6-v2). "
            "Use 'paraphrase-multilingual-MiniLM-L12-v2' for better DE/EN support."
        ),
    )
    parser.add_argument(
        "--vector-threshold",
        type=float,
        default=ScanOptions.vector_threshold,
        help=translate_func(
            "Cosine similarity threshold for vector PII detection (default: 0.75). "
            "Lower values increase recall at the cost of more false positives."
        ),
    )
    parser.add_argument(
        "--vector-save-index",
        help=translate_func(
            "Path prefix to save the FAISS document index after scanning "
            "(e.g. ./output/my_index). Enables cross-document analysis."
        ),
    )
    parser.add_argument(
        "--vector-load-index",
        help=translate_func(
            "Path prefix of a previously saved FAISS index to load before scanning."
        ),
    )

    # File type detection
    parser.add_argument(
        "--use-magic-detection",
        action="store_true",
        help=translate_func(
            "Enable file type detection using magic numbers (file headers)"
        ),
    )
    parser.add_argument(
        "--magic-fallback",
        action="store_true",
        default=ScanOptions.magic_fallback,
        help=translate_func(
            "Use magic detection as fallback when extension doesn't match (default: True)"
        ),
    )

    # Optional arguments
    parser.add_argument(
        "--outname",
        action="store",
        help=translate_func(
            "Optional parameter; string which to include in the file name of all output files"
        ),
    )
    parser.add_argument(
        "--whitelist",
        action="store",
        help=translate_func(
            "Optional parameter; relative path to a text file containing one string per line. These strings will be matched against potential findings to exclude them from the output."
        ),
    )
    parser.add_argument(
        "--stop-count",
        action="store",
        type=int,
        help=translate_func("Optional parameter; stop analysis after N files"),
    )
    parser.add_argument(
        "--output-dir",
        action="store",
        default=ScanOptions.output_dir,
        help=translate_func("Directory for output files (default: ./output/)"),
    )
    parser.add_argument(
        "--format",
        choices=["csv", "csv-raw", "json", "xlsx"],
        default=ScanOptions.format,
        help=translate_func(
            "Findings format (default csv). Use csv-raw only for machine imports, never for spreadsheets."
        ),
    )
    parser.add_argument(
        "--summary-format",
        choices=["human", "json"],
        default=ScanOptions.summary_format,
        help=translate_func(
            "Format for summary output (default: human). Use 'json' for machine-readable output."
        ),
    )
    parser.add_argument(
        "--no-header",
        action="store_true",
        help=translate_func(
            "Omit the findings header in CSV, raw CSV and XLSX reports."
        ),
    )

    # Output options
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help=translate_func("Enable verbose output with detailed logging"),
    )
    parser.add_argument(
        "--quiet",
        "-q",
        action="store_true",
        help=translate_func("Suppress all output except errors"),
    )

    parser.add_argument(
        "--config",
        type=Path,
        help=translate_func(
            "Path to configuration file (YAML or JSON). CLI arguments override config file values."
        ),
    )

    args = parser.parse_args()

    # Load config file if provided
    if args.config:
        try:
            config_data = ConfigLoader.load_config(args.config)
            args = ConfigLoader.merge_with_args(config_data, args)
        except (ValueError, FileNotFoundError, PermissionError) as e:
            parser.error(f"Configuration file error: {e}")

    args.format = args.format or "csv"
    return args


""" Setup logging.

    Logs are written to the output/ directory with the same name prefix as the findings file.
    Also outputs to console if verbose mode is enabled. """


def __setup_logger(
    args: argparse.Namespace | ScanOptions | None,
    outslug: str = "",
    output_dir: str | None = None,
) -> logging.Logger:
    """Setup logging.

    Args:
        args: Parsed command line arguments
        outslug: Slug for log file name

    Returns:
        Logger instance
    """
    # Determine log level based on verbose and quiet flags
    if args and args.quiet:
        log_level = logging.ERROR  # Only errors in quiet mode
    elif args and args.verbose:
        log_level = logging.DEBUG
    else:
        log_level = logging.INFO

    # Create formatter with timestamp, level, and message
    formatter = logging.Formatter(
        "%(asctime)s - %(levelname)s - %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    # Resolve output directory (avoid mutating global constants).
    resolved_output_dir = (
        output_dir
        or (getattr(args, "output_dir", None) if args else None)
        or constants.OUTPUT_DIR
    )
    if not resolved_output_dir.endswith(os.sep):
        resolved_output_dir += os.sep

    # File handler for log file
    file_handler = PrivateFileHandler(
        resolved_output_dir + outslug + "_log.txt", encoding="utf-8"
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)

    # Console handler for verbose output
    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)

    # Configure root logger
    logger = logging.getLogger(__package__)
    logger.setLevel(log_level)
    logger.addHandler(file_handler)

    # Add console handler in verbose mode, or if not in quiet mode
    if args:
        if args.verbose:
            logger.addHandler(console_handler)
        elif not args.quiet:
            # In normal mode, show INFO and above
            console_handler.setLevel(logging.INFO)
            logger.addHandler(console_handler)

    return logger


""" Run all setup routines.

    Returns:
        Tuple of (args, logger, translate_func, output_writer, output_file_path)
    """


def __check_telemetry_settings() -> None:
    """Check and configure telemetry settings for privacy.

    Disables telemetry in dependencies to ensure privacy compliance.
    This function sets environment variables that disable telemetry
    in HuggingFace Hub, PyTorch, and other dependencies.
    """
    # Disable HuggingFace telemetry
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

    # Disable PyTorch telemetry (if PyTorch is used)
    os.environ.setdefault("TORCH_DISABLE_TELEMETRY", "1")

    # Note: tqdm telemetry is disabled by default in recent versions
    # For additional privacy, users can set TQDM_DISABLE_TELEMETRY=1


def setup() -> tuple[
    argparse.Namespace,
    logging.Logger,
    Callable[[str], str],
    OutputWriter | None,
    str,
]:
    """Setup application: parse arguments, setup logging, create output writer.

    .. deprecated::
        This legacy argparse-based setup is deprecated. Use the Typer-based CLI
        via ``pbd_toolkit.core.cli`` instead (``pbd-toolkit scan ...``). This function will
        be removed in a future release.

    Returns:
        Tuple of (args, logger, translate_func, output_writer, output_file_path)
    """
    import warnings

    warnings.warn(
        "cli_setup.setup() is deprecated. Use the Typer-based CLI (core.cli) instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    # Disable telemetry in dependencies for privacy
    __check_telemetry_settings()

    translate_func = __setup_lang()
    args = __setup_args(translate_func)

    # construct name for output files. Default is date/time, optionally with the value from args.outname
    outslug: str = datetime.datetime.now().strftime("%Y-%m-%d %H-%M-%S")

    if args.outname is not None:
        # Sanitize outname: remove path separators and other characters that
        # could cause the output file to be written outside the output directory.
        import re as _re

        safe_outname = _re.sub(r"[/\\<>:\"|?*\x00-\x1f]", "_", args.outname)
        outslug += " " + safe_outname

    # Get output directory from args or use default
    output_dir = (
        args.output_dir
        if args and hasattr(args, "output_dir")
        else constants.OUTPUT_DIR
    )
    # Ensure output directory ends with separator
    if not output_dir.endswith(os.sep):
        output_dir += os.sep

    # Ensure output directory exists
    os.makedirs(output_dir, exist_ok=True)

    # Get output format from args
    output_format = args.format if args and hasattr(args, "format") else "csv"

    # Determine file extension and create output file path
    extension_map = {"csv": ".csv", "csv-raw": ".csv", "json": ".json", "xlsx": ".xlsx"}
    extension = extension_map.get(output_format, ".csv")
    output_file_path = output_dir + outslug + "_findings" + extension

    # Create output writer
    include_header = not (args and hasattr(args, "no_header") and args.no_header)
    output_writer = create_output_writer(
        output_format, output_file_path, include_header=include_header
    )

    logger = __setup_logger(args, outslug=outslug, output_dir=output_dir)

    return (args, logger, translate_func, output_writer, output_file_path)


def create_config(
    args: argparse.Namespace,
    logger: logging.Logger,
    csv_writer: Any,
    csv_file_handle: Any,
    translate_func: Callable[[str], str],
) -> Config:
    """Create Config object from setup.

    Args:
        args: Parsed command line arguments
        logger: Logger instance
        csv_writer: CSV writer instance
        csv_file_handle: CSV file handle
        translate_func: Translation function

    Returns:
        Config instance with all dependencies injected
    """
    from pbd_toolkit.core.config import Config

    return Config.from_args(
        args=args,
        logger=logger,
        csv_writer=csv_writer,
        csv_file_handle=csv_file_handle,
        translate_func=translate_func,
    )
