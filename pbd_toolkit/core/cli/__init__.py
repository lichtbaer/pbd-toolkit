"""Command-line entry point and backwards-compatible command imports."""

from pbd_toolkit.core.cli.app import app, cli
from pbd_toolkit.core.doctor import run_doctor

# Typer lists commands in registration order in both languages.
# isort: off
from pbd_toolkit.core.cli.scan import scan
from pbd_toolkit.core.cli.query import query
from pbd_toolkit.core.cli.evaluate import evaluate
from pbd_toolkit.core.cli.eval_extraction import eval_extraction
from pbd_toolkit.core.cli.diff import diff
from pbd_toolkit.core.cli.report import report
from pbd_toolkit.core.cli.prune import prune
from pbd_toolkit.core.cli.doctor import doctor
from pbd_toolkit.core.cli.serve import serve
from pbd_toolkit.core.cli.install_hook import install_hook
from pbd_toolkit.core.cli.test_pattern import test_pattern
from pbd_toolkit.core.cli.export_config import export_config
# isort: on

__all__ = [
    "app",
    "cli",
    "run_doctor",
    "scan",
    "query",
    "evaluate",
    "eval_extraction",
    "diff",
    "report",
    "prune",
    "doctor",
    "serve",
    "install_hook",
    "test_pattern",
    "export_config",
]
