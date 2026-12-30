"""Logging, localization and privacy defaults for scans."""

import logging
import os
from argparse import Namespace

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.private_files import PrivateFileHandler
from pbd_toolkit.core.scan_options import ScanOptions

# Reuse the canonical implementations for locale selection and namespace callers.
setup_lang = i18n.get_translator
create_config = Config.from_args


def setup_logger(
    args: Namespace | ScanOptions | None,
    outslug: str = "",
    output_dir: str | None = None,
) -> logging.Logger:
    """Attach the private scan log and optional console output to the core logger."""
    if args and args.quiet:
        log_level = logging.ERROR
    elif args and args.verbose:
        log_level = logging.DEBUG
    else:
        log_level = logging.INFO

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

    file_handler = PrivateFileHandler(
        resolved_output_dir + outslug + "_log.txt", encoding="utf-8"
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)

    logger = logging.getLogger(__package__)
    logger.setLevel(log_level)
    logger.addHandler(file_handler)

    if args and (args.verbose or not args.quiet):
        console_handler = logging.StreamHandler()
        console_handler.setLevel(log_level)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    return logger


def check_telemetry_settings() -> None:
    """Default to telemetry opt-out while respecting explicit environment settings."""
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("TORCH_DISABLE_TELEMETRY", "1")
