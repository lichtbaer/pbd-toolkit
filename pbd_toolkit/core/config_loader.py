"""Configuration file loader: merges YAML/JSON config files with CLI arguments.

Override hierarchy (highest priority wins):
  1. Explicit CLI flags  – the user typed ``--regex``, ``--ner``, etc. at runtime.
  2. Config file values  – set via ``--config path/to/config.yaml``; acts as
     operator-defined defaults for recurring scans (CI pipelines, cron jobs).
  3. Environment variables – ``PBD_TOOLKIT_CONFIG``, ``PBD_LOG_LEVEL``, etc.
  4. Hardcoded defaults in ``Config`` dataclass fields.

Typer and the API supply explicit values to ScanOptions. The legacy argparse
adapter still infers omitted values from the same dataclass defaults.
"""

import argparse
import json
import os
from pathlib import Path
from typing import Any

from pbd_toolkit.core.exceptions import InputError
from pbd_toolkit.core.scan_options import OPTION_NAMES, ScanOptions

try:
    import yaml
except ImportError:
    yaml = None


class ConfigLoader:
    """Loads and merges YAML/JSON config files with parsed CLI arguments.

    Stateless: all methods are ``@staticmethod``.  The class is used as a namespace
    to group the load → merge → env-override pipeline.
    """

    # Compatibility tables for the deprecated argparse entry point.
    _TYPER_DEFAULTS: dict[str, Any] = vars(ScanOptions())
    CONFIG_MAPPING = {name: name for name in OPTION_NAMES - {"profile"}}

    @staticmethod
    def scan_values(values: dict[str, Any]) -> dict[str, Any]:
        """Select scan settings, excluding command and profile selectors."""
        if not isinstance(values, dict):
            raise InputError("Expected a mapping of scan options")
        return {k: v for k, v in values.items() if k in ConfigLoader.CONFIG_MAPPING}

    @staticmethod
    def load_env_overrides() -> dict[str, Any]:
        """Read PBD_TOOLKIT_* environment variables and return them as a config dict.

        Supported variables:
            PBD_TOOLKIT_CONFIG  – default config file path (used by CLI before --config)
            PBD_LOG_LEVEL       – log level override (DEBUG, INFO, WARNING, ERROR)
            PBD_OUTPUT_DIR      – default output directory

        Returns:
            Dictionary with config values derived from environment variables.
        """
        overrides: dict[str, Any] = {}

        config_env = os.environ.get("PBD_TOOLKIT_CONFIG")
        if config_env:
            overrides["config"] = config_env

        log_level = os.environ.get("PBD_LOG_LEVEL")
        if log_level and log_level.upper() in {
            "DEBUG",
            "INFO",
            "WARNING",
            "ERROR",
            "CRITICAL",
        }:
            overrides["log_level"] = log_level.upper()

        output_dir = os.environ.get("PBD_OUTPUT_DIR")
        if output_dir:
            overrides["output_dir"] = output_dir

        return overrides

    @staticmethod
    def load_config(config_path: Path) -> dict[str, Any]:
        """Load configuration from file.

        Args:
            config_path: Path to configuration file (YAML or JSON)

        Returns:
            Dictionary with configuration values

        Raises:
            ValueError: If file format is not supported or file cannot be read
        """
        if not config_path.exists():
            raise InputError("Configuration file not found: {}", config_path)

        suffix = config_path.suffix.lower()

        try:
            with open(config_path, encoding="utf-8") as f:
                if suffix in [".yaml", ".yml"]:
                    if yaml is None:
                        raise InputError(
                            "YAML support requires PyYAML. Install with: pip install pyyaml"
                        )
                    return yaml.safe_load(f) or {}
                elif suffix == ".json":
                    return json.load(f)
                else:
                    raise InputError(
                        "Unsupported configuration file format: {}. "
                        "Supported formats: .json, .yaml, .yml",
                        suffix,
                    )
        except (json.JSONDecodeError, yaml.YAMLError) as e:
            raise InputError("Failed to parse configuration file: {}", e) from e
        except InputError:
            raise
        except Exception as e:
            raise InputError("Failed to read configuration file: {}", e) from e

    @staticmethod
    def merge_with_args(
        config: dict[str, Any], args: argparse.Namespace
    ) -> argparse.Namespace:
        """Merge config-file values into *args*, respecting CLI priority.

        Only config-file values for which the corresponding CLI argument is still
        at its Typer default (or ``None``) are applied.  This preserves the invariant
        that an operator who explicitly passes ``--regex`` on the CLI always gets
        regex scanning, regardless of what the config file says.

        Args:
            config: Configuration dictionary loaded from a YAML/JSON file.
            args: Parsed CLI arguments (argparse.Namespace); mutated in-place.

        Returns:
            The mutated *args* object.
        """
        config_mapping = ConfigLoader.CONFIG_MAPPING

        def _cli_value_is_default(arg_name: str, cli_value: Any) -> bool:
            """Return True if cli_value equals the Typer default for arg_name."""
            if arg_name not in ConfigLoader._TYPER_DEFAULTS:
                return False
            return cli_value == ConfigLoader._TYPER_DEFAULTS[arg_name]

        # Only set values that are not already set via CLI (or still at default).
        for config_key, arg_name in config_mapping.items():
            if config_key in config:
                cli_value = getattr(args, arg_name, None)

                # Decide if the config should override:
                # - If the CLI value is None, config can set it.
                # - If the CLI value equals the Typer default, config can override it.
                can_override = cli_value is None or _cli_value_is_default(
                    arg_name, cli_value
                )
                if not can_override:
                    continue

                value = config[config_key]

                # Convert boolean strings if needed
                if isinstance(value, str) and value.lower() in ["true", "false"]:
                    value = value.lower() == "true"

                setattr(args, arg_name, value)

        return args
