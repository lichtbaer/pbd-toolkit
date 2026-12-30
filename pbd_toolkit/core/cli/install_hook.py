"""The ``install-hook`` command."""

import os
import re

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app

# Allowed shapes for values interpolated into the generated git hook script.
_HOOK_TYPE_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
_HOOK_ENGINE_TOKEN_RE = re.compile(
    r"(--?[A-Za-z][A-Za-z0-9_-]*(=[A-Za-z0-9_.,:/@+-]*)?|[A-Za-z0-9_.,:/@+-]+)"
)


@app.command("install-hook")
def install_hook(
    hook_type: str = typer.Option(
        "pre-commit",
        "--hook-type",
        help="Git hook type to install (default: pre-commit)",
    ),
    engines: str = typer.Option(
        "--regex",
        "--engines",
        help="Engine flags to pass to pbd-toolkit scan (default: --regex)",
    ),
    git_dir: str = typer.Option(
        ".",
        "--git-dir",
        help="Root of the git repository (default: current directory)",
    ),
    force: bool = typer.Option(
        False, "--force", help="Overwrite an existing hook without confirmation"
    ),
) -> None:
    """Install a git hook that scans staged files for PII before committing.

    The hook runs ``pbd-toolkit scan`` on all staged files. The commit is
    blocked if any PII findings exceed severity MEDIUM.

    [bold]Examples:[/bold]

        pbd-toolkit install-hook

        pbd-toolkit install-hook --engines "--regex --ner" --force
    """
    import shlex
    import stat

    translate_func = i18n.get_translator()

    # Both values are interpolated into a shell script that is later executed
    # with the user's privileges, so restrict them to option-like tokens and
    # shell-quote every token individually.  Quoting the whole ``engines``
    # string would turn "--regex --ner" into a single argument, hence per-token.
    if not _HOOK_TYPE_RE.fullmatch(hook_type):
        typer.echo(
            translate_func(
                "Error: invalid hook type '{}'. Use a plain git hook name such as pre-commit or pre-push."
            ).format(hook_type),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)
    try:
        engine_tokens = shlex.split(engines)
    except ValueError:
        engine_tokens = []
    if not engine_tokens or not all(
        _HOOK_ENGINE_TOKEN_RE.fullmatch(tok) for tok in engine_tokens
    ):
        typer.echo(
            translate_func(
                'Error: --engines must contain only scan flags and simple values (e.g. "--regex --ner"), got: {}'
            ).format(engines),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)
    engines = " ".join(shlex.quote(tok) for tok in engine_tokens)

    hooks_dir = os.path.join(git_dir, ".git", "hooks")
    if not os.path.isdir(hooks_dir):
        typer.echo(
            translate_func(
                "Error: .git/hooks directory not found in '{}'. "
                "Make sure you are inside a git repository."
            ).format(git_dir),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    hook_path = os.path.join(hooks_dir, hook_type)

    if os.path.exists(hook_path) and not force:
        overwrite = typer.confirm(
            translate_func("Hook already exists at '{}'. Overwrite?").format(hook_path),
            default=False,
        )
        if not overwrite:
            typer.echo(translate_func("Aborted."))
            raise typer.Exit()

    hook_script = f"""#!/bin/sh
# pbd-toolkit {hook_type} hook – auto-generated
# Scans staged files for PII. Blocks commit if HIGH/CRITICAL findings exist.

set -e

STAGED_FILES=$(git diff --cached --name-only --diff-filter=ACM)
if [ -z "$STAGED_FILES" ]; then
    exit 0
fi

TMPDIR=$(mktemp -d)
trap "rm -rf $TMPDIR" EXIT

echo "$STAGED_FILES" | while IFS= read -r f; do
    [ -f "$f" ] && cp --parents "$f" "$TMPDIR/" 2>/dev/null || true
done

pbd-toolkit scan "$TMPDIR" {engines} \\
    --format json --outname pbd_hook_check --output-dir "$TMPDIR/out/" --quiet 2>/dev/null || true

FINDINGS=$(find "$TMPDIR/out/" -name "*.json" | head -1)
if [ -n "$FINDINGS" ]; then
    CRITICAL=$(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(sum(1 for f in d.get('findings',[]) if f.get('severity') in ('CRITICAL','HIGH')))" "$FINDINGS" 2>/dev/null || echo 0)
    if [ "$CRITICAL" -gt 0 ]; then
        echo ""
        echo "pbd-toolkit: $CRITICAL HIGH/CRITICAL PII finding(s) detected in staged files."
        echo "Run: pbd-toolkit scan . {engines} --format json"
        echo "to review findings before committing."
        echo ""
        exit 1
    fi
fi

exit 0
"""

    with open(hook_path, "w", encoding="utf-8") as f:
        f.write(hook_script)

    # Make executable
    current_mode = os.stat(hook_path).st_mode
    os.chmod(hook_path, current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    typer.echo(
        translate_func("Git {} hook installed at: {}").format(hook_type, hook_path)
    )
    typer.echo(
        translate_func("The hook will scan staged files with: {}").format(
            f"pbd-toolkit scan <staged_files> {engines}"
        )
    )
