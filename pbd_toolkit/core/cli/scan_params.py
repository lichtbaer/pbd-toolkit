"""Typer parameters for scan inputs, execution and output. Defaults come from ScanOptions."""

import typer

from pbd_toolkit.core.scan_options import ScanOptions

# Optional path (positional or flag). If neither is provided, it can come from --config.
path = typer.Argument(
    ScanOptions.path,
    help="Root directory under which to recursively search for PII",
)
path_opt = typer.Option(
    None,
    "--path",
    help="Root directory under which to recursively search for PII (alternative to positional PATH)",
)

# File type detection
use_magic_detection = typer.Option(
    ScanOptions.use_magic_detection,
    "--use-magic-detection",
    help="Enable file type detection using magic numbers (file headers)",
)
magic_fallback = typer.Option(
    ScanOptions.magic_fallback,
    "--magic-fallback/--no-magic-fallback",
    help="Use magic detection as fallback when extension doesn't match (default: True)",
)

# Optional arguments
outname = typer.Option(
    ScanOptions.outname,
    "--outname",
    help="Optional parameter; string which to include in the file name of all output files",
)
whitelist = typer.Option(
    ScanOptions.whitelist,
    "--whitelist",
    help="Optional parameter; relative path to a text file containing one string per line. These strings will be matched against potential findings to exclude them from the output.",
)
stop_count = typer.Option(
    ScanOptions.stop_count,
    "--stop-count",
    help="Optional parameter; stop analysis after N files",
)
output_dir = typer.Option(
    ScanOptions.output_dir,
    "--output-dir",
    help="Directory for output files (default: ./output/)",
)
format = typer.Option(
    ScanOptions.format,
    "--format",
    help="Findings format (default csv). Use csv-raw only for machine imports, never for spreadsheets.",
    case_sensitive=False,
)
summary_format = typer.Option(
    ScanOptions.summary_format,
    "--summary-format",
    help="Format for summary output (default: human). Use 'json' for machine-readable output.",
    case_sensitive=False,
)
mode = typer.Option(
    ScanOptions.mode,
    "--mode",
    help="Execution mode: safe (low resource), balanced (default), fast (max throughput)",
    case_sensitive=False,
)
jobs = typer.Option(
    ScanOptions.jobs,
    "--jobs",
    help="Number of parallel file workers (overrides --mode).",
)
no_header = typer.Option(
    ScanOptions.no_header,
    "--no-header",
    help="Omit the findings header in CSV, raw CSV and XLSX reports.",
)
deduplicate = typer.Option(
    ScanOptions.deduplicate,
    "--deduplicate",
    help="Remove duplicate findings with identical text, file, and type across all engines",
)
confidence_fusion = typer.Option(
    ScanOptions.confidence_fusion,
    "--confidence-fusion",
    help="When multiple engines detect the same PII, merge their confidence scores (max + corroboration bonus). Implies deduplication.",
)
structured_validation = typer.Option(
    ScanOptions.structured_validation,
    "--structured-validation/--no-structured-validation",
    help="Checksum-validate structured findings (IBAN, credit card, tax ID, BIC) from all engines, not just regex, discarding invalid ones (default: on).",
)
text_chunk_size = typer.Option(
    ScanOptions.text_chunk_size,
    "--text-chunk-size",
    help="Split large texts into overlapping chunks of this size for NER engines (0 = disabled). Recommended: 2000",
)
text_chunk_overlap = typer.Option(
    ScanOptions.text_chunk_overlap,
    "--text-chunk-overlap",
    help="Number of characters shared between adjacent text chunks (default: 200)",
)
statistics_mode = typer.Option(
    ScanOptions.statistics_mode,
    "--statistics-mode",
    help="Generate privacy-focused statistics output (aggregated by dimension and module, no PII data)",
)
statistics_strict = typer.Option(
    ScanOptions.statistics_strict,
    "--statistics-strict",
    help="Strict privacy statistics mode: do not keep file paths in memory (some file-unique metrics become null).",
)
statistics_output = typer.Option(
    ScanOptions.statistics_output,
    "--statistics-output",
    help="Path for statistics JSON output file (default: auto-generated in output directory)",
)

