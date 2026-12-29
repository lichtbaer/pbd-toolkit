"""Configuration file loader: merges YAML/JSON config files with CLI arguments.

Override hierarchy (highest priority wins):
  1. Explicit CLI flags  – the user typed ``--regex``, ``--ner``, etc. at runtime.
  2. Config file values  – set via ``--config path/to/config.yaml``; acts as
     operator-defined defaults for recurring scans (CI pipelines, cron jobs).
  3. Environment variables – ``PBD_TOOLKIT_CONFIG``, ``PBD_LOG_LEVEL``, etc.
  4. Hardcoded defaults in ``Config`` dataclass fields.

The key design constraint is distinguishing *explicit* CLI flags from *default* CLI
values.  Typer does not expose "was this flag set by the user or defaulted?", so
``ConfigLoader`` keeps a copy of Typer's defaults in ``_TYPER_DEFAULTS`` and treats
a CLI value that equals its default as if it were absent (i.e. the config file may
override it).  A CLI value that differs from its Typer default is treated as explicit
and takes priority over the config file.
"""

import argparse
import json
import os
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:
    yaml = None


class ConfigLoader:
    """Loads and merges YAML/JSON config files with parsed CLI arguments.

    Stateless: all methods are ``@staticmethod``.  The class is used as a namespace
    to group the load → merge → env-override pipeline.
    """

    # Shadow of Typer's own defaults.  Used by ``merge_with_args`` to decide whether
    # a CLI value was explicitly set by the user or is just the framework's default.
    # Must be kept in sync when new CLI flags are added to cli.py --
    # tests/test_config_sync.py fails if a ``scan`` option is missing here.
    _TYPER_DEFAULTS: dict[str, Any] = {
        # Methods / engines
        "regex": False,
        "ner": False,
        "spacy_ner": False,
        "spacy_model": "de_core_news_lg",
        "ollama": False,
        "ollama_url": "http://localhost:11434",
        "ollama_model": "llama3.2",
        "openai_compatible": False,
        "openai_api_base": "https://api.openai.com/v1",
        "openai_model": "gpt-4o-mini",
        "multimodal": False,
        "multimodal_api_base": None,
        "multimodal_api_key": None,
        "multimodal_model": "gpt-4-vision-preview",
        "multimodal_timeout": 60,
        "pydantic_ai": False,
        "pydantic_ai_provider": "openai",
        "pydantic_ai_model": None,
        "pydantic_ai_api_key": None,
        "pydantic_ai_base_url": None,
        # Vector search
        "vector_search": False,
        "vector_triage": False,
        "vector_model": "sentence-transformers/all-MiniLM-L6-v2",
        "vector_threshold": 0.75,
        "vector_save_index": None,
        "vector_load_index": None,
        "vector_index_no_text": False,
        "vector_custom_exemplars": None,
        # File type detection
        "use_magic_detection": False,
        "magic_fallback": True,
        # Output / misc
        "outname": None,
        "whitelist": None,
        "stop_count": None,
        "output_dir": "./output/",
        "format": None,  # distinguish an explicit safe CSV request from no option
        "summary_format": "human",
        "exclude": [],
        # Performance / execution
        "mode": "balanced",
        "jobs": None,
        "no_header": False,
        "statistics_mode": False,
        "statistics_strict": False,
        "statistics_output": None,
        "verbose": False,
        "quiet": False,
        # Post-processing / quality
        "deduplicate": False,
        "confidence_fusion": False,
        "structured_validation": True,
        "text_chunk_size": 0,
        "text_chunk_overlap": 200,
        "min_confidence": 0.0,
        "context_chars": 0,
        "min_severity": None,
        "fail_on_severity": None,
        "fail_on_incomplete": False,
        # Incremental scanning
        "incremental": False,
        "cache_path": None,
        # Redaction / pseudonymisation
        "redact": False,
        "redact_dir": None,
        "pseudonymize": False,
        "pseudonymize_dir": None,
        "pseudonymize_key_file": None,
        # Integrations
        "webhook_url": None,
        "analytics": False,
        "analytics_db": ".pbd_analytics.db",
    }

    # Config-file / profile key -> CLI argument name.  Every ``scan`` option
    # that may be set from a config file or a profile must be listed here;
    # ``merge_with_args`` silently ignores unknown keys, so an omission means
    # the value is dropped without any warning (tests/test_config_sync.py guards
    # against this).
    CONFIG_MAPPING: dict[str, str] = {
        # NOTE: `path` is currently a required positional CLI argument in Typer.
        # We still accept it in the mapping for completeness, but it will not
        # override an explicitly provided CLI path.
        "path": "path",
        # Methods / engines
        "regex": "regex",
        "ner": "ner",
        "spacy_ner": "spacy_ner",
        "spacy_model": "spacy_model",
        "ollama": "ollama",
        "ollama_url": "ollama_url",
        "ollama_model": "ollama_model",
        "openai_compatible": "openai_compatible",
        "openai_api_base": "openai_api_base",
        "openai_api_key": "openai_api_key",
        "openai_model": "openai_model",
        "multimodal": "multimodal",
        "multimodal_api_base": "multimodal_api_base",
        "multimodal_api_key": "multimodal_api_key",
        "multimodal_model": "multimodal_model",
        "multimodal_timeout": "multimodal_timeout",
        "pydantic_ai": "pydantic_ai",
        "pydantic_ai_provider": "pydantic_ai_provider",
        "pydantic_ai_model": "pydantic_ai_model",
        "pydantic_ai_api_key": "pydantic_ai_api_key",
        "pydantic_ai_base_url": "pydantic_ai_base_url",
        # Vector search
        "vector_search": "vector_search",
        "vector_triage": "vector_triage",
        "vector_model": "vector_model",
        "vector_threshold": "vector_threshold",
        "vector_save_index": "vector_save_index",
        "vector_load_index": "vector_load_index",
        "vector_index_no_text": "vector_index_no_text",
        "vector_custom_exemplars": "vector_custom_exemplars",
        # File type detection
        "use_magic_detection": "use_magic_detection",
        "magic_fallback": "magic_fallback",
        # Output / misc
        "outname": "outname",
        "whitelist": "whitelist",
        "stop_count": "stop_count",
        "output_dir": "output_dir",
        "format": "format",
        "no_header": "no_header",
        "verbose": "verbose",
        "quiet": "quiet",
        "summary_format": "summary_format",
        "exclude": "exclude",
        # Performance / execution
        "mode": "mode",
        "jobs": "jobs",
        "statistics_mode": "statistics_mode",
        "statistics_strict": "statistics_strict",
        "statistics_output": "statistics_output",
        # Post-processing / quality
        "deduplicate": "deduplicate",
        "confidence_fusion": "confidence_fusion",
        "structured_validation": "structured_validation",
        "text_chunk_size": "text_chunk_size",
        "text_chunk_overlap": "text_chunk_overlap",
        "min_confidence": "min_confidence",
        "context_chars": "context_chars",
        "min_severity": "min_severity",
        "fail_on_severity": "fail_on_severity",
        "fail_on_incomplete": "fail_on_incomplete",
        # Incremental scanning
        "incremental": "incremental",
        "cache_path": "cache_path",
        # Redaction / pseudonymisation
        "redact": "redact",
        "redact_dir": "redact_dir",
        "pseudonymize": "pseudonymize",
        "pseudonymize_dir": "pseudonymize_dir",
        "pseudonymize_key_file": "pseudonymize_key_file",
        # Integrations
        "webhook_url": "webhook_url",
        "analytics": "analytics",
        "analytics_db": "analytics_db",
    }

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
            raise ValueError(f"Configuration file not found: {config_path}")

        suffix = config_path.suffix.lower()

        try:
            with open(config_path, encoding="utf-8") as f:
                if suffix in [".yaml", ".yml"]:
                    if yaml is None:
                        raise ValueError(
                            "YAML support requires PyYAML. Install with: pip install pyyaml"
                        )
                    return yaml.safe_load(f) or {}
                elif suffix == ".json":
                    return json.load(f)
                else:
                    raise ValueError(
                        f"Unsupported configuration file format: {suffix}. "
                        "Supported formats: .json, .yaml, .yml"
                    )
        except (json.JSONDecodeError, yaml.YAMLError) as e:
            raise ValueError(f"Failed to parse configuration file: {e}") from e
        except Exception as e:
            raise ValueError(f"Failed to read configuration file: {e}") from e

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
