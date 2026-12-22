# Dashboard Plan

Status: proposal (2026-12-22), for issue #99. The dashboard stays on the
[Roadmap](roadmap.md). This page says what it should answer, what must be fixed first, and
in which steps to build it. Items marked **decision** need the maintainer.

## 1. Purpose

**Users (working assumption):** the person who scans file shares, and the data protection
officer who reads the result. Usually one or two people on one machine.

The dashboard should answer four questions, in this order:

1. **Can I rely on this scan?** Was everything read, or were files skipped?
2. **Where do I start?** Which folders and files hold the most severe findings?
3. **Is it better than last time?** What is new, what is gone?
4. **What kind of data is it?** Types, severity, privacy dimensions.

Issue #99 proposes one view per API endpoint. This plan starts from the questions instead
and needs four views, not eight.

**Not in the first version:**

- Showing the PII text. The analytics database does not store it, and that stays so.
- Starting or deleting scans. Read-only keeps the harm of a stolen session small.
- User accounts and roles, or use on the public internet.

## 2. What must be fixed first

**Done (step A).** The table stays as the reason for the changes. D10 and D11 were found
during the work.

The endpoints exist, but several return wrong or empty numbers. A dashboard would make these
errors look trustworthy. Checked by scanning a small folder three times and an empty one once:

| # | Problem | Observed | Fix |
|---|---|---|---|
| D1 | **Repeated scans are added up.** All totals span every session. | 5 findings, scanned three times, are shown as 15 | Totals use the latest completed scan of each target |
| D2 | **Folder density is broken.** The SQL cuts paths at the wrong place. | `share/it` and `share/hr/2024` appear as `s` and `sh` | Compute the folder in Python |
| D3 | **Findings per file type are always 0.** They are never recorded. | `.txt`: 10 files, 0 findings | Count them when the session is completed |
| D4 | **Engine files and times are always empty.** | 0 files, time `null` | Record the time; remove the file count |
| D5 | **Clean scans are missing from the trend.** It counts findings, not scans. | The scan without findings does not appear | Build the trend from sessions |
| D6 | **Interrupted scans stay "running" forever**, and their partial findings count in all totals. | Reproduced by killing a scan | Running scans send a heartbeat; without one they are shown as interrupted |
| D7 | **Coverage is not stored.** Question 1 cannot be answered. | Only a file count and an error count | Store the coverage counts from item 1.6 |
| D8 | **Scan paths are stored as typed**, so `share` and `/data/share` are different targets. | Stored as `share` | Store the absolute path |
| D9 | **The reason for a failed scan is discarded.** | `fail_session` ignores its message | Store it |
| D10 | **`pbd-toolkit report` shows 0 findings for every scan.** It reads fields that do not exist. | 6 stored findings are listed as 0 | Read the right fields; also show coverage and failures |
| D11 | **Stored findings differ from the result** with `--min-severity` or confidence fusion, because each finding is stored at once and not corrected later. | Read in the code | Store the final findings in one transaction when the scan ends |

D6, D7 and D9 need new columns, so they need the first schema migration (version 2). Existing
databases keep working; old scans show "coverage unknown", not "complete". Scans that an
older version stored with a relative path remain a separate target until they are deleted.

These fixes also help API users and `pbd-toolkit report`, even if no dashboard is built.
They change API responses, which is cheapest **before the first release**.

## 3. Views

| View | Shows | Answers |
|---|---|---|
| **Overview** | One row per target: last scan, coverage state, findings by severity, change since the previous scan | 1, 3 |
| **Scan** | Coverage first (not read, partly read, failed), then severity, types, dimensions, folders and files with the most findings | 1, 2, 4 |
| **Findings** | Filterable, paged list: file, type, severity, engine, confidence | 2 |
| **Comparison** | Two scans of one target: new, gone and changed, per file and type | 3 |

- An incomplete scan is never shown as clean. "0 findings" always appears next to the coverage.
- The comparison counts findings per file and type, because the PII text is not stored. A
  value that was replaced by another of the same type therefore looks unchanged. The view
  must say so, and must warn if the two scans used different engines or settings.
- Every view has a state for: no data, loading, wrong key, server not reachable.
- German and English, following the browser language; usable by keyboard; charts also have a
  table; colour is never the only signal.

## 4. Technical approach

**Recommended: static files without a build step**, served by `pbd-toolkit serve` at `/ui`:
HTML, CSS and plain JavaScript modules in `pbd_toolkit/api/static/`, with charts drawn as SVG.

| Option | For | Against |
|---|---|---|
| **Static files, no build** (recommended) | No Node, no new dependencies, fits in the wheel | More manual code; becomes hard to maintain beyond about six views |
| Framework with a Node build | Comfortable for large interfaces | Second toolchain and dependency tree to audit, for four views |
| Pages rendered on the server | Little JavaScript | Needs cookie sessions and CSRF protection next to the Bearer key |
| Static HTML report only | No server, no attack surface | No filtering of large results, no history |

### Security

The database lists the files that contain sensitive data. File names can also be personal
data themselves, and attackers can choose them.

- `/ui` files are public because they contain no data. Everything else still needs the API
  key. Today `/ui` would return 401, so the exemption must cover exactly this path.
- File names and all other values are inserted as text, never as HTML. A test uses a file
  named like an HTML tag with a script.
- A strict Content Security Policy allows only the server itself. Inline scripts, frames and
  external hosts are blocked. API responses are sent with `Cache-Control: no-store`.
- The key is kept in `sessionStorage`, never in a URL that reaches the server or a log.
- The interface comes from the same origin, so the CORS defaults (`localhost:3000`, `:8080`)
  are no longer needed and are removed.
- The rate limit of 60 requests per minute is reached after a few page changes if every
  chart makes its own request. Each view gets one combined endpoint, and `/ui` files do not
  count.

## 5. Steps

Each step is a separate pull request and is useful on its own.

| Step | Work | Size | Done when |
|---|---|---|---|
| **A** | Correct the data: D1 to D9, migration to schema 2 | M | Each row of section 2 has a test that failed before; a version 1 database opens with its data |
| **B** | Endpoints for the views: overview per target, scan with coverage, comparison | M | One request per view; response models documented |
| **C** | Foundation: `/ui`, sign-in with the key, security headers, languages, **Overview** and **Scan** | M | Browser test: seeded database, wrong key, empty database, hostile file name, no request to another host |
| **D** | **Findings** and **Comparison** | M | Browser test filters 10,000 findings and compares two scans |
| **E** | Retention: delete scans older than a set number of days | S | Deleting also removes the findings; documented |
| **F** | User guide with screenshots; feedback from at least one real user | S | Decided from it: extend, keep or stop |

**Order:** step A together with milestone 2, before the first release. Steps B to F after
milestone 3 (detection quality), because a dashboard presents false positives and gaps as
facts. E is item 4 of milestone 5, brought forward: a permanent history needs a deletion rule.

**Risks:** the interface is a lasting maintenance cost and a new attack surface. Step F is
therefore a real decision point, not a formality.

## 6. Decisions

1. **Users:** one person on their own machine (assumed), or a shared server for a team? A
   shared server needs accounts, roles and an access log, and roughly doubles the work.
2. **Read-only:** should the first version leave out starting scans? Recommended: yes.
3. **Order:** B to F after milestone 3 (recommended), or directly after the first release?
4. **Retention:** should there be a default period? Recommended: no automatic deletion at
   first, but a visible notice of how old the history is.
