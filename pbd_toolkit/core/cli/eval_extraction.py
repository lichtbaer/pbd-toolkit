"""The ``eval-extraction`` command."""

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app


@app.command("eval-extraction")
def eval_extraction(
    manifest: str = typer.Argument(
        ...,
        help="Path to an extraction manifest (JSON). See eval/datasets/extraction/manifest.json.",
    ),
    output_format: str = typer.Option(
        "human",
        "--format",
        help="Output format: 'human' (default) or 'json'",
        case_sensitive=False,
    ),
    fail_under: float | None = typer.Option(
        None,
        "--fail-under",
        help="Exit non-zero if extraction recall is below this value (0.0-1.0). Useful as a CI quality gate.",
    ),
) -> None:
    """Measure text-extraction recall of the file processors against a manifest.

    Runs the real FileProcessorRegistry extraction path over each listed file and
    checks which expected snippets appear in the extracted text.  This catches
    extraction regressions (e.g. a DOCX table or CSV column-header context going
    missing) that detection metrics alone cannot see.

    [bold]Examples:[/bold]

        pbd-toolkit eval-extraction eval/datasets/extraction/manifest.json

        pbd-toolkit eval-extraction eval/datasets/extraction/manifest.json --fail-under 1.0
    """
    import json as _json

    from pbd_toolkit.eval.extraction import run_extraction_eval

    translate_func = i18n.get_translator()

    try:
        result = run_extraction_eval(manifest)
    except FileNotFoundError:
        typer.echo(
            translate_func("Error: manifest file not found: {}").format(manifest),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)
    except ValueError as exc:
        typer.echo(
            translate_func("Error: invalid manifest: {}").format(
                i18n.error_message(exc, translate_func)
            ),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    report = result.as_dict()

    if output_format.lower() == "json":
        typer.echo(
            _json.dumps({"manifest": manifest, **report}, indent=2, ensure_ascii=False)
        )
    else:
        typer.echo(
            "\n"
            + translate_func("Manifest:  {}  ({} files)\n").format(
                manifest, len(report["per_file"])
            )
        )
        header = f"{translate_func('File'):<32}{translate_func('Found'):>8}{translate_func('Exp'):>6}"
        typer.echo(header)
        typer.echo("─" * len(header))
        for r in report["per_file"]:
            typer.echo(f"{r['file']:<32}{r['found']:>8}{r['expected']:>6}")
            for miss in r["missing"]:
                typer.echo(f"    {translate_func('MISSING:')} {miss!r}")
            for hit in r["forbidden_hits"]:
                typer.echo(f"    {translate_func('FORBIDDEN LEAKED:')} {hit!r}")
        typer.echo("─" * len(header))
        typer.echo(
            translate_func("Extraction recall: {:.3f} ({}/{} snippets)").format(
                report["recall"], report["total_found"], report["total_expected"]
            )
        )
        if report["forbidden_hits"]:
            typer.echo(
                translate_func("Forbidden snippets leaked: {}").format(
                    report["forbidden_hits"]
                )
            )
        typer.echo("")

    if report["forbidden_hits"]:
        typer.echo(
            translate_func(
                "Extraction gate FAILED: {} forbidden snippet(s) leaked"
            ).format(report["forbidden_hits"]),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_GENERAL_ERROR)
    if fail_under is not None and result.recall < fail_under:
        typer.echo(
            translate_func(
                "Extraction gate FAILED: recall {:.4f} < --fail-under {}"
            ).format(result.recall, fail_under),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_GENERAL_ERROR)
