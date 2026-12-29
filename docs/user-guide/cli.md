# Command Line Interface

Complete reference for all command-line options.

## Command

### `scan [path]` / `scan --path <path>`

Path to the root directory to scan recursively. You can provide it:
- as a positional argument (`scan /data`)
- via `--path /data`
- or via a config file (`path: /data`) if neither positional nor `--path` is provided

```bash
pbd-toolkit scan /var/data
# or, from source without installing:
python3 -m pbd_toolkit scan /var/data
```

**Note**: The tool will scan all subdirectories recursively.

## Analysis Methods

At least one of these must be specified:

### `--regex`

Enable regular expression-based pattern matching.

The scanner runs each search in a local Python process. Each chunk of up to
1,048,576 characters has a 10-second budget, including time waiting for a worker.
The remaining per-file time limit can shorten this budget. When a search times
out, the scanner stops it and keeps matches already received for validation.

```bash
pbd-toolkit scan /data --regex
```

Detects:
- German pension insurance numbers
- IBAN (German bank accounts)
- Email addresses
- IPv4 addresses
- Signal words (German)
- Private PGP keys

### `--ner`

Enable AI-based Named Entity Recognition.

```bash
pbd-toolkit scan /data --ner
```

Detects:
- Person names
- Locations
- Health data (experimental)
- Passwords (experimental)

**Note**: Requires the GLiNER model to be downloaded (see [Installation](../getting-started/installation.md)).

### `--spacy-ner`

Enable spaCy NER detection (optimized for German text).

```bash
pbd-toolkit scan /data --spacy-ner --spacy-model de_core_news_lg
```

**Options**:
- `--spacy-model`: Model to use (`de_core_news_sm`, `de_core_news_md`, `de_core_news_lg`)

**Note**: Requires spaCy and German model to be installed (see [Installation](../getting-started/installation.md)).

### `--pydantic-ai` (recommended)

Enable the unified LLM engine based on PydanticAI. This is the preferred way to use LLM-based detection and replaces the legacy `--ollama` / `--openai-compatible` flags.

```bash
# Local (Ollama)
pbd-toolkit scan /data --pydantic-ai --pydantic-ai-provider ollama --pydantic-ai-model llama3.2

# OpenAI
pbd-toolkit scan /data --pydantic-ai --pydantic-ai-provider openai \
  --pydantic-ai-api-key YOUR_KEY --pydantic-ai-model gpt-4o-mini

# Local (vLLM / LocalAI, OpenAI-compatible) - text only
# Note: many OpenAI-compatible clients require an API key string; local servers
# often ignore it. Use a dummy value like "local" if needed.
pbd-toolkit scan /data --pydantic-ai --pydantic-ai-provider openai \
  --pydantic-ai-base-url http://localhost:8000/v1 \
  --pydantic-ai-model <text-model> \
  --pydantic-ai-api-key local
```

**Options**:
- `--pydantic-ai-provider`: `ollama`, `openai`, `anthropic` (default: `openai`)
- `--pydantic-ai-model`: Model name (optional; provider default is used if omitted)
- `--pydantic-ai-api-key`: API key (or use provider-specific environment variables)
- `--pydantic-ai-base-url`: Base URL (for custom endpoints; with the `ollama` provider, default `http://localhost:11434`)

### `--multimodal` (images)

Enable real image analysis via an OpenAI-compatible vision endpoint (OpenAI / vLLM / LocalAI).

```bash
pbd-toolkit scan /data/images --multimodal \
  --multimodal-api-key YOUR_KEY \
  --multimodal-api-base https://api.openai.com/v1 \
  --multimodal-model gpt-4o-mini

# Local (vLLM)
pbd-toolkit scan /data/images --multimodal \
  --multimodal-api-base http://localhost:8000/v1 \
  --multimodal-model microsoft/llava-1.6-vicuna-7b

# Local (LocalAI)
pbd-toolkit scan /data/images --multimodal \
  --multimodal-api-base http://localhost:8080/v1 \
  --multimodal-model llava
```

**Options**:
- `--multimodal-api-base`: Endpoint that receives the images. Required, unless a non-default
  `--openai-api-base` is set or text already uses an OpenAI provider (then its endpoint is used).
  The scan stops with exit code 4 if no endpoint was chosen.
- `--multimodal-api-key`: API key (defaults to `--openai-api-key` or `OPENAI_API_KEY`)
- `--multimodal-model`: Vision-capable model name
- `--multimodal-timeout`: Timeout in seconds (default: `60`)

