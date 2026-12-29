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
- Successful MSG scans use a safe diagnostic label throughout file discovery,
  text processing, engine errors, timeouts, incremental-cache messages and the
  final diagnostic summary. Text snippets and exception tracebacks are omitted
  for this path. Selection follows the actual processor, including type-based
  dispatch for unusual extensions. Findings and structured coverage/error
  reports retain the source path and the authorized evidence.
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

MSG extraction itself starts no subprocesses. For detection on extracted text,
the integration test allows only the toolkit's local [regex worker](architecture.md#regex-workers)
with its fixed interpreter arguments and private pipes.

The exact extract-msg pin in pyproject.toml and requirements-dev.txt
prevents an untested parser version from entering a fresh installation.
The lock update is limited to extract-msg and its new CSS dependencies
tinycss2 and webencodings. CI generates one 16-file synthetic OLE2 corpus
using 0.58.3 and shares it as an artifact across Python 3.11, 3.12 and 3.13.
Every parser runs in a fresh environment against those hash-verified bytes.
The non-parser dependencies stay at the exported locked baseline; the
production parser pin is overridden only in disposable compatibility tests.
The tests compare exact regex finding sets and offsets, covering To/Cc/Bcc,
plain-only/HTML-only/mixed bodies, Windows-1252, native/by-value messages,
consecutive and sparse attachment/recipient indices, the 2047/2048 boundary,
malformed storage names, and a broken first attachment with a readable sibling.
Malformed files must produce recorded incomplete coverage or the specifically
expected parser rejection. A rejected file never counts as a complete scan.

Historical recipients differ: 0.58.3/0.59.0 recover sparse recipient streams,
whereas 0.60.x stops at the first gap. The tests encode those observed finding
sets explicitly, while requiring the independent layout gate to report
incomplete coverage. Historical parsers are never used for rendering/deployment.

The normal jobs run full regression, type, lint, wheel, detection, extraction
and dependency-audit gates. Additional jobs perform fresh, unconstrained pip
source installations on 3.11, 3.12 and 3.13 and build the minimal and office Docker
variants. The same runtime-only MSG smoke test runs in the installed wheel,
fresh pip environment and Docker image, outside the source tree. It checks
real header/body/HTML/CSV-attachment findings, complete JSON coverage and the
absence of synthetic PII markers from verbose diagnostic logs. The Docker
smoke runs with networking disabled. Optional model-heavy image variants
are not included in this MSG installation gate.

Local reproduction (from the checkout, using the CI uv version):

```sh
bash scripts/test_msg_parsers.sh generate /path/to/corpus 3.12
bash scripts/test_msg_parsers.sh compare /path/to/corpus 3.11
bash scripts/test_msg_parsers.sh compare /path/to/corpus 3.12
bash scripts/test_msg_parsers.sh compare /path/to/corpus 3.13
/path/to/installed/bin/python -I scripts/test_msg_install.py
```

Keep extract-msg 0.60.1 pinned during rollback of unrelated application changes.
Do not roll back to a historical parser or enable PDF conversion to work around
an extraction failure. Preserve the incomplete outcome and investigate the file
with the synthetic regression harness. Updates excluded from the superseded
dependency batch #176 require their own review and audit.

Do not deploy/merge until these checks pass. Confirm the lock and security
audit on a network-enabled build host and retire the superseded dependency
PRs separately after review.
