"""The ``evaluate`` command."""

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app


@app.command()
def evaluate(
    dataset: str = typer.Argument(
        ...,
        help="Path to an annotated ground-truth dataset (JSON). See eval/datasets/synthetic_de.json.",
    ),
    engines: str = typer.Option(
        "regex",
        "--engines",
        help="Comma-separated engines to evaluate: regex,gliner,spacy-ner,vector-search,pydantic-ai. Default 'regex' (offline, no model downloads).",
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
        help="Exit non-zero if the micro-averaged F1 is below this value (0.0-1.0). Useful as a CI quality gate.",
    ),
) -> None:
    """Measure detection precision/recall/F1 against an annotated ground-truth dataset.

    Findings are produced through the real detection pipeline (canonical type
    normalisation + structured checksum validation), then matched to gold annotations
    by canonical entity type and span overlap.

    [bold]Examples:[/bold]

        pbd-toolkit evaluate eval/datasets/synthetic_de.json

        pbd-toolkit evaluate eval/datasets/synthetic_de.json --engines regex --format json

        pbd-toolkit evaluate eval/datasets/synthetic_de.json --fail-under 0.9
    """
    import json as _json

    from pbd_toolkit.eval.dataset import load_dataset
    from pbd_toolkit.eval.runner import run_evaluation

    translate_func = i18n.get_translator()
    engine_list = [e.strip() for e in engines.split(",") if e.strip()]

    try:
        documents = load_dataset(dataset)
    except FileNotFoundError:
        typer.echo(
            translate_func("Error: dataset file not found: {}").format(dataset),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)
    except ValueError as exc:
        typer.echo(
            translate_func("Error: invalid dataset: {}").format(
                i18n.error_message(exc, translate_func)
            ),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    try:
        result = run_evaluation(documents, engine_list, translate_func=translate_func)
    except ValueError as exc:
        typer.echo(
            translate_func("Error: {}").format(i18n.error_message(exc, translate_func)),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    report = result.as_dict()
    micro_f1 = report["micro"]["f1"]
    fp_per_100 = round(100 * result.micro.fp / len(documents), 4) if documents else None

    if output_format.lower() == "json":
        typer.echo(
            _json.dumps(
                {
                    "dataset": dataset,
                    "engines": engine_list,
                    "documents": len(documents),
                    "false_positives_per_100_documents": fp_per_100,
                    **report,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        typer.echo(
            "\n"
            + translate_func("Dataset:   {}  ({} documents)").format(
                dataset, len(documents)
            )
        )
        typer.echo(translate_func("Engines:   {}\n").format(", ".join(engine_list)))
        header = f"{translate_func('Type'):<20}{'P':>8}{'R':>8}{'F1':>8}{'TP':>6}{'FP':>6}{'FN':>6}"
        typer.echo(header)
        typer.echo("─" * len(header))
        for typ, m in report["per_type"].items():
            typer.echo(
                f"{typ:<20}{m['precision']:>8.3f}{m['recall']:>8.3f}"
                f"{m['f1']:>8.3f}{m['tp']:>6}{m['fp']:>6}{m['fn']:>6}"
            )
        typer.echo("─" * len(header))
        micro = report["micro"]
        typer.echo(
            f"{translate_func('micro'):<20}{micro['precision']:>8.3f}{micro['recall']:>8.3f}"
            f"{micro['f1']:>8.3f}{micro['tp']:>6}{micro['fp']:>6}{micro['fn']:>6}"
        )
        typer.echo(f"{translate_func('macro F1'):<20}{report['macro_f1']:>8.3f}")
        if fp_per_100 is not None:
            typer.echo(f"{translate_func('FP / 100 docs'):<20}{fp_per_100:>8.3f}\n")

    if fail_under is not None and micro_f1 < fail_under:
        typer.echo(
            translate_func(
                "Quality gate FAILED: micro F1 {:.4f} < --fail-under {}"
            ).format(micro_f1, fail_under),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_GENERAL_ERROR)