!!! note "Local endpoints"
    vLLM/LocalAI are typically OpenAI-compatible and often run without auth. If your endpoint does not require a key, you can omit `--multimodal-api-key`.

!!! note "Where data goes"
    `--multimodal` does not change where text is sent: with `--pydantic-ai-provider ollama`,
    text stays with Ollama. Before scanning, the tool logs a warning for every other machine
    that will receive text or images. With `--multimodal` as the only LLM option, text files
    are sent to the image endpoint as well.

### `--vector-search`

Enable vector-based semantic PII detection using sentence-transformers embeddings. Fully local – no API or GPU required.

```bash
# Standalone
pbd-toolkit scan /data --vector-search

# Higher recall (lower threshold)
pbd-toolkit scan /data --vector-search --vector-threshold 0.65

# Better multilingual (DE + EN) coverage
pbd-toolkit scan /data --vector-search \
    --vector-model paraphrase-multilingual-MiniLM-L12-v2

# Triage mode: skip chunks with no PII signal before the LLM
pbd-toolkit scan /data --vector-search --vector-triage \
    --pydantic-ai --pydantic-ai-provider ollama --pydantic-ai-model llama3.2

# Save FAISS index for cross-document analysis
pbd-toolkit scan /data --vector-search --vector-save-index ./output/my_index
```

**Options**:

| Flag | Default | Description |
|---|---|---|
| `--vector-search` | – | Enable the engine |
| `--vector-triage` | – | Use as pre-filter for other engines |
| `--vector-model` | `sentence-transformers/all-MiniLM-L6-v2` | Embedding model |
| `--vector-threshold` | `0.75` | Cosine similarity cut-off (0.0 – 1.0) |
| `--vector-save-index` | – | Path prefix to save FAISS index |
| `--vector-load-index` | – | Path prefix to load a saved FAISS index |
| `--vector-index-no-text` | off | Do not store chunk text in `<index>.meta` |
| `--vector-custom-exemplars` | – | Path to custom exemplar file (YAML or JSON) |

!!! warning "A saved index contains your documents"
    `--vector-save-index` writes two files. `<index>.faiss` holds the embeddings; `<index>.meta` holds the **raw text of every indexed chunk**, i.e. the PII the scan found, in plain JSON. Both are written with mode `0600`, and a warning is logged on save. Treat them like scan output. Pass `--vector-index-no-text` to keep only file path, chunk index and file hash in `.meta`; `pbd-toolkit query` then reports scores and file locations but no text previews.

**Installation**: `pip install "pbd-toolkit[vector]"`

**Triage mode** makes the vector engine act as a cheap gate: chunks without a semantic PII signal are never forwarded to NER or LLM engines. On typical document collections this reduces LLM API calls by 70–90 %.

**Custom exemplars** let you extend or override the built-in PII categories with domain-specific examples:

```bash
pbd-toolkit scan /data --vector-search --vector-custom-exemplars ./my_exemplars.yaml
```

