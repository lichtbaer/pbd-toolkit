# Changelog

Changes that users notice. The format follows [Keep a Changelog](https://keepachangelog.com/),
the versions follow [Semantic Versioning](https://semver.org/). Before 1.0, a minor version
(0.9 to 0.10) may contain changes that need action.

## [Unreleased]

### Added

- German CLI help, scan progress, diagnostics and summaries with
  [`LANGUAGE=de`](docs/user-guide/cli.md#language). English remains the
  default. Machine-readable output keeps the same fields and codes.

- [Analytics retention](docs/user-guide/cli.md#prune-analytics-history) with
  `pbd-toolkit prune`. Preview counts for completed scans by database, age
  and source. Deletion requires `--execute` and is disabled by default.
- CPython 3.13 support on Linux x86-64. CI tests the same release wheel
  on 3.12 and 3.13. See the [tested profiles](docs/getting-started/installation.md#python-313-compatibility).

### Changed

- Python integrations receive frozen snapshots of scan, engine, output and
  runtime settings. Set options on `Config` before constructing components.
  Registered engine factories now receive [`EngineConfig`](docs/developer/architecture.md#scoped-configuration).
  CLI flags and configuration file formats stay the same.

- CLI and REST scans share typed options. Explicit values, including false
  and zero, override profile settings. A supplied REST engine list takes
  precedence over engines in a profile. CLI-only scan options in a REST
  request return HTTP 422.

- CSV reports prefix formula-like text with an apostrophe, including phone
  numbers with a leading plus. For unchanged fields in automated imports,
  switch to `--format csv-raw`. Keep raw CSV away from spreadsheets.
- XLSX reports store findings and metadata as literal text while keeping
  numeric scores. Oversized scalar text fails the export. Long JSON metadata
  spans consecutive rows with the same key. See the [migration notes](docs/user-guide/output-formats.md).

### Fixed

- The GLiNER extra now requires GLiNER 0.2.31 or later in the 0.2 series
  and Transformers 5.27.1 or later in the 5.x series. This fixes an import
  failure with PyTorch 2.16.
- Reports and failed database setup close SQLite connections. Rejected
  scan configurations no longer leave an empty findings file open.

- Captures inside a regex rule no longer shift the labels or validators of later
  rules. Existing JSON and YAML entries may keep `regex_compiled_pos`. Replace
  numeric backreferences and conditions with [named references](docs/developer/config-reference.md#matching-and-migration).
  Invalid regex rules now stop regex scans and `test-pattern` with a configuration error.
- REST scans honor `incremental: true`. The service reuses a private cache
  until shutdown and reports skipped files in `coverage.files.unchanged`.
  See [API cache requirements](docs/user-guide/api-server.md#incremental-scans).

- Regex and whitelist timeouts now stop the running search. Scans retain
  completed findings and mark the file as partly scanned. An interrupted
  whitelist check keeps the unchecked findings visible.
- MSG scans no longer copy extracted text, source filenames or engine exception
  details into verbose processing logs or diagnostic error summaries. Findings
  and structured coverage reports still retain the original evidence.

## [0.9.0] - 2026-12-22

The first release. The lists below are for users who ran an earlier state from source.

### Changed: action needed

- All code is in the package `pbd_toolkit`. `python -m core.cli` is now
  `python -m pbd_toolkit`, and imports need the prefix `pbd_toolkit.`. The `pbd-toolkit`
  command is unchanged.
- Python 3.11 or newer is required.
- `--multimodal` needs a chosen endpoint. Images and text are no longer sent to OpenAI by
  default; the scan stops with exit code 4 instead.
- A scan stops with exit code 4 if a requested engine is not available.
- `serve` refuses to start without an API key, unless `--allow-unauthenticated` is given.
- Analytics API: totals cover the latest completed scan of each path instead of adding up
  repeated scans. In `/engines`, `processing_time` replaces `avg_processing_time`, and
  `total_files` is removed. `config_summary` is an object instead of a JSON string.
- New result files can only be read by the user who ran the scan (mode `0600`).

### Added

- Every scan reports what it did not read. `--fail-on-incomplete` turns this into exit code 6.
- Attachments of MSG and MBOX mails, documents and archives inside ZIP archives, and all text
  columns of SQLite databases are read.
- The analytics database, `report` and the API show whether a scan was complete, and why it
  failed. Existing databases are migrated automatically.
- Before a scan, a warning names every remote host that will receive content.
- The installed package contains the German translation (`LANGUAGE=de`).

### Fixed

- Incremental scans report the same findings as full scans. Before, `--fail-on-severity`
  passed on the second run.
- Failures of a detection engine are reported as errors instead of looking like "no findings".
- `pbd-toolkit report` shows the findings of each scan; it always showed 0.
- Analytics: folder names, findings per file type, engine times and the trend are correct.
  Scans that were killed are shown as interrupted, and their findings no longer count.
- Pseudonyms can no longer be recovered by guessing names: they depend on a secret key.
- `export-config` no longer writes API keys to the file.
- `pbd-toolkit query` works with a saved index, and reports an index that it cannot load
  instead of "no results". The extra `vector` now installs `faiss-cpu`, which both need.
