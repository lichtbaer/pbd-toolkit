# Development Plan

Status: proposal (2026-12-22), based on commit `e8c7ebe`.

This plan sets the order of work across the whole project. The
[Quality Plan](quality-plan.md) stays the detailed reference for its Phases 3 to 5;
this document changes **when** they happen and adds findings the earlier review missed.
That review read the code. This one also ran the tool on small synthetic inputs, and
most of the new findings come from there.

## 1. Main conclusion

**A result of "0 findings, 0 errors, exit 0" cannot currently be trusted.** For a tool
whose purpose is to say whether a directory contains personal data, a silent false
"clean" is the worst failure. Several independent paths lead to it (section 2.1). Fixing
them comes before the architecture refactoring that the Quality Plan schedules next.

## 2. Findings

Each finding is marked **run** (reproduced by running the tool) or **read** (seen in the
code only).

### 2.1 Reliability: silent false "clean" results

| # | Finding | Evidence |
|---|---|---|
| R1 | **The severity gate passes on the second incremental run.** With `--incremental --fail-on-severity HIGH` on an unchanged directory containing an IBAN, run 1 exits 5 and run 2 exits 0 with zero findings. Skipped files contribute neither their earlier findings nor a notice. | run; `pbd_toolkit/core/scan_runner.py`, `_process_file_impl` |
| R2 | **The cache ignores the scan configuration.** After a scan with `--min-severity CRITICAL`, a full scan with the same cache reports 0 matches. Enabling another engine later has the same effect. | run; `pbd_toolkit/core/scan_cache.py` keys on path, mtime, size and hash only |
| R3 | **Failed files are cached as scanned.** `mark_scanned` runs even when `process_file` returns `False`, so an unreadable file is never retried. | run (corrupt DOCX) |
| R4 | **A requested engine that is missing is ignored.** `--spacy-ner` and `--vector-search` without their extras finish with exit 0, 0 errors and no warning. `--ner` correctly exits 4. | run; `pbd_toolkit/core/engines/registry.py`, `_init_engines` |
| R5 | **An LLM outage counts as a clean scan.** With Ollama unreachable, the log has one warning, but the summary and JSON report 0 errors and the exit code is 0. | run; `pydantic_ai_engine.py` returns `[]` on failure |
| R6 | **Engine errors are dropped from the error list.** `_handle_engine_error` calls `_add_error` without the callback, which makes it a no-op. | read; `pbd_toolkit/core/processor.py` |
| R7 | **Unread files are not reported as such.** Of 24 test files, 12 had an unsupported type (among them `.doc`, `.docm`, `.xlsm`, `.log`, `.tsv`, `.sql`, `.pst`, `.7z`) and were skipped with 0 errors. A scanned PDF without OCR and an image without a multimodal engine even count as "analyzed". | run |
| R8 | **Per-file timeouts are only logged.** A partly scanned file is not marked incomplete. | read; `pbd_toolkit/core/processor.py` |

### 2.2 Data protection and security

| # | Finding | Evidence |
|---|---|---|
| S1 | **Images from a supposedly local scan go to OpenAI.** `--pydantic-ai --pydantic-ai-provider ollama --multimodal` posts images to `api.openai.com`, including `OPENAI_API_KEY` if set, and without authentication if not. An explicit local `--pydantic-ai-base-url` does not change this; only `--multimodal-api-base` (or `--openai-api-base`) does. The default is documented in `cli.md`, but the tool gives no warning, and the README promises local processing. | run, with all network calls intercepted; `pbd_toolkit/core/config.py:550-554` |
| S2 | **The locked dependencies are outdated.** `pip-audit` reports 99 advisories for the CI set (43 of them in Pillow, which parses untrusted input) and 140 with all extras. The last lock refresh was in September. | run |
| S3 | **Dependabot cannot resolve S2.** The `security` job audits the whole lock, so a pull request that updates one package stays red because of the others. 14 are open. `main` has had no CI run since 2026-09-06, so nothing reported the drift. | GitHub API |
| S4 | **Findings files are world-readable.** They contain raw PII and are created with the default umask (0644 in the test). The vector index and pseudonym key already use 0600. | run; `pbd_toolkit/core/writers.py` |
| S5 | **The analytics database has no retention mechanism.** Already listed as a known limitation. | read; `security-analysis.md` |

