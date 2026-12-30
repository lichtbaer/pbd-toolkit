"""The ``test-pattern`` command."""

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app
from pbd_toolkit.core.config import Config, EngineConfig

# Keep pytest from collecting this command when run on the project root.
__test__ = False


@app.command("test-pattern")
def test_pattern(
    text: str | None = typer.Option(
        None,
        "--text",
        "-t",
        help="Text to scan for PII. If omitted, reads from stdin.",
    ),
    regex: bool = typer.Option(
        True, "--regex/--no-regex", help="Use regex engine (default: on)"
    ),
    ner: bool = typer.Option(False, "--ner", help="Use GLiNER NER engine"),
    show_all: bool = typer.Option(
        False,
        "--show-all",
        help="Show all matches including low-confidence ones",
    ),
    output_format: str = typer.Option(
        "human",
        "--format",
        help="Output format: 'human' (default) or 'json'",
        case_sensitive=False,
    ),
) -> None:
    """Test detection engines against a text snippet without scanning files.

    Useful for verifying that your patterns, whitelists, and engine settings
    produce the expected results before running a full scan.

    [bold]Examples:[/bold]

        pbd-toolkit test-pattern --text "Call me at +49 30 123456"

        echo "IBAN: DE89370400440532013000" | pbd-toolkit test-pattern

        pbd-toolkit test-pattern --text "anna.schmidt@example.com" --format json
    """
    import json as _json
    import sys

    translate_func = i18n.get_translator()

    if text is None:
        if sys.stdin.isatty():
            typer.echo(
                translate_func(
                    "Reading from stdin … (pass --text to provide text directly)"
                ),
                err=True,
            )
        text = sys.stdin.read()

    if not text.strip():
        typer.echo(translate_func("Error: no input text provided."), err=True)
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    if not regex and not ner:
        typer.echo(
            translate_func(
                "Error: at least one engine must be enabled (--regex or --ner)."
            ),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    # Validate before importing the engine registry and its NER label table.
    regex_config = None
    if regex:
        import logging

        regex_config = Config(
            use_regex=True,
            verbose=False,
            logger=logging.getLogger(__name__),
            _=translate_func,
        )
        try:
            regex_config._load_regex_pattern()
        except ValueError as exc:
            typer.echo(translate_func("Configuration error: {}").format(exc), err=True)
            raise typer.Exit(code=constants.EXIT_CONFIGURATION_ERROR) from exc

    from pbd_toolkit.core.exceptions import EngineError
    from pbd_toolkit.core.matches import PiiMatchContainer

    container = PiiMatchContainer()
    if regex_config is not None:
        from pbd_toolkit.core.engines.regex_engine import RegexEngine

        engine = RegexEngine(regex_config.engine)
        if engine.is_available():
            try:
                results = engine.detect(text)
            except EngineError as exc:
                typer.echo(translate_func("Error: {}").format(exc), err=True)
                raise typer.Exit(code=constants.EXIT_GENERAL_ERROR) from exc
            container.add_detection_results(results, "<test-input>")

    if ner:
        try:
            from pbd_toolkit.core.engines.gliner_engine import GLiNEREngine

            engine_ner = GLiNEREngine(EngineConfig(ner_threshold=0.3, _=translate_func))
            if engine_ner.is_available():
                try:
                    results_ner = engine_ner.detect(text)
                except EngineError as exc:
                    typer.echo(translate_func("Error: {}").format(exc), err=True)
                    raise typer.Exit(code=constants.EXIT_GENERAL_ERROR) from exc
                container.add_detection_results(results_ner, "<test-input>")
        except ImportError:
            typer.echo(
                translate_func(
                    "Warning: GLiNER not installed (pip install 'pbd-toolkit[gliner]')"
                ),
                err=True,
            )

    matches = container.pii_matches
    if not show_all:
        matches = [
            m for m in matches if (m.ner_score or 0) >= 0.3 or m.engine == "regex"
        ]

    if output_format.lower() == "json":
        typer.echo(
            _json.dumps(
                [
                    {
                        "text": m.text,
                        "type": m.type,
                        "engine": m.engine,
                        "score": m.ner_score,
                        "severity": m.severity,
                    }
                    for m in matches
                ],
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        if not matches:
            typer.echo(translate_func("No PII detected in the provided text."))
        else:
            typer.echo(
                "\n" + translate_func("Found {} PII finding(s):\n").format(len(matches))
            )
            sep = "─" * 60
            typer.echo(sep)
            for m in matches:
                score_str = (
                    translate_func("  score={:.3f}").format(m.ner_score)
                    if m.ner_score
                    else ""
                )
                typer.echo(
                    translate_func("  [{}] {}  (engine: {}{})").format(
                        i18n.risk_label(m.severity or "?", translate_func),
                        m.type,
                        m.engine,
                        score_str,
                    )
                )
                typer.echo(f"  → {m.text!r}")
                typer.echo(sep)
