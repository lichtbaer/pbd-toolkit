# Security and Privacy Analysis

This document summarizes the security and privacy posture of the pbD Toolkit (fork) at a high level. It is not a substitute for a formal security review.

## Threat model (short)

- **Inputs are untrusted**: the toolkit scans arbitrary files and directories; file contents may be malformed or malicious.
- **Outputs may contain sensitive data**: findings include detected PII unless you use privacy-focused statistics mode.
- **Optional network use**: only enabled when you explicitly use cloud or networked model providers (OpenAI-compatible APIs).

## Privacy principles implemented

- **No telemetry by default**: the project does not intentionally collect or transmit usage telemetry.
- **Telemetry disabled in common ML deps**:
  - Sets `HF_HUB_DISABLE_TELEMETRY=1`
  - Sets `TORCH_DISABLE_TELEMETRY=1`
- **User-initiated network calls only**:
  - Regex / GLiNER / spaCy runs locally.
  - Multimodal detection sends images to an API endpoint only when `--multimodal` (or equivalent config) is enabled.
- **Privacy-focused statistics mode**:
  - `--statistics-mode` writes aggregated statistics without storing individual PII instances.

## Security controls (selected)

- **Secure XML parsing**: uses `defusedxml` to reduce XXE and related XML parser risks.
- **Path validation**: base-path checks are used to mitigate path traversal when processing scanned files.
- **Robust error handling**: extraction and detection failures are collected and reported without crashing the full scan.

## Multimodal detection (OpenAI-compatible)

The endpoint must be chosen by the user; there is no implicit cloud default, and a local text provider never leads to a cloud endpoint for images (`pbd_toolkit/core/llm_endpoints.py`). When enabled, the toolkit sends image content to the configured `--multimodal-api-base` (or `--openai-api-base`) endpoint using the OpenAI-compatible `POST /chat/completions` schema with an `image_url` data URL payload.

### Privacy implications

- **Images may contain PII**; sending them to a third-party API is a data disclosure risk.
- Prefer **local OpenAI-compatible endpoints** (e.g. vLLM, LocalAI) for sensitive datasets.
- Restrict endpoint exposure to localhost or a secured network segment.

### Operational safeguards

- Use dedicated API keys with least privilege.
- Keep output directories protected; findings files are sensitive.
- Consider running scans in isolated environments and limiting logs in production.

## Analytics database retention

The `serve` API and `--analytics` scan option persist scan sessions, findings metadata, and file paths to a local SQLite database (default path `.pbd_analytics.db`, see `pbd_toolkit/analytics/database.py`). This file is sensitive: it lists which files contained PII and where, even though it does not duplicate full finding values.

- **Treat it like a findings report**: apply the same access controls and storage protections as scan output artifacts (see "Operational safeguards" above).
- **No built-in expiry**: the toolkit does not currently delete or age out old sessions automatically. If you run scans on a schedule, periodically prune or rotate the database (e.g. delete it, or move it aside and let a fresh one be created) to limit how long historical findings metadata is retained.
- **Back up deliberately, not by accident**: exclude `.pbd_analytics.db` from ad-hoc backups of the working directory unless you specifically intend to retain findings history; if you do back it up, apply the same encryption/access controls as the source data it references.
- **Multi-tenant / shared hosts**: since the DB accumulates across scans, avoid sharing one analytics database across users or projects with different data-sensitivity levels.

## Known limitations / TODOs

- This is a best-effort analysis. CI runs Bandit and audits the pinned
  dependency set in `uv.lock` on every push; the disclosure process is
  described in [SECURITY.md](https://github.com/lichtbaer/pbd-toolkit/blob/main/SECURITY.md).
- Still missing: an automated retention/expiry mechanism for the analytics database (currently manual, see guidance above).