A trial `uv lock --upgrade` in a scratch copy left **1** advisory (Pillow 13.0.0,
CVE-2026-137940, no fix available). All 1388 tests and mypy passed.

### 2.3 Detection quality

The bundled evaluation reports precision 1.0 for regex. That number is not meaningful:
the German dataset has 30 documents and hardly any difficult negatives. Single-sentence
probes show the gaps:

| Input | Result |
|---|---|
| `Bestellnummer 123456789` (order number) | false positive `NATIONAL_ID`, severity HIGH |
| `Rechnung RE202400`, `Teil AB1234567` | false positive `PASSPORT`, severity HIGH |
| `Es kamen 12500 Besucher` | false positive `POSTAL_CODE` |
| `Az. 0815/2024-4711` (case number) | false positive `PHONE` |
| `Steuer-ID: 86 095 742 719` (usual grouping) | reported as `PHONE`, not as tax ID |
| `65 170839 J 003` (pension number, grouped) | missed |
| `A123456780` (health insurance number) | reported as `PASSPORT` |
| IBAN with non-breaking spaces or hyphens | missed |
| IBAN across a line break | reported as `PHONE` |
| `Tel. (0611) 1408-0` | missed |
| Date of birth, licence plate, street address, IPv6, `Passwort: …`, AWS key, OpenSSH key | missed by regex |

Consequences:

- Any nine-digit number trips `--fail-on-severity HIGH`, which makes the `ci` profile
  impractical on business data.
- The `credentials` profile has no pattern for API keys, SSH keys or `password=`.
- Text files are always read as UTF-8 with replacement. In a Windows-1252 `.txt`,
  `jörg.müller@…` was truncated to `ller@…`. CSV handles this correctly.
- Office files inside ZIP archives are decoded as raw bytes. PII in them is missed.

Not measured: GLiNER, spaCy, vector and LLM quality. No models were available, and CI
does not cover these engines either.

### 2.4 Performance

- Regex scans ran at about 1.5 MB of extracted text per second (300 files, 5 MB). At
  that rate 100 GB of text takes roughly 18 hours.
- `--mode safe`, `balanced` and `fast` took the same time on 4 cores. Threads cannot
  speed up CPU-bound Python code, so `fast` does not deliver what its name says.

### 2.5 Engineering, packaging, governance

- **Tests:** 1388 pass, 86 % coverage. One test is flaky:
  `test_process_file_drains_skip_counters_into_statistics` fails when a mailbox or
  XML-guard test runs before it on the same thread. It failed in at least three
  Dependabot pull requests. The Quality Plan's claim of random-order stability is wrong.
- **The wheel has no translations.** `locales/` is missing from it, so an installed copy
  is English only. It also installs generic top-level packages (`core`, `api`, `eval`,
  `scripts`, …).
- **Architecture:** `cli.scan` still has complexity 77 and `FileScanner.scan` 52. The
  Quality Plan's diagnosis holds.
- **No releases or tags exist.** Nobody can pin or cite a version.
- **Issues:** #78, #80, #86, #93 and #95 look finished but are open. Check their
  acceptance criteria and close them.

### 2.6 Product

The project offers a CLI, a REST API, analytics, five kinds of engine, redaction,
pseudonymisation, webhooks and Git hooks. It has no release and no visible outside
users (0 stars, 0 forks). Breadth is ahead of depth: each addition widens the surface
while the core promise, a reliable scan, still has gaps.

**Working assumption:** the primary use is the one-off or periodic scan of file shares
and data leaks in German-speaking organisations, the purpose of the original HBDI tool.
If CI gating or the API is the real target, milestones 3 and 5 change.

## 3. Prioritised plan

Size: S = one small pull request, M = a few, L = a series.

### Milestone 1: trustworthy and safe (first)

Status (2026-12-22): **all items are done.**

