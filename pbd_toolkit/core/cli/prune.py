"""The ``prune`` command."""

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app


@app.command()
def prune(
    db: str = typer.Option(..., "--db", help="Existing analytics database."),
    retention_days: int = typer.Option(
        ..., "--retention-days", min=1, help="Keep at least this many 24-hour periods."
    ),
    source: str = typer.Option(..., "--source", help="Scan source (cli, api or all)."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview counts (default)."),
    execute: bool = typer.Option(False, "--execute", help="Delete eligible records."),
) -> None:
    """Count or delete completed analytics sessions older than the retention period.

    The UTC cutoff applies to completion time. Output contains only the mode
    and row counts. Deletion requires --execute.
    """
    import json

    from pbd_toolkit.analytics.retention import PruneError, prune_sessions

    translate_func = i18n.get_translator()
    if dry_run and execute:
        typer.echo(translate_func("Choose either --dry-run or --execute."), err=True)
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)
    try:
        counts = prune_sessions(
            db, retention_days=retention_days, source=source, execute=execute
        )
    except ValueError:
        typer.echo(
            translate_func("Use a valid retention period and choose cli, api or all."),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS) from None
    except PruneError:
        typer.echo(
            translate_func(
                "Analytics pruning failed. Check database access and schema."
            ),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_GENERAL_ERROR) from None
    typer.echo(json.dumps({"dry_run": not execute, **counts}))