# Confidence filtering
min_confidence = typer.Option(
    ScanOptions.min_confidence,
    "--min-confidence",
    help="Minimum confidence score (0.0-1.0) to include a finding. Regex matches without validation default to 0.8, validated matches to 1.0.",
)

# Context extraction
context_chars = typer.Option(
    ScanOptions.context_chars,
    "--context-chars",
    help="Number of surrounding characters to capture around each finding for context (0 = disabled, recommended: 50-100)",
)

# Redaction
redact = typer.Option(
    ScanOptions.redact,
    "--redact",
    help="Create redacted copies of files with PII replaced by [REDACTED:TYPE] placeholders",
)
redact_dir = typer.Option(
    ScanOptions.redact_dir,
    "--redact-dir",
    help="Directory for redacted output files (default: output_dir/redacted/)",
)

# Pseudo-anonymization
pseudonymize = typer.Option(
    ScanOptions.pseudonymize,
    "--pseudonymize",
    help="Create pseudo-anonymized copies with realistic fake values instead of [REDACTED:TYPE]",
)
pseudonymize_dir = typer.Option(
    ScanOptions.pseudonymize_dir,
    "--pseudonymize-dir",
    help="Directory for pseudo-anonymized output files (default: output_dir/pseudonymized/)",
)
pseudonymize_key_file = typer.Option(
    ScanOptions.pseudonymize_key_file,
    "--pseudonymize-key-file",
    help="Hex key file that keeps pseudonyms stable across scans (created with mode 0600 if missing). Without it each run uses a fresh random key. Keep it out of the output directory.",
)

# Webhook notification
webhook_url = typer.Option(
    ScanOptions.webhook_url,
    "--webhook-url",
    help="POST scan summary as JSON to this URL when the scan completes",
)

# Incremental scanning
incremental = typer.Option(
    ScanOptions.incremental,
    "--incremental",
    help="Skip files that had no findings in the last complete scan and have not changed since. Changed scan options trigger a full scan.",
)
cache_path = typer.Option(
    ScanOptions.cache_path,
    "--cache-path",
    help="Path to the incremental scan cache database (default: .pbd_scan_cache.db in the output directory).",
)

# Output options
verbose = typer.Option(
    ScanOptions.verbose,
    "-v",
    "--verbose",
    help="Enable verbose output with detailed logging",
)
quiet = typer.Option(
    ScanOptions.quiet, "-q", "--quiet", help="Suppress all output except errors"
)

# Config file
config = typer.Option(
    None,
    "--config",
    help="Path to configuration file (YAML or JSON). CLI arguments override config file values.",
)

# Analytics
analytics = typer.Option(
    ScanOptions.analytics,
    "--analytics",
    help="Persist scan results to an analytics database for dashboards and trend analysis (no PII text stored)",
)
analytics_db = typer.Option(
    ScanOptions.analytics_db,
    "--analytics-db",
    help="Path to the analytics database file (default: .pbd_analytics.db)",
)

# Severity filtering and CI/CD gate
min_severity = typer.Option(
    ScanOptions.min_severity,
    "--min-severity",
    help="Only include findings at or above this severity in output: LOW, MEDIUM, HIGH, CRITICAL",
    case_sensitive=False,
)
fail_on_severity = typer.Option(
    ScanOptions.fail_on_severity,
    "--fail-on-severity",
    help="Exit with code 5 if any finding at or above this severity is found (for CI/CD pipelines): LOW, MEDIUM, HIGH, CRITICAL",
    case_sensitive=False,
)
fail_on_incomplete = typer.Option(
    ScanOptions.fail_on_incomplete,
    "--fail-on-incomplete",
    help="Exit with code 6 if any content was not read: unsupported, failed or partly read files, files without text. Use --exclude for files that do not matter.",
)

# Path exclusion
exclude = typer.Option(
    [],
    "--exclude",
    help="Glob pattern to exclude from scanning (can be repeated). E.g. 'tests/', '**/*.bak'",
)

# Scan profile
profile = typer.Option(
    ScanOptions.profile,
    "--profile",
    help="Load a built-in scan profile (quick, standard, deep, gdpr-audit, ci, medical, credentials). CLI arguments override profile values.",
    case_sensitive=False,
)