See [Detection Methods – Vector Search](detection-methods.md#vector-search-engine) for full details including the exemplar file format.

### `--ollama` (legacy)

Enable Ollama LLM-based detection (local, offline).

```bash
pbd-toolkit scan /data --ollama --ollama-model llama3.2
```

**Options**:
- `--ollama-url`: Ollama API base URL (default: `http://localhost:11434`)
- `--ollama-model`: Model to use (default: `llama3.2`)

**Note**: Requires Ollama server to be running (see [Installation](../getting-started/installation.md)).

### `--openai-compatible`

Enable OpenAI-compatible API detection.

```bash
pbd-toolkit scan /data --openai-compatible \
    --openai-api-key YOUR_KEY \
    --openai-model gpt-4o-mini
```

**Options**:
- `--openai-api-base`: API base URL (default: `https://api.openai.com/v1`)
- `--openai-api-key`: API key (or set `OPENAI_API_KEY` environment variable)
- `--openai-model`: Model to use (default: `gpt-4o-mini`)

!!! note "Legacy flags"
    `--ollama` and `--openai-compatible` are legacy LLM flags kept for compatibility. Prefer `--pydantic-ai` for new usage.

## Optional Arguments

### `--mode`

Execution mode controlling the speed/stability trade-off (default: `balanced`).

**Options:**
- `safe`: Minimal resource usage (single worker). Recommended for model-heavy scans (GLiNER/LLM) on constrained machines.
- `balanced`: Reasonable throughput with conservative engine locking (default).
- `fast`: Higher parallelism for maximum throughput (best for many small files + regex-heavy workloads).

```bash
pbd-toolkit scan /data --regex --mode fast
pbd-toolkit scan /data --ner --mode safe
```

### `--jobs`

Number of parallel file workers. Overrides `--mode`.

```bash
pbd-toolkit scan /data --regex --jobs 8
```

### `--outname`

Custom string to include in output file names.

```bash
pbd-toolkit scan /data --regex --outname "scan-2024"
```

Output: `2024-01-15 10-30-00 scan-2024_findings.csv`

### `--whitelist`

Path to a text file containing exclusion patterns (one per line).

```bash
pbd-toolkit scan /data --regex --whitelist stopwords.txt
```

Example `stopwords.txt`:
```
info@
noreply@
example.com
```

Any finding containing these strings will be excluded from output.

Each whitelist check has up to two seconds, subject to the same worker queue
and file deadline as regex detection. If the check times out or fails, the
finding and the unchecked remainder of that batch pass through the other
filters. Only a completed whitelist match can exclude a finding.

### `--stop-count`

Stop analysis after processing N files (useful for testing).

```bash
pbd-toolkit scan /data --regex --stop-count 100
```

**Note**: The count refers to files that are eligible for analysis (supported file types), not every file encountered on disk.

### `--output-dir`

Directory for output files (default: `./output/`).

```bash
pbd-toolkit scan /data --regex --output-dir ./results/
```

On Linux and macOS, only the user who runs the scan can read new files: findings, log and
statistics, the copies made by `--redact` and `--pseudonymize`, and the analytics database
get mode `0600`. To share a result, change its mode, for example `chmod 640 results/*`. A
file that already exists keeps its mode. On Windows, the permissions of the directory apply.

In Docker, the files belong to the user in the container (UID 1000). If your user ID is
different, add `--user "$(id -u):$(id -g)"` so that you can read them.

### `--format`

Output format for findings (default: `csv`).

Options:
- `csv` adds a leading apostrophe to formula-like text, including phone numbers with a leading plus.
- `csv-raw` preserves original CSV values for machine imports. Never open raw files in a spreadsheet.
- `json`: JSON with metadata
- `jsonl`: JSON Lines (streaming; one match per line, final `_metadata` line)
- `xlsx` stores literal text and numeric scores in separate cell types.

See [output formats](output-formats.md) for CSV migration, import settings and XLSX limits.
An explicit `--format csv` overrides a configured raw export.

```bash
pbd-toolkit scan /data --regex --format json
```

### `--no-header`

Omit the findings header in CSV, raw CSV and XLSX output.

```bash
pbd-toolkit scan /data --regex --no-header
```

### `--statistics-mode`

Generate privacy-focused aggregated statistics output (JSON) **without writing PII instances**.

```bash
pbd-toolkit scan /data --regex --ner --statistics-mode
```

### `--statistics-strict`

Strict privacy statistics mode: do not keep file paths in memory (some unique-file metrics become `null`), and do not record the scan root in the statistics file (`metadata.scan_path` is `null`).

```bash
pbd-toolkit scan /data --regex --ner --statistics-mode --statistics-strict
```

### `--statistics-output`

Custom output path for the statistics JSON file.

```bash
pbd-toolkit scan /data --regex --statistics-mode --statistics-output ./stats.json
```

### `--verbose`, `-v`

Enable verbose output with detailed logging and progress bar.

```bash
pbd-toolkit scan /data --regex --verbose
```

Includes:
- Detailed file processing information
- Progress bar (exact total is only shown if progress estimation is enabled; see `PII_TOOLKIT_PROGRESS_ESTIMATE`)
- Debug messages
- Console output in addition to log file

### `--quiet`, `-q`

Suppress all output except errors. Useful for automation and scripts where only errors are relevant.

```bash
pbd-toolkit scan /data --regex --quiet
```

**Note**: When `--quiet` is specified:
- Only error messages are shown to console
- Summary output is suppressed
- Log file still contains all information
- Exit codes are still returned for automation

### Version

Show the installed package version:

```bash
pbd-toolkit --version
# or
pbd-toolkit -V
```

### `--config`

Path to configuration file (YAML or JSON). CLI arguments override config file values.

```bash
pbd-toolkit scan /data --config config.yaml
```

**Example config.yaml:**
```yaml
regex: true
ner: true
format: "json"
verbose: false
```

**Example config.json:**
```json
{
  "regex": true,
  "ner": true,
  "format": "json"
}
```

**Note**: CLI arguments take precedence over config file values. The scan path can be provided as positional `<path>`, via `--path`, or inside the config file as `path: ...`.

### `--redact`, `--redact-dir`

Write copies with findings replaced by `[REDACTED:TYPE]` in `--redact-dir` (default `<output-dir>/redacted/`). Binary formats get a `.redacted.txt` summary.

For both redaction and pseudonymization, the tool locates all case-insensitive occurrences of each detected value in the source text, even when the report is deduplicated. If a value cannot be located literally, for example after decoding HTML entities, the tool logs a warning and skips that copy. Check the output file count and review the copies before sharing. The regular findings report still contains the original values. Whitelisted and undetected values can remain in the copies.

### `--pseudonymize`, `--pseudonymize-dir`, `--pseudonymize-key-file`

Like `--redact`, but findings are replaced with realistic-looking fake values (names, e-mail addresses, IBAN-shaped strings, ...) so documents stay readable and usable as test data. Output goes to `--pseudonymize-dir` (default: `<output-dir>/pseudonymized/`).

Pseudonyms are derived from `HMAC-SHA256(key, type || text)`:

- **Without `--pseudonymize-key-file`** every run uses a fresh random key. The same value is replaced consistently *within* the run, but two runs produce different pseudonyms. Nobody can confirm a guess ("is this pseudonym Anna Müller?") because the key is never stored.
- **With `--pseudonymize-key-file PATH`** the key is read from `PATH` (hex-encoded) and created there with mode `0600` on first use. Reusing the file keeps pseudonyms stable across scans. Whoever holds the key can confirm guesses against the output, so keep it outside the output directory and out of version control.

```bash
pbd-toolkit scan /data --regex --pseudonymize \
    --pseudonymize-key-file ~/.config/pbd-toolkit/pseudonym.key
```

!!! warning "Behaviour change"
    Earlier versions seeded pseudonyms from an unkeyed `md5(text)`, which made them globally stable but trivially reversible by dictionary attack. If you relied on cross-run stability, pass a key file.

### `--profile`

Load a built-in scan profile. Profile values are applied first; any flag you pass explicitly on the command line overrides the profile, and a `--config` file overrides the profile as well.

```bash
pbd-toolkit scan /data --profile ci
```

Available profiles: `quick`, `standard`, `deep`, `gdpr-audit`, `ci`, `medical`, `credentials` (see `pbd_toolkit/core/profiles.py` for the exact values, or `GET /api/v1/system/profiles` on the API server).

### `--min-severity`

Only include findings at or above this severity in the output: `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`.

### `--fail-on-severity`

Exit with code `5` (`EXIT_FINDINGS_ABOVE_THRESHOLD`) if any finding at or above the given severity is present. The scan still completes and writes its output; the exit code is meant as a CI/CD gate.

```bash
pbd-toolkit scan ./src --regex --fail-on-severity HIGH --quiet
```

The `ci` and `credentials` profiles set `fail_on_severity: HIGH`.

### `--fail-on-incomplete`

Exit with code `6` (`EXIT_SCAN_INCOMPLETE`) if any content was not read. This covers files
of an unsupported type, files that failed or were only partly read, files without text (such
as scanned PDFs without OCR), unreadable directories, and a scan that ended at `--stop-count`.

Regex and whitelist timeouts and worker failures count as incomplete even if
the file produced zero findings. The JSON report and API session coverage show
`complete: false` and count the file under `files.partly_scanned`. Incremental
scans retry the file. An API session can have status `completed` and still
have incomplete coverage.

Use `--exclude` for files that do not matter, so that every file is either read or left out
on purpose:

```bash
pbd-toolkit scan /data --regex --fail-on-incomplete --exclude "*.exe" --exclude "*.mp4"
```

Without the option, the summary and the output metadata still show what was not read. If
`--fail-on-severity` also applies, its exit code `5` takes precedence.

### `--incremental`

Skip files that were scanned completely before, had no finding and have not changed.

```bash
pbd-toolkit scan /data --regex --incremental --cache-path ./scan-cache.db
```

- Files with findings, errors or skipped content are always scanned again. Reports,
  `--fail-on-severity` and redaction therefore cover the same findings as a full scan.
- Every file is scanned again if anything changes that decides what is found: engines,
  models, patterns, thresholds, the whitelist, the tool or an installed package.
- The cache is stored in the output directory unless you set `--cache-path`. It contains
  file paths and checksums, but no findings, and only its owner can read it.
- The summary shows how many files were skipped as unchanged.
- A model that changes under the same name, for example behind an LLM endpoint, is not
  noticed. Delete the cache file after such a change.
- The option has no effect together with `--vector-save-index`, because the saved index
  must contain every file.

### `--summary-format`

Format for summary output. Use `json` for machine-readable output.

```bash
pbd-toolkit scan /data --regex --summary-format json
```

**Options:**
- `human` (default): Human-readable text output
- `json`: Machine-readable JSON output

**Example JSON output:**
```json
{
  "start_time": "2024-01-01T10:00:00",
  "end_time": "2024-01-01T10:05:00",
  "duration_seconds": 300.0,
  "statistics": {
    "files_scanned": 1000,
    "files_analyzed": 950,
    "matches_found": 42,
    "errors": 2,
    "throughput_files_per_sec": 3.17
  },
  "output_file": "./output/2024-01-01 10-00-00_findings.csv",
  "output_directory": "./output/",
  "errors_summary": {
    "Permission denied": 2
  }
}
```

## Environment Variables

### `LANGUAGE`

Set `LANGUAGE=de` for German help, progress, diagnostics and summaries.
English is the default, including for unsupported language codes.
Command names, flags and machine-readable results stay the same.

```bash
LANGUAGE=de pbd-toolkit scan --help
LANGUAGE=de pbd-toolkit scan /data --regex
LANGUAGE=en pbd-toolkit scan /data --regex
```

### `PII_TOOLKIT_PROGRESS_ESTIMATE`

Enable a pre-scan pass to estimate the total number of files for an exact progress bar total.

**Note**: This may significantly increase runtime on large directory trees because it performs an additional directory walk.

```bash
PII_TOOLKIT_PROGRESS_ESTIMATE=1 pbd-toolkit scan /data --regex --verbose
```

## Examples

### Basic Scan

```bash
pbd-toolkit scan /var/data-leak --regex
```

### Full Featured Scan

```bash
pbd-toolkit \
  scan /var/data-leak/ \
  --regex \
  --ner \
  --format json \
  --outname "comprehensive-analysis" \
  --whitelist ./whitelist.txt \
  --output-dir ./results/ \
  --verbose
```

### Quick Test

```bash
pbd-toolkit scan /data --regex --stop-count 50 --verbose
```

### English Interface

```bash
LANGUAGE=en pbd-toolkit scan /data --regex --ner
```

## Output

The tool generates:

1. **Findings File**: `[timestamp]_findings.[format]`
   - All detected PII matches
   - Format depends on `--format` option

2. **Log File**: `[timestamp]_log.txt`
   - Execution details
   - File statistics
   - Errors and warnings

3. **Console Summary** (always shown):
   - Quick statistics
   - Performance metrics
   - Error summary

## Exit Codes

The tool uses standardized exit codes for automation and scripting:

- `0` (`EXIT_SUCCESS`): Analysis completed successfully
- `1` (`EXIT_GENERAL_ERROR`): General error occurred
- `2` (`EXIT_INVALID_ARGUMENTS`): Invalid command-line arguments
- `3` (`EXIT_FILE_ACCESS_ERROR`): File access error (reserved for future use)
- `4` (`EXIT_CONFIGURATION_ERROR`): Configuration error, or a requested detection engine is not available (the scan is not started)
- `5` (`EXIT_FINDINGS_ABOVE_THRESHOLD`): Scan succeeded, but findings at or above the `--fail-on-severity` level were found
- `6` (`EXIT_SCAN_INCOMPLETE`): Scan succeeded, but content was not read and `--fail-on-incomplete` is set

See [Exit Codes Documentation](../EXIT_CODES.md) for detailed information and usage examples.

## Getting Help

Display help message:

```bash
pbd-toolkit --help
```

## Prune analytics history

Retention is off by default. Upgrades, scans, reports and the API never run
`prune` automatically. Choose an existing analytics database, a positive
number of days and a source for each invocation.

Preview the counts for a 90-day policy covering CLI and API scans.

```bash
pbd-toolkit prune --db .pbd_analytics.db --retention-days 90 --source all --dry-run
```

```json
{"dry_run": true, "findings": 24, "engine_stats": 3, "file_type_stats": 5, "scan_sessions": 3}
```

Omitting both mode flags also previews the counts. Review the totals and
the selected database before running the deletion command. **`--execute`
commits the deletion without an interactive prompt.**

```bash
pbd-toolkit prune --db .pbd_analytics.db --retention-days 90 --source all --execute
```

- `--db` selects one existing analytics database (schema 1 or 2). The command
  neither creates a database nor upgrades its schema.
- `--source cli` selects command-line scans. `--source api` selects API scans.
  `--source all` includes every source, including legacy rows with no source.
  The scope covers every scan path in that selection.
- `--retention-days` counts consecutive 24-hour periods back from the UTC
  instant at the start of the command. Only sessions with stored status
  `completed` and a `finished_at` **strictly before** that cutoff qualify.
  For a run at 12:00 UTC on 31 May with 30 days of retention, a scan that
  finished at exactly 12:00 UTC on 1 May stays. An earlier completion qualifies.
  The start time and daylight saving changes do not affect the decision.
- Missing, invalid or timezone-free completion times stay in the database.
  Running, failed and interrupted scans stay, even if a heartbeat has expired.
  A completed scan with partial file coverage can qualify.

Each invocation computes its own cutoff and selection. Counts can change
between preview and execution. Execution reserves SQLite's writer lock
before selecting sessions and deletes findings, engine statistics, file-type
statistics and sessions in one transaction. Other writers may have to wait.
Run large deletions outside busy scanning periods.

Successful runs return exit code 0 and a JSON object with the mode and row
counts only. With `--execute`, `dry_run` is false. A database failure returns
1 and rolls back pending changes. Invalid arguments, including both mode
flags together, return 2. Reports and API aggregates use the remaining history.
Exports, scan caches and backups have separate lifecycles.

For scheduling, backups and space reclamation, see
[Analytics database retention](../about/security-analysis.md#analytics-database-retention).

## Query

Query a saved FAISS vector index for semantically similar chunks. Useful for ad-hoc investigation of documents already indexed with `--vector-save-index`.

```bash
# Basic query (human-readable output)
pbd-toolkit query ./output/my_index "patient medical record"

# Short option
pbd-toolkit query ./output/my_index -q "Kreditkartennummer"

# Return top 10 results with lower threshold
pbd-toolkit query ./output/my_index "IBAN" --top-k 10 --threshold 0.60

# Machine-readable JSON output (for scripting / CI)
pbd-toolkit query ./output/my_index "SSH private key" --format json
```

**Arguments**:
- `<index>` (required): Path prefix of the saved index (the `.faiss` and `.meta` files must exist at `<index>.faiss` and `<index>.meta`)
- `<query>` (optional positional): Query text

**Options**:

| Flag | Default | Description |
|---|---|---|
| `--query` / `-q` | – | Query text (alternative to positional argument) |
| `--top-k` / `-k` | `5` | Number of results to return |
| `--threshold` | `0.70` | Minimum cosine similarity for a result |
| `--model` | `sentence-transformers/all-MiniLM-L6-v2` | Embedding model (must match the model used during indexing) |
| `--format` | `human` | Output format: `human` or `json` |

**Example output (human)**:

```
Index: ./output/my_index  (42 chunks)
Query: "patient medical record"  threshold=0.70

[1] score=0.847  file=/data/patient_records/2023/q4.pdf
    Chunk: "Der Patient wurde am 14.03.2023 mit der Diagnose..."

[2] score=0.812  file=/data/emails/clinic_ref.eml
    Chunk: "Bitte übermitteln Sie die Krankenakte des Patienten..."
```

**Example output (JSON)**:

```json
[
  {
    "rank": 1,
    "score": 0.847,
    "file": "/data/patient_records/2023/q4.pdf",
    "chunk": "Der Patient wurde am 14.03.2023 mit der Diagnose..."
  }
]
```

The index contains only text in which the scan found PII. If it cannot be loaded, the command
ends with exit code 1.

**Requirements**: `pip install "pbd-toolkit[vector]"`

## Doctor

Validate configuration and optional dependencies:

```bash
pbd-toolkit doctor
pbd-toolkit doctor --json
pbd-toolkit doctor --strict
```
