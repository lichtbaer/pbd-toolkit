"""The ``diff`` command."""

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app


@app.command()
def diff(
    old_file: str = typer.Argument(
        ..., help="Path to the baseline (old) findings file (JSON or JSONL)"
    ),
    new_file: str = typer.Argument(
        ..., help="Path to the current (new) findings file (JSON or JSONL)"
    ),
    output_format: str = typer.Option(
        "human",
        "--format",
        help="Output format: 'human' (default) or 'json'",
        case_sensitive=False,
    ),
) -> None:
    """Compare two scan result files to show new, removed, and unchanged findings.

    Useful for tracking remediation progress over time.

    [bold]Examples:[/bold]

        pbd-toolkit diff old_findings.json new_findings.json

        pbd-toolkit diff baseline.jsonl current.jsonl --format json
    """
    import json

    from pbd_toolkit.core.diff import compute_diff, load_findings

    translate_func = i18n.get_translator()

    try:
        old_findings = load_findings(old_file)
    except (FileNotFoundError, json.JSONDecodeError) as e:
        typer.echo(
            translate_func("Error reading old file: {}").format(
                i18n.error_message(e, translate_func)
            ),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    try:
        new_findings = load_findings(new_file)
    except (FileNotFoundError, json.JSONDecodeError) as e:
        typer.echo(
            translate_func("Error reading new file: {}").format(
                i18n.error_message(e, translate_func)
            ),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    result = compute_diff(old_findings, new_findings)

    if output_format.lower() == "json":
        import json as _json

        typer.echo(_json.dumps(result, indent=2, ensure_ascii=False))
    else:
        s = result["summary"]
        typer.echo("\n" + "=" * 50)
        typer.echo(translate_func("Scan Diff Report"))
        typer.echo("=" * 50)
        typer.echo(
            translate_func("  Old scan: {} findings ({})").format(
                s["old_total"], old_file
            )
        )
        typer.echo(
            translate_func("  New scan: {} findings ({})").format(
                s["new_total"], new_file
            )
        )
        typer.echo()
        typer.echo(translate_func("  New findings:       +{}").format(s["added"]))
        typer.echo(translate_func("  Resolved findings:  -{}").format(s["removed"]))
        typer.echo(translate_func("  Unchanged:           {}").format(s["unchanged"]))

        if result["added_by_severity"]:
            typer.echo("\n  " + translate_func("New findings by severity:"))
            for sev in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
                count = result["added_by_severity"].get(sev, 0)
                if count:
                    typer.echo(f"    {i18n.risk_label(sev, translate_func)}: +{count}")

        if result["removed_by_severity"]:
            typer.echo("\n  " + translate_func("Resolved findings by severity:"))
            for sev in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
                count = result["removed_by_severity"].get(sev, 0)
                if count:
                    typer.echo(f"    {i18n.risk_label(sev, translate_func)}: -{count}")

        # Show top new CRITICAL/HIGH findings
        critical_new = [
            f
            for f in result["added_findings"]
            if f.get("severity") in ("CRITICAL", "HIGH")
        ]
        if critical_new:
            typer.echo("\n  " + translate_func("New CRITICAL/HIGH findings:"))
            for f in critical_new[:10]:
                typer.echo(
                    f"    [{i18n.risk_label(f.get('severity'), translate_func)}] {f.get('file')} - {f.get('type')}: {f.get('text', '')[:60]}"
                )

        typer.echo("=" * 50 + "\n")