- **1.3 was worse than S1 describes.** With `--multimodal`, *text* from an Ollama scan also
  went to OpenAI, because the image option replaced the text provider. Both are fixed in
  `pbd_toolkit/core/llm_endpoints.py`. Behaviour change: `--multimodal` without a chosen endpoint now
  exits with code 4. An explicit remote endpoint next to a local text provider is allowed and
  announced by a warning; the plan first called this an error.
- **Python 3.10 is no longer supported.** It reached its end of life in October 2026, and
  Pillow 13 and other fixed releases need 3.11. Its locked set kept 48 advisories (43 in
  Pillow) that the CI audit, which runs on 3.12, did not show.
- **1.4** also reports files that hit the processing time limit, stores the full error count
  in the analytics database, and makes `--pydantic-ai-base-url` work for the `ollama`
  provider. Behaviour change: a requested engine that is not available now exits with code 4.
  Runtime failures are listed as errors but leave the exit code at 0 unless `--fail-on-incomplete` is given.
- **1.5 is solved differently from the plan below.** The cache remembers only files that were
  scanned completely and had no finding; all others are scanned again. This keeps the gate,
  reports and redaction complete without storing PII in another file. The cost: repeated
  scans save less time where many files have findings.
- **1.6** found more content that was skipped silently: directories without read permission,
  attachments in MSG and MBOX files, PDF and Office files inside ZIP archives (3.4), and
  SQLite tables and columns with names such as `e-mail`. All are reported, and all except
  the directories are now read as well.
  Still not detected: images and embedded files in Office documents, numbers in JSON files
  and numeric columns in SQLite. The API and the analytics database do not store coverage.
- **1.7** also covers redacted and pseudonymised copies and the analytics database. Files that
  already exist keep their mode. Behaviour change: other users, including members of the same
  group, can no longer read new results until the owner allows it.

| Order | Work | Size | Fixes |
|---|---|---|---|
| 1.1 | Refresh `uv.lock` in one pull request and close the superseded Dependabot ones. Group Dependabot updates. Run the `security` job weekly on `main`. Record the unfixable Pillow advisory as an explicit, dated exception. | S | S2, S3 |
| 1.2 | Reset skip counters around every test (autouse fixture). | S | flaky test |
| 1.3 | Never fall back to a cloud endpoint. `--multimodal` requires an explicit endpoint or an explicit cloud provider; a local provider combined with a remote endpoint is an error. Print each remote host before the scan starts. | S | S1 |
| 1.4 | Fail before scanning if a requested engine is unavailable. Pass runtime engine failures into `errors`. | S | R4, R5, R6 |
| 1.5 | Fix the incremental cache: add a fingerprint of engines, patterns, thresholds and tool version; mark only complete scans; store enough per file for the gate and report to include unchanged files. Until that lands, reject `--incremental` with `--fail-on-severity`. | M | R1, R2, R3 |
| 1.6 | Add a coverage section to the summary and all metadata outputs: files fully scanned, partly scanned, unsupported, no text found, failed, unchanged. Add an "incomplete scan" exit code, opt-in at first (`--fail-on-incomplete`). | M | R7, R8 |
| 1.7 | Create findings, log and statistics files with mode 0600. | S | S4 |

**Done when:** each R and S1 case has a regression test that failed before the fix; the
CI audit passes with only the dated exception; five random seeds pass.

### Milestone 2: first release

Status (2026-12-22): **2.1 is done.** The wheel installs only `pbd_toolkit` and contains the
translations. **2.4 is done**, see section 2 of the [Dashboard Plan](dashboard-plan.md).
The evaluation data stays in `eval/datasets/` and is not installed.
Paths in section 2 use the new layout. `python -m core.cli` is now `python -m pbd_toolkit`.

| Order | Work | Size |
|---|---|---|
| 2.1 | Move everything into one `pbd_toolkit` package, including translations and `config_types.json`. Do this before the first release, because afterwards it breaks users. | M |
| 2.2 | Take the version from one source. Add a changelog and a tag-triggered release workflow. Add a CI job that installs the wheel and runs a German and an English scan. | M |
| 2.3 | Close finished issues, replace trackers #81 and #102 with these milestones. | S |
| 2.4 | Correct the analytics data: step A of the [Dashboard Plan](dashboard-plan.md). Do this before the first release, because it changes API responses. | M |

