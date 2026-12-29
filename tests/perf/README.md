# Performance E2E Runner

This directory provides an end-to-end performance runner for the CLI using
the `Testdaten/synthetic_data_collection` dataset. It produces JSON reports
per scenario and an aggregate summary.

The repository includes 25 synthetic P0 files. The offline `regex_smoke` scenario
scans all of them without a stop limit so that coverage can report a complete run.
Expect 14 findings in 13 files. For regeneration and per-file checks see the
[P0 instructions](../../eval/p0.md).

## Quick Start

List scenarios:

```
python tests/perf/runner.py --list
```

Run a single scenario:

```
python tests/perf/runner.py --scenario regex_smoke
```

Run all scenarios:

```
python tests/perf/runner.py --all
```

Reports are written to `tests/perf/reports/` (ignored by git).

## Scenario Configuration

Scenarios live in `tests/perf/scenarios.json`:

- `name`: Scenario identifier.
- `path`: Dataset path to scan.
- `args`: CLI flags for `pbd_toolkit.core.cli` (e.g. `["--regex"]`).
- `stop_count`: Optional limit to keep runs short.
- `runs`: Number of repeated runs for the same scenario.
- `exclude_extensions`: Optional list of file extensions to skip.

The runner ensures `--summary-format json` and writes output files to
`tests/perf/reports/output` by default.

## Notes

- The dataset path already excludes `Testdaten/Review` and `Testdaten/_meta`.
- NER scenarios require the relevant models to be installed locally.
- LLM scenarios require configured backends:
  - `openai_compatible_smoke_*`: set `OPENAI_API_KEY` (or use `--openai-api-key`).
- For reproducible results, keep hardware and environment stable.

## Incremental load benchmark

For a separate regex-only CLI comparison with 1,000 or 10,000 files see
[the P2 guide](../../eval/p2/README.md). The PR job uses the same runner and
generator for both revisions. Each phase checks the findings and cache counts
before comparing median runtimes. No model or external endpoint is needed.
