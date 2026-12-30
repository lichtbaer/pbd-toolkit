"""Compatibility of the CLI package with the console script and benchmark tools."""

import subprocess
import sys

from pbd_toolkit.core import cli, constants


def test_commands_are_exported_and_registered_once_in_help_order():
    names = [
        "scan",
        "query",
        "evaluate",
        "eval-extraction",
        "diff",
        "report",
        "prune",
        "doctor",
        "serve",
        "install-hook",
        "test-pattern",
        "export-config",
    ]
    assert callable(cli.cli)
    commands = cli.app.registered_commands
    assert [c.name or c.callback.__name__.replace("_", "-") for c in commands] == names
    for name, command in zip(names, commands, strict=True):
        assert getattr(cli, name.replace("-", "_")) is command.callback


def test_benchmarks_can_still_run_the_cli_as_a_module():
    result = subprocess.run(
        [sys.executable, "-m", "pbd_toolkit.core.cli", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == f"pbd-toolkit {constants.VERSION}"