This moves the package layout ahead of the option-schema refactoring, which reverses the
Quality Plan. The cost is touching some imports twice; the benefit is a stable install
name from the first release.

**2.2 is done** (2026-12-22): `pyproject.toml` is the only source of the version, a tag `vX.Y.Z`
creates a draft release (see [Contributing](contributing.md#releasing)), and CI tests the
installed wheel. Publishing to PyPI is not decided.

**2.3 is done** (2026-12-22): #78, #80, #86, #95 and the trackers #81 and #102 are closed.

The first version is **0.9.0**, not 1.0: milestone 4 removes options, and 1.0 promises that
such changes do not happen without a new major version.

**Done when:** `pip install <wheel>` in a clean environment gives a working German CLI
and exactly one top-level package.

**Directly after the release:** translate the help texts (#98, M). Scan output is German with
`LANGUAGE=de`, but `--help` is still English. This breaks nothing, so it does not delay the
release.

### Milestone 3: detection quality

| Order | Work | Size |
|---|---|---|
| 3.1 | Extend the evaluation data **first**: at least 10 positives per type and a set of hard negatives (order, invoice and case numbers, quantities, versions), starting with section 2.3. Gate per type and set a false-positive limit. | M |
| 3.2 | Fix the German identifiers: check digits for ID card, passport and pension number; grouped tax ID and pension number; add the health insurance number; IBAN separators; `(0611)` phone numbers. Require context or lower severity for bare nine-digit numbers and postal codes. | M |
| 3.3 | Add dates of birth (with context), street addresses, licence plates, IPv6 and common secrets. | M |
| 3.4 | Detect text encoding for `.txt` and similar formats. Pass files inside ZIP archives to their proper processors, with the existing limits. | S |
| 3.5 | Add formats by likely value: `.log`, `.tsv`, `.sql`, `.docm`, `.xlsm` (cheap), then `.doc`, archives and `.pst` (need new dependencies). | M |
| 3.6 | Measure GLiNER and spaCy in a scheduled job and publish the numbers. Decide the recommended default from them. | M |

**Done when:** every row in the section 2.3 table is a passing evaluation case or a
documented limitation.

### Milestone 4: architecture

Quality Plan Phase 3, reordered so that the steps milestone 5 needs come first:

1. Delete dead code; remove `typer` from `pbd_toolkit/core/` (S).
2. One option schema for CLI, config file, profiles and API (#77, #100) (L).
3. Split `scan()`, `FileScanner.scan` and `ScanRunner.run` (#101) (L).
4. Remove the legacy LLM flags, one release after announcing it (M).

Milestones 1 and 3 do not depend on this. Refactoring first would delay user-visible
fixes; the 86 % coverage makes it safe to do later.

### Milestone 5: scale and operation

1. Use worker processes for extraction and regex, and re-measure the modes. Combine this
   with the speed work in extraction and match handling (M to L).
2. Commit a small performance benchmark to CI (S).
3. Support resuming an interrupted large scan, built on the corrected cache (M).
4. Add retention and deletion for the analytics database (S).

### Milestone 6: dashboard (#99)

Steps B to F of the [Dashboard Plan](dashboard-plan.md), after milestone 3. An earlier version
of this plan listed the dashboard under "Not now". The maintainer decided to keep it.

## 4. Not now

- **More engines or LLM providers:** the existing ones are unmeasured.
- **OpenAI Responses API support:** no effect on the main use case.
- **More API features** beyond what the dashboard needs: keep the API secure and working,
  but do not extend it until someone uses it.
- **A higher coverage target:** 86 % did not catch section 2.1. Tests for whole
  scenarios are worth more than additional lines.

## 5. Decisions for the maintainer

1. **Main audience:** file-share and leak scans (assumed here), CI gating, or a service?
2. **Incomplete scans:** should they fail by default from version 2.0? Recommended: yes.
3. **Default when no engine is chosen:** recommended is regex, with a notice.

## 6. How this was checked

Linux, 4 cores, Python 3.12, CI extras from `uv.lock`; synthetic data only. GLiNER, spaCy,
vector and LLM engines were not run against real models. Performance figures come from one
small text corpus and indicate magnitude only.
