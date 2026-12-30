"""The ``report`` command."""

import contextlib

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app


@app.command()
def report(
    db: str = typer.Option(
        ".pbd_analytics.db",
        "--db",
        help="Path to the analytics database (default: .pbd_analytics.db)",
    ),
    last: int = typer.Option(
        10,
        "--last",
        help="Number of recent scan sessions to display (default: 10)",
    ),
    output_format: str = typer.Option(
        "human",
        "--format",
        help="Output format: 'human' (default) or 'json'",
        case_sensitive=False,
    ),
) -> None:
    """Show historical scan statistics from the analytics database.

    Requires a database populated with [bold]--analytics[/bold] during scanning.

    [bold]Examples:[/bold]

        pbd-toolkit report

        pbd-toolkit report --db /path/to/.pbd_analytics.db --last 20

        pbd-toolkit report --format json
    """
    import json as _json
    import os as _os

    translate_func = i18n.get_translator()

    if not _os.path.isfile(db):
        typer.echo(
            translate_func("Error: Analytics database not found: {}").format(db)
            + "\n"
            + translate_func("Run a scan with --analytics to create one."),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    try:
        from pbd_toolkit.analytics.database import AnalyticsDatabase
        from pbd_toolkit.analytics.queries import AnalyticsQueries
    except ImportError as exc:
        typer.echo(
            translate_func("Error: could not load analytics module: {}").format(exc),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_GENERAL_ERROR)

    with contextlib.closing(AnalyticsDatabase(db_path=db)) as db_obj:
        queries = AnalyticsQueries(db=db_obj)
        sessions_result = queries.get_sessions(limit=last)
        severity_overall = queries.get_severity_breakdown()
        top_types = queries.get_pii_type_distribution()[:5]

    sessions = sessions_result.get("sessions", [])
    total_sessions = sessions_result.get("total", 0)

    if output_format.lower() == "json":
        output = {
            "database": db,
            "total_sessions": total_sessions,
            "sessions": sessions,
            "overall_severity_breakdown": severity_overall,
            "top_pii_types": top_types,
        }
        typer.echo(_json.dumps(output, indent=2, ensure_ascii=False))
        return

    # Human-readable output
    typer.echo("\n" + "=" * 60)
    typer.echo(translate_func("Analytics Report"))
    typer.echo("=" * 60)
    typer.echo(translate_func("  Database:       {}").format(db))
    typer.echo(translate_func("  Total sessions: {}").format(total_sessions))
    typer.echo()

    if not sessions:
        typer.echo("  " + translate_func("No scan sessions found."))
    else:
        typer.echo(
            "  "
            + translate_func("Last {} session(s):").format(min(last, len(sessions)))
        )
        typer.echo()
        for s in sessions:
            started = (s.get("started_at") or "")[:16]
            scan_path = s.get("scan_path") or "?"
            severities = s["severity_counts"]
            duration = s.get("duration_sec")
            dur_str = f"{duration:.1f}s" if duration is not None else "?"
            line = translate_func("{} findings ({} CRITICAL, {} HIGH)").format(
                f"{s['total_matches'] or 0:>4}",
                severities.get("CRITICAL", 0),
                severities.get("HIGH", 0),
            )
            if s["status"] == "failed":
                line = translate_func("failed: {}").format(s["error"] or "?")
            elif s["status"] == "interrupted":
                line = translate_func("interrupted, no result stored")
            elif s["status"] == "running":
                line = translate_func("still running")
            elif s["coverage"] is None:
                line += "  " + translate_func("[completeness unknown]")
            elif not s["coverage"]["complete"]:
                line += "  " + translate_func("[INCOMPLETE: not all content was read]")
            typer.echo(f"  {started}  {scan_path:<30}  {line}  {dur_str}")

    if severity_overall:
        typer.echo()
        typer.echo(
            "  " + translate_func("Severity distribution (latest scan of each path):")
        )
        for row in severity_overall:
            typer.echo(
                f"    {i18n.risk_label(row['severity'], translate_func):<10} {row['count']:>6}"
            )

    if top_types:
        typer.echo()
        typer.echo("  " + translate_func("Top PII types (latest scan of each path):"))
        for row in top_types:
            typer.echo(f"    {row['pii_type']:<35} {row['count']:>6}")

    typer.echo("=" * 60 + "\n")
