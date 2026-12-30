"""Typer application, global options and the installed console entry point."""

import typer

from pbd_toolkit.core import constants
from pbd_toolkit.core.cli.help import LocalizedGroup

# Create Typer app
app = typer.Typer(
    cls=LocalizedGroup,
    name="pbd-toolkit",
    help="Scan directories for personally identifiable information",
    add_completion=False,
    no_args_is_help=True,
    rich_markup_mode="rich",
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"pbd-toolkit {constants.VERSION}")
        raise typer.Exit()


@app.callback()
def _main(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Show version and exit",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """Global CLI options."""


def cli() -> None:
    """Entry point for CLI - calls Typer app."""
    app()
