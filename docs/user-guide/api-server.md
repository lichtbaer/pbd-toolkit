# REST API Server

`pbd-toolkit serve` starts a local REST API for triggering scans and querying
analytics, backed by the same scan pipeline as the CLI.

```bash
PBD_API_KEY="$(openssl rand -hex 32)" pbd-toolkit serve --port 8000
```

## Authentication is required by default

The API scans directories for PII and stores findings metadata, so an
unauthenticated deployment is a serious foot-gun. Starting `serve` (or calling
`pbd_toolkit.api.app.create_app` directly) **without an API key fails fast** with a clear
error instead of silently serving unauthenticated requests:

```
Error: Refusing to start the API without authentication: no API key was
configured (--api-key / PBD_API_KEY). ...
```

Configure a key with the `PBD_API_KEY` environment variable. (`--api-key` still
works but is deprecated: command-line arguments are visible to every local
user in the process list.) Requests must then send
`Authorization: Bearer <key>`. Only `/api/v1/health` is reachable without a
key so load balancers can probe the service; the OpenAPI schema and the
interactive docs (`/docs`, `/openapi.json`, `/redoc`) require the key too.

Error responses never include server-side detail: a path outside the allowed
roots is reported as such without listing the roots, and unexpected failures
return a generic `500` while the traceback goes to the server log.

If you deliberately want to run without authentication — for example behind
a reverse proxy on a locked-down internal network — opt out explicitly with
`--allow-unauthenticated` or `PBD_ALLOW_UNAUTHENTICATED=1`. Without one of
these, the server will not start.

## Rate limiting

`RateLimitMiddleware` enforces a sliding-window limit per client IP: a
general limit (60/min) and a stricter limit for scan creation (5/min). These
are not yet exposed as `serve` flags; embed `pbd_toolkit.api.app.create_app(rate_limit=...,
scan_rate_limit=...)` directly if you need different values. Idle client
buckets are evicted automatically so memory stays bounded under IP churn.

**Behind a reverse proxy** every request arrives from the proxy's address, so
all clients share one bucket. If (and only if) a proxy you control sets
`X-Forwarded-For`, start with `--trust-proxy-headers` (or
`PBD_TRUST_PROXY_HEADERS=1`) to key the limiter on the left-most forwarded
address. Never enable this on a directly exposed server: clients could forge
the header to escape the limit.

**Rate limits are per-process.** Running `uvicorn --workers N` or multiple
replicas behind a load balancer multiplies the effective limit by the number
of processes, since each worker keeps its own in-memory buckets. For
deployments that need a hard global limit:

- Prefer a **single worker** and enforce additional limits at a reverse
  proxy (nginx, Envoy, Traefik) in front of it, or
- Accept that the configured limits are *per worker* and size them
  accordingly (e.g. divide the desired total by the worker count).

A shared external rate-limit backend (e.g. Redis) is intentionally not a
default dependency; consider it if you need an exact global limit across
many processes.

## Scan options and profiles

`POST /api/v1/scans` accepts `path`, `engines`, `profile`, `deduplicate`,
`incremental`, `text_chunk_size`, `min_confidence` and `context_chars`.
Omitted settings inherit profile values and then the shared defaults.
Explicit `false` and `0` override a profile. With no profile or engine list,
the service runs regex detection. An explicit engine list selects exactly
those engines, including when a profile would enable additional engines.
An empty list retains the historical regex fallback.

Supported names are `regex`, `gliner`, `spacy`, `vector`, `pydantic-ai`,
`ollama` and `openai`. The last three share the PydanticAI backend.
CLI-only scan settings such as cache paths, credentials and output destinations
return HTTP 422. The API continues to ignore unrelated client metadata.

### Incremental scans

Send this JSON body twice to the same running service, waiting for each scan
to complete. Use a directory within an allowed scan root.

```json
{"path": "/data/inbox", "engines": ["regex"], "incremental": true}
```

Check `coverage.files.unchanged` in `GET /api/v1/scans/{session_id}`.
For one unchanged file fully scanned without findings, the first scan
reports `scanned_completely: 1` and the second reports `unchanged: 1`.
Files with findings, incomplete scans and changed files are read again.
Changes affecting detection, such as a new confidence threshold, invalidate
previous results. By default scans neither read nor populate this cache.

Each service instance creates a private directory on first use in the
server's system temporary directory. On POSIX, the directory mode is
`0700` and the SQLite file mode is `0600`. The cache holds file paths,
content hashes, file attributes, scan fingerprints and timestamps. All
background jobs in that service share it. A normal shutdown removes it
after the jobs finish. Separate processes and restarted services start cold.

Keep the temporary directory outside every allowed scan root. If necessary,
set `TMPDIR` on the server before startup. An overlapping location causes
HTTP 400 for incremental requests. If SQLite cannot open the cache, the job
fails so clients can decide whether to retry with `incremental: false`.

## Scan concurrency

Background scans run in a `ThreadPoolExecutor` owned by `ScannerService`.
The worker count defaults to 2 and is configurable with `--scan-workers` or
the `PBD_SCAN_WORKERS` environment variable — raise it if you expect many
concurrent scan requests, keeping in mind each scan is itself CPU/IO bound.

## Analytics data

`GET /api/v1/analytics/...` answers from the analytics database, which the API and
`pbd-toolkit scan --analytics` fill.

The database owner can [preview or prune completed sessions](cli.md#prune-analytics-history)
with `--source api` for API scans only. The server never schedules deletion.
The existing single-session deletion endpoint remains available.

- **With `session_id`**, the numbers are those of one scan.
- **Without it**, they cover the *latest completed scan of every scan path*. Repeated scans
  do not add up. If scan paths overlap (`/data` and `/data/hr`), their common files count
  for both.
- **`/trends`** gives the number of known findings at the end of each day, week or month
  (UTC) in which a scan was completed.
- **`/density`** lists the directories with the most findings. `density_score` is the number
  of findings per file with findings.

Each scan in `GET /api/v1/scans` has a `status`: `running`, `completed`, `failed` (see
`error`) or `interrupted`. A scan whose process was killed is shown as interrupted after
five minutes. Only completed scans have findings. `coverage` says whether all content was
read; it is `null` for scans stored by an older version. **Do not read "0 findings" as
"clean" unless `coverage.complete` is true.**

## Options reference

| Flag | Env var | Default | Purpose |
|------|---------|---------|---------|
| `--api-key` (deprecated) | `PBD_API_KEY` | unset | Bearer token required on protected endpoints; prefer the env var |
| `--trust-proxy-headers` | `PBD_TRUST_PROXY_HEADERS` | `false` | Rate-limit by `X-Forwarded-For` (only behind a trusted proxy) |
| `--allow-unauthenticated` | `PBD_ALLOW_UNAUTHENTICATED` | `false` | Opt out of the no-key startup refusal |
| `--allowed-scan-roots` | — | current directory | Directories the scan API may access |
| `--cors-origins` | — | `localhost:3000`, `localhost:8080` | Allowed CORS origins |
| `--scan-workers` | `PBD_SCAN_WORKERS` | `2` | Worker threads for background scans |

Rate limits (60/min general, 5/min scan creation) are configurable only via
`create_app()` keyword arguments today, not through `serve` flags.
