"""Present CLI scan results, run requested integrations and apply exit codes."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import typer

from pbd_toolkit.core import constants, i18n

if TYPE_CHECKING:
    from pbd_toolkit.core.cli.common import OutputPaths
    from pbd_toolkit.core.config import Config
    from pbd_toolkit.core.scan_options import ScanOptions
    from pbd_toolkit.core.scan_runner import ScanRunResult


def present_results(
    run_result: ScanRunResult,
    args: ScanOptions,
    config_obj: Config,
    paths: OutputPaths,
    translate_func: Callable[[str], str],
) -> None:
    from pbd_toolkit.core import scan_reporting

    output_dir = paths.directory
    context = run_result.context
    errors = run_result.errors
    file_risk_scores = run_result.file_risk_scores
    matches_by_file = run_result.matches_by_file

    # The runner writes output internally and translates OutputError into an
    # exit code rather than raising ``typer.Exit``.  Surface write failures here
    # before running side effects, mirroring the legacy ordering.
    if run_result.exit_code not in (
        constants.EXIT_SUCCESS,
        constants.EXIT_FINDINGS_ABOVE_THRESHOLD,
        constants.EXIT_SCAN_INCOMPLETE,
    ):
        raise typer.Exit(code=run_result.exit_code)

    # Post-scan integrations (redaction, pseudonymization, webhook) are
    # extracted into independently testable handlers (issue #80); the CLI
    # only decides *whether* to run each one and how to present the result.
    from pbd_toolkit.core.post_scan import (
        WebhookHandler,
        build_pseudonymization_handler,
        build_redaction_handler,
    )

    quiet = args.quiet

    # Redaction: create redacted copies if requested
    if args.redact and matches_by_file:
        redaction_handler = build_redaction_handler(args.redact_dir, output_dir)
        redacted_paths = redaction_handler.handle(run_result, logger=context.logger)
        if redacted_paths and not quiet:
            typer.echo(
                "\n"
                + translate_func("Redacted {} files to: {}").format(
                    len(redacted_paths), redaction_handler.output_dir
                )
            )

    # Pseudo-anonymization: create files with realistic fake replacements
    if args.pseudonymize and matches_by_file:
        pseudo_handler = build_pseudonymization_handler(
            args.pseudonymize_dir,
            output_dir,
            key_file=args.pseudonymize_key_file,
        )
        pseudo_paths = pseudo_handler.handle(run_result, logger=context.logger)
        if pseudo_paths and not quiet:
            typer.echo(
                "\n"
                + translate_func("Pseudo-anonymized {} files to: {}").format(
                    len(pseudo_paths), pseudo_handler.output_dir
                )
            )

    # Webhook: POST scan summary to configured URL
    webhook_url = args.webhook_url
    if webhook_url:
        webhook_result = WebhookHandler(
            url=webhook_url, scan_path=str(config_obj.scan.path)
        ).handle(run_result, logger=context.logger)
        if not quiet:
            if webhook_result.delivered:
                typer.echo(
                    "\n"
                    + translate_func("Webhook delivered (HTTP {}): {}").format(
                        webhook_result.status_code, webhook_url
                    )
                )
            else:
                typer.echo(
                    "\n"
                    + translate_func("Webhook delivery failed: {}").format(
                        webhook_result.error
                    ),
                    err=True,
                )

    # Console summary
    if not quiet:
        scan_reporting.print_console_summary(
            context.for_reporting(),
            errors,
            file_risk_scores,
            matches_by_file,
            paths.findings,
            output_dir,
            summary_format=args.summary_format,
        )

    # CI/CD severity gate: exit with code 5 if threshold is exceeded. The runner
    # already computed the decision; the CLI owns the message + exit semantics.
    fail_sev = config_obj.output.fail_on_severity
    if fail_sev and run_result.findings_above_threshold:
        if not quiet:
            typer.echo(
                "\n"
                + translate_func(
                    "[fail-on-severity] Findings at or above {} detected. Exiting with code {}."
                ).format(
                    i18n.risk_label(fail_sev.upper(), translate_func),
                    constants.EXIT_FINDINGS_ABOVE_THRESHOLD,
                ),
                err=True,
            )
        raise typer.Exit(code=constants.EXIT_FINDINGS_ABOVE_THRESHOLD)

    if run_result.exit_code == constants.EXIT_SCAN_INCOMPLETE:
        if not quiet:
            typer.echo(
                "\n"
                + translate_func(
                    "[fail-on-incomplete] Not all content was read. Exiting with code {}."
                ).format(constants.EXIT_SCAN_INCOMPLETE),
                err=True,
            )
        raise typer.Exit(code=constants.EXIT_SCAN_INCOMPLETE)
