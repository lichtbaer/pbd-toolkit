"""The ``doctor`` command."""

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app


@app.command()
def doctor(
    json_output: bool = typer.Option(
        False, "--json", help="Output the doctor report as JSON."
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Exit with non-zero status on warnings (not only errors).",
    ),
) -> None:
    """Validate configuration and optional dependencies."""
    from pbd_toolkit.core.cli import run_doctor

    translate_func = i18n.get_translator()
    report = run_doctor() if json_output else run_doctor(translate_func=translate_func)
    if json_output:
        import json

        typer.echo(
            json.dumps(
                {
                    "ok": report.ok,
                    "issues": [
                        {"level": i.level, "message": i.message} for i in report.issues
                    ],
                    "details": report.details,
                },
                indent=2,
            )
        )
    else:
        status = translate_func("OK") if report.ok else translate_func("FAILED")
        typer.echo(translate_func("Doctor: {}").format(status))
        levels = {
            "error": translate_func("ERROR"),
            "warning": translate_func("WARNING"),
            "info": translate_func("INFO"),
        }
        for issue in report.issues:
            typer.echo(
                f"- {levels.get(issue.level, issue.level.upper())}: {issue.message}"
            )

    if not report.ok:
        raise typer.Exit(code=constants.EXIT_CONFIGURATION_ERROR)
    if strict and any(i.level == "warning" for i in report.issues):
        raise typer.Exit(code=constants.EXIT_CONFIGURATION_ERROR)
