"""Resolve command-line configuration and prepare scan paths before opening writers."""

import datetime
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.config_loader import ConfigLoader
from pbd_toolkit.core.scan_options import ScanOptions


def exit_with_error(message: str, code: int) -> NoReturn:
    """Show an already localized error on stderr and exit with the CLI status."""
    typer.echo(message, err=True)
    raise typer.Exit(code=code)


def resolve_scan_options(
    ctx: typer.Context,
    *,
    config: Path | None,
    path_opt: str | None,
    profile: str | None,
    ollama: bool,
    openai_compatible: bool,
    translate_func: Callable[[str], str],
) -> ScanOptions:
    """Merge explicit CLI arguments, file, profile and environment in priority order."""
    # Apply environment variable overrides for unset CLI options.
    env_overrides = ConfigLoader.load_env_overrides()
    if config is None and "config" in env_overrides:
        config = Path(env_overrides["config"])

    # Deprecation warning for --path option (prefer positional PATH argument).
    if path_opt is not None:
        typer.echo(
            translate_func(
                "Warning: --path is deprecated. Pass the directory as a positional argument instead: "
                "pbd-toolkit scan /your/directory"
            ),
            err=True,
        )

    # Typer knows whether a value was supplied, including False and zero.
    explicit = {
        name: value
        for name, value in ctx.params.items()
        if name not in {"path_opt", "config"}
        and (source := ctx.get_parameter_source(name)) is not None
        and source.name == "COMMANDLINE"
    }
    if path_opt is not None:
        explicit["path"] = path_opt

    # Deprecation warnings for legacy engine flags.
    if ollama:
        typer.echo(
            translate_func(
                "Warning: --ollama is deprecated. Use --pydantic-ai --pydantic-ai-provider ollama instead."
            ),
            err=True,
        )
    if openai_compatible:
        typer.echo(
            translate_func(
                "Warning: --openai-compatible is deprecated. Use --pydantic-ai --pydantic-ai-provider openai instead."
            ),
            err=True,
        )

    profile_data = {}
    if profile:
        from pbd_toolkit.core.profiles import get_profile

        try:
            profile_data = get_profile(profile)
        except ValueError as e:
            exit_with_error(
                translate_func("Profile error: {}").format(
                    i18n.error_message(e, translate_func)
                ),
                constants.EXIT_CONFIGURATION_ERROR,
            )

    try:
        config_data = ConfigLoader.load_config(config) if config else {}
        env_overrides["openai_api_key"] = os.environ.get("OPENAI_API_KEY")
        args = ScanOptions.resolve(
            ConfigLoader.scan_values(env_overrides),
            ConfigLoader.scan_values(profile_data),
            ConfigLoader.scan_values(config_data),
            explicit,
        )
    except (ValueError, FileNotFoundError, PermissionError) as e:
        exit_with_error(
            translate_func("Configuration file error: {}").format(
                i18n.error_message(e, translate_func)
            ),
            constants.EXIT_CONFIGURATION_ERROR,
        )

    _validate_inputs(args, translate_func)
    return args


def _validate_inputs(args: ScanOptions, translate_func: Callable[[str], str]) -> None:
    # Ensure a scan path exists (positional PATH, --path, or config file).
    if not args.path:
        exit_with_error(
            translate_func(
                "Missing scan path. Provide PATH as positional argument, via --path, or in the config file as 'path'."
            ),
            constants.EXIT_INVALID_ARGUMENTS,
        )

    # --- Early path validation ---
    scan_path = args.path
    if not os.path.exists(scan_path):
        exit_with_error(
            translate_func("Scan path does not exist: {}").format(scan_path),
            constants.EXIT_INVALID_ARGUMENTS,
        )
    if not os.path.isdir(scan_path):
        exit_with_error(
            translate_func("Scan path is not a directory: {}").format(scan_path),
            constants.EXIT_INVALID_ARGUMENTS,
        )
    if not os.access(scan_path, os.R_OK):
        exit_with_error(
            translate_func("Scan path is not readable: {}").format(scan_path),
            constants.EXIT_INVALID_ARGUMENTS,
        )

    whitelist_arg = args.whitelist
    if whitelist_arg and not os.path.isfile(whitelist_arg):
        exit_with_error(
            translate_func("Whitelist file not found: {}").format(whitelist_arg),
            constants.EXIT_INVALID_ARGUMENTS,
        )


@dataclass(frozen=True)
class OutputPaths:
    directory: str
    slug: str
    findings: str


def prepare_output(args: ScanOptions) -> OutputPaths:
    """Use one timestamp and sanitized name for the log and scan artifacts."""
    outslug: str = datetime.datetime.now().strftime("%Y-%m-%d %H-%M-%S")
    if args.outname is not None:
        # Sanitize outname: remove path separators and other characters that
        # could cause the output file to be written outside the output directory.
        safe_outname = re.sub(r"[/\\<>:\"|?*\x00-\x1f]", "_", args.outname)
        outslug += " " + safe_outname

    output_dir = args.output_dir or constants.OUTPUT_DIR
    # Ensure output directory ends with separator
    if not output_dir.endswith(os.sep):
        output_dir += os.sep

    # Ensure output directory exists
    os.makedirs(output_dir, exist_ok=True)

    output_format = args.output_format

    # Determine file extension and create output file path
    extension_map = {
        "csv": ".csv",
        "csv-raw": ".csv",
        "json": ".json",
        "jsonl": ".jsonl",
        "xlsx": ".xlsx",
        "html": ".html",
        "sarif": ".sarif",
    }
    extension = extension_map.get(output_format, ".csv")
    output_file_path = output_dir + outslug + "_findings" + extension
    return OutputPaths(output_dir, outslug, output_file_path)


def build_config(
    args: ScanOptions, logger: logging.Logger, translate_func: Callable[[str], str]
) -> Config:
    """Construct and validate the run configuration before creating a findings file."""
    try:
        config_obj = Config.from_options(
            args,
            logger=logger,
            translate_func=translate_func,
        )
    except RuntimeError as e:
        # NER model loading failed - exit with error message
        exit_with_error(
            translate_func("Configuration error: {}").format(e),
            constants.EXIT_CONFIGURATION_ERROR,
        )
    except Exception as e:
        # Other configuration errors: keep the specific exception type visible
        # instead of collapsing every cause into the same generic message.
        typer.echo(
            translate_func("Configuration error: {}: {}").format(type(e).__name__, e),
            err=True,
        )
        logger.debug("Configuration error details", exc_info=True)
        raise typer.Exit(code=constants.EXIT_CONFIGURATION_ERROR)

    # Validate configuration
    is_valid, error_msg = config_obj.validate_path()
    if not is_valid:
        exit_with_error(
            translate_func("Invalid path: {}").format(error_msg),
            constants.EXIT_INVALID_ARGUMENTS,
        )

    # Check if at least one detection method is enabled
    if not args.engines:
        exit_with_error(
            translate_func(
                "At least one detection method must be enabled (--regex, --ner, --spacy-ner, --ollama, --openai-compatible, --multimodal, or --pydantic-ai)."
            ),
            constants.EXIT_INVALID_ARGUMENTS,
        )

    # Validate that GLiNER model is loaded if GLiNER is enabled
    engine_config = config_obj.engine
    if engine_config.use_ner and engine_config.ner_model is None:
        exit_with_error(
            translate_func(
                "GLiNER NER is enabled but model could not be loaded. Please check the error messages above."
            ),
            constants.EXIT_CONFIGURATION_ERROR,
        )

    return config_obj
