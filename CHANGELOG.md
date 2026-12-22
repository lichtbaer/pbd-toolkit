# Changelog

Changes that users notice. The format follows [Keep a Changelog](https://keepachangelog.com/),
the versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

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
- New result files can only be read by the user who ran the scan (mode `0600`).

### Added

- Every scan reports what it did not read. `--fail-on-incomplete` turns this into exit code 6.
- Attachments of MSG and MBOX mails, documents and archives inside ZIP archives, and all text
  columns of SQLite databases are read.
- Before a scan, a warning names every remote host that will receive content.
- The installed package contains the German translation (`LANGUAGE=de`).

### Fixed

- Incremental scans report the same findings as full scans. Before, `--fail-on-severity`
  passed on the second run.
- Failures of a detection engine are reported as errors instead of looking like "no findings".
- Pseudonyms can no longer be recovered by guessing names: they depend on a secret key.
- `export-config` no longer writes API keys to the file.
- `pbd-toolkit query` works with a saved index.
