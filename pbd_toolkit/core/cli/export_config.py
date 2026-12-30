"""The ``export-config`` command."""

from pathlib import Path

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app
from pbd_toolkit.core.config import EngineConfig
from pbd_toolkit.core.config_loader import ConfigLoader

_SECRET_FIELD_MARKERS = ("api_key", "token", "password", "secret")


def _is_secret_field(name: str) -> bool:
    """Return True for config field names that carry credentials."""
    lowered = name.lower()
    return any(marker in lowered for marker in _SECRET_FIELD_MARKERS)


@app.command("export-config")
def export_config(
    output_path: str | None = typer.Argument(
        None,
        help="Output file path (default: stdout). Use .yaml or .json extension.",
    ),
    output_format: str = typer.Option(
        "yaml",
        "--format",
        help="Output format: 'yaml' (default) or 'json'",
        case_sensitive=False,
    ),
    config: Path | None = typer.Option(
        None,
        "--config",
        help="Base config file to export (optional, uses defaults otherwise)",
    ),
) -> None:
    """Export the current (default) configuration to a reusable YAML or JSON file.

    The exported file can be used with ``pbd-toolkit scan --config <file>`` to
    reproduce identical scan settings across teams and CI pipelines.

    [bold]Examples:[/bold]

        pbd-toolkit export-config                          # print defaults to stdout

        pbd-toolkit export-config my-scan.yaml            # save to file

        pbd-toolkit export-config --format json > cfg.json
    """
    import dataclasses
    import json as _json
    from collections.abc import Mapping

    from pbd_toolkit.core.config import OutputConfig, ScanConfig

    translate_func = i18n.get_translator()

    # Apply flat overrides only to fields in the public export schema.
    overrides: dict = {}
    if config is not None:
        try:
            overrides.update(ConfigLoader.load_config(config))
        except Exception as exc:
            typer.echo(
                translate_func("Warning: could not load config file: {}").format(
                    i18n.error_message(exc, translate_func)
                ),
                err=True,
            )

    # Serialise sub-configs to nested dicts, skipping non-serialisable fields.
    # Secret-bearing fields are omitted entirely (not written as a placeholder):
    # an exported file is meant to be committed/shared, and a placeholder value
    # would be picked up as the literal API key when the file is loaded again.
    # Keys are resolved at scan time from the CLI flag or the environment.
    dropped_secrets: list[str] = []

    def _to_dict(dc_instance) -> dict:
        result = {}
        for f in dataclasses.fields(dc_instance):
            if not f.metadata.get("export", True):
                continue
            val = overrides.get(f.name, getattr(dc_instance, f.name))
            if _is_secret_field(f.name):
                if val:
                    dropped_secrets.append(f.name)
                continue
            if isinstance(val, Mapping):
                val = dict(val)
            elif isinstance(val, tuple):
                val = list(val)
            if isinstance(val, (str, int, float, bool, list, dict, type(None))):
                result[f.name] = val
        return result

    export_data = {
        "scan": _to_dict(ScanConfig()),
        "engine": _to_dict(EngineConfig()),
        "output": _to_dict(OutputConfig()),
    }
    if dropped_secrets:
        typer.echo(
            translate_func(
                "Note: secret fields were not exported ({}). Pass them via CLI flags or environment variables instead."
            ).format(", ".join(sorted(dropped_secrets))),
            err=True,
        )

    if output_format.lower() == "json":
        serialized = _json.dumps(export_data, indent=2, ensure_ascii=False)
    else:
        try:
            import yaml as _yaml

            serialized = _yaml.dump(export_data, allow_unicode=True, sort_keys=False)
        except ImportError:
            # Fallback: manual YAML-like output without pyyaml
            serialized = _json.dumps(export_data, indent=2, ensure_ascii=False)
            typer.echo(
                translate_func(
                    "Warning: PyYAML not installed, falling back to JSON format."
                ),
                err=True,
            )

    if output_path:
        try:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(serialized + "\n")
            typer.echo(
                translate_func("Configuration exported to: {}").format(output_path)
            )
        except OSError as exc:
            typer.echo(translate_func("Error writing config: {}").format(exc), err=True)
            raise typer.Exit(code=constants.EXIT_GENERAL_ERROR)
    else:
        typer.echo(serialized)
