# MSG extraction security and dependency update

Implementation order: #178 (diagnostics), #179 (static HTML), #182
(independent failures), #177 (shared attachment limits), #180 (index
compatibility), #181 (dependency update). This is an extraction-only path;
neither the message HTML nor CSS is rendered and no PDF conversion is used.
PRs #175 and #176 should not be merged on top of this change.

## Coverage and privacy

- Decode HTML entities, preserve inline text, and extract selected URL,
  contact and accessibility attributes. Include comments, style and script
  content as static text, not executable content; this is intentionally a
  recall-oriented PII scan, not an HTML sanitizer or browser DOM.
- Separate unreadable headers, bodies, attachment metadata and payloads so
  subsequent readable data is not discarded. Skips make the scan incomplete
  even if nothing readable remains. A malformed recipient index may mean
  recipients cannot all be recovered: report the incomplete scan rather than
  representing it as safe.
- Avoid raw parser messages, attachment names and temporary paths in PBD's
  MSG and shared embedded-file diagnostics. Authorized findings still include
  PII and the source path. This change is not a global redaction policy for
  upstream libraries, arbitrary engines, all other processors or report
  destinations. Keep scan artifacts access-controlled.
- A per-root budget of 200 attachments and 256 MiB is shared across nested
  mail containers, in addition to the existing per-message count (50),
  attachment size (50 MiB), and nesting depth (3). For native embedded MSG,
  charge the declared OLE subtree before initialization and charge its child
  attachments again conservatively. Do not initialize attachments beyond
  the count/size/depth limits. ZIP decompression has a separate budget;
  this accounting is not a hard process memory/CPU sandbox.
- Inspect OLE storage indices and stream sizes independently of extract-msg
  and mark gaps, malformed names and indices above 2047 incomplete. Read valid
  sparse attachment storage names individually, without assuming consecutive
  numbering. Explicitly close native child messages and delete temp files.

## Dependency and verification

Target 0.60.1, rather than 0.59.0 (#175) or 0.60.0 (#176). The
[0.60.1 upstream release](https://github.com/TeamMsgExtractor/msg-extractor/releases/tag/v0.60.1)
adds further filtering of embedded HTML/CSS data. The scan does not call
the upstream PDF conversion API; its filtering is separately checked at
the intercepted subprocess boundary with synthetic, non-resolving URLs.

The exact extract-msg pin in pyproject.toml and requirements-dev.txt
prevents an untested parser version from entering a fresh installation.
The lock update is limited to extract-msg and its new CSS dependencies
tinycss2 and webencodings. The compatibility job generates one synthetic
OLE2 corpus using 0.58.3, verifies its hashes, and uses the exact same bytes
with 0.58.3, 0.59.0, 0.60.0 and 0.60.1. Historical versions are for isolated
static extraction tests only, not for rendering or deployment. The normal
CI jobs install the locked candidate and run full regression, type,
lint, wheel, detection, extraction and dependency-audit gates.

Do not deploy/merge until these checks pass. Confirm the lock and security
audit on a network-enabled build host and retire the superseded dependency
PRs separately after review.
