"""The ``serve`` command."""

import typer

from pbd_toolkit.core import constants, i18n
from pbd_toolkit.core.cli.app import app


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address"),
    port: int = typer.Option(8000, "--port", help="Port number"),
    analytics_db: str = typer.Option(
        ".pbd_analytics.db", "--analytics-db", help="Path to analytics database"
    ),
    reload: bool = typer.Option(
        False, "--reload", help="Auto-reload on code changes (dev only)"
    ),
    api_key: str | None = typer.Option(
        None,
        "--api-key",
        help="DEPRECATED: API key for Bearer auth. Visible in the process list; set PBD_API_KEY instead.",
    ),
    trust_proxy_headers: bool = typer.Option(
        False,
        "--trust-proxy-headers",
        help="Rate-limit by the left-most X-Forwarded-For address (or PBD_TRUST_PROXY_HEADERS=1). Only behind a reverse proxy you control.",
    ),
    allowed_scan_roots: str | None = typer.Option(
        None,
        "--allowed-scan-roots",
        help="Comma-separated allowed scan directories (default: cwd)",
    ),
    cors_origins: str | None = typer.Option(
        None, "--cors-origins", help="Comma-separated allowed CORS origins"
    ),
    allow_unauthenticated: bool = typer.Option(
        False,
        "--allow-unauthenticated",
        help=(
            "Explicitly opt out of authentication when no API key is set "
            "(or set PBD_ALLOW_UNAUTHENTICATED=1). Without this, the server "
            "refuses to start unauthenticated."
        ),
    ),
    scan_workers: int | None = typer.Option(
        None,
        "--scan-workers",
        help="Worker-thread count for background scans (default: 2, or PBD_SCAN_WORKERS)",
    ),
) -> None:
    """Start the REST API server for scanning and analytics."""
    translate_func = i18n.get_translator()
    try:
        from pbd_toolkit.api.server import main as serve_main
    except ImportError:
        typer.echo(
            translate_func("The API module requires additional dependencies.")
            + "\n"
            + translate_func("Install them with:  pip install 'pbd-toolkit[api]'"),
            err=True,
        )
        raise typer.Exit(code=constants.EXIT_CONFIGURATION_ERROR)

    argv = ["--host", host, "--port", str(port), "--analytics-db", analytics_db]
    if reload:
        argv.append("--reload")
    if api_key:
        typer.echo(
            translate_func(
                "Warning: --api-key is deprecated because the key is visible in the process list; set PBD_API_KEY instead."
            ),
            err=True,
        )
        argv.extend(["--api-key", api_key])
    if trust_proxy_headers:
        argv.append("--trust-proxy-headers")
    if allowed_scan_roots:
        argv.extend(["--allowed-scan-roots", allowed_scan_roots])
    if cors_origins:
        argv.extend(["--cors-origins", cors_origins])
    if allow_unauthenticated:
        argv.append("--allow-unauthenticated")
    if scan_workers is not None:
        argv.extend(["--scan-workers", str(scan_workers)])
    serve_main(argv)
