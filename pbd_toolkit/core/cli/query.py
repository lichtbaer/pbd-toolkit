"""The ``query`` command."""

import os

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app


@app.command()
def query(
    index: str = typer.Argument(
        ...,
        help="Path prefix of the saved FAISS index (same value used for --vector-save-index during scanning)",
    ),
    query_text: str | None = typer.Argument(
        None,
        help="Text to search for semantically similar document chunks",
    ),
    query_opt: str | None = typer.Option(
        None,
        "--query",
        "-q",
        help="Query text (alternative to the positional argument)",
    ),
    top_k: int = typer.Option(
        5,
        "--top-k",
        "-k",
        help="Maximum number of results to return (default: 5)",
    ),
    threshold: float = typer.Option(
        0.70,
        "--threshold",
        help="Minimum cosine similarity score 0.0–1.0 (default: 0.70)",
    ),
    model: str = typer.Option(
        "sentence-transformers/all-MiniLM-L6-v2",
        "--model",
        help="Embedding model name (must match the model used during the scan)",
    ),
    output_format: str = typer.Option(
        "human",
        "--format",
        help="Output format: 'human' (default) or 'json'",
        case_sensitive=False,
    ),
) -> None:
    """Query a saved vector index for semantically similar document chunks.

    The index must have been created during a scan with [bold]--vector-save-index[/bold].

    [bold]Examples:[/bold]

        pbd-toolkit query ./my_index "Name und Adresse des Kunden"

        pbd-toolkit query ./my_index --query "credit card number" --top-k 10

        pbd-toolkit query ./my_index -q "Krankenversicherungsnummer" --format json
    """
    translate_func = i18n.get_translator()
    resolved_query = query_opt or query_text
    if not resolved_query:
        typer.echo(
            translate_func(
                "Error: provide query text as a positional argument or via --query / -q"
            ),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    # Validate that index metadata file exists
    meta_path = index + ".meta"
    if not os.path.isfile(meta_path):
        typer.echo(
            translate_func("Error: Index metadata file not found: {}").format(meta_path)
            + "\n"
            + translate_func(
                "Run a scan with --vector-save-index to create an index first."
            ),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_INVALID_ARGUMENTS)

    from pbd_toolkit.core.indexer.document_indexer import DocumentIndexer

    indexer = DocumentIndexer(
        model_name=model,
        load_index_path=index,
        verbose=False,
    )

    if not indexer.is_available():
        typer.echo(
            translate_func("Error: sentence-transformers is not installed.")
            + "\n"
            + translate_func("Install with:  pip install sentence-transformers")
            + "\n"
            + translate_func("           or: pip install 'pbd-toolkit[vector]'"),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_CONFIGURATION_ERROR)

    typer.echo(translate_func("Loading index from '{}' …").format(index), err=True)
    try:
        results = indexer.query_similar_chunks(
            resolved_query, top_k=top_k, threshold=threshold
        )
    except Exception as exc:
        typer.echo(translate_func("Error querying index: {}").format(exc), err=True)
        raise typer.Exit(code=constants.EXIT_GENERAL_ERROR)
    if indexer.load_error:
        typer.echo(
            translate_func("Error: the index could not be loaded: {}").format(
                indexer.load_error
            ),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_GENERAL_ERROR)

    num_indexed = indexer.num_indexed_chunks

    if output_format.lower() == "json":
        import json

        output = {
            "query": resolved_query,
            "index": index,
            "index_size": num_indexed,
            "top_k": top_k,
            "threshold": threshold,
            "results": [
                {
                    "rank": i + 1,
                    "score": round(score, 4),
                    "file": chunk.file_path,
                    "chunk_idx": chunk.chunk_idx,
                    "text": chunk.text,
                }
                for i, (score, chunk) in enumerate(results)
            ],
        }
        typer.echo(json.dumps(output, indent=2, ensure_ascii=False))
    else:
        typer.echo("\n" + translate_func("Query:     {!r}").format(resolved_query))
        typer.echo(
            translate_func("Index:     {}  ({:,} chunks indexed)").format(
                index, num_indexed
            )
        )
        typer.echo(
            translate_func("Threshold: {}   Top-k: {}\n").format(threshold, top_k)
        )
        if not results:
            typer.echo(
                translate_func("No results found above threshold {}.").format(threshold)
            )
        else:
            sep = "─" * 72
            typer.echo(translate_func("Found {} result(s):\n").format(len(results)))
            for i, (score, chunk) in enumerate(results, 1):
                typer.echo(sep)
                typer.echo(
                    translate_func(
                        "#{}  Score: {:.4f}  │  File: {}  │  Chunk #{}"
                    ).format(i, score, chunk.file_path, chunk.chunk_idx)
                )
                preview = chunk.text.replace("\n", " ").strip()
                if not preview:
                    preview = translate_func(
                        "(text not stored in index; saved with --vector-index-no-text)"
                    )
                elif len(preview) > 300:
                    preview = preview[:300] + " …"
                typer.echo(f"    {preview}")
            typer.echo(sep)
