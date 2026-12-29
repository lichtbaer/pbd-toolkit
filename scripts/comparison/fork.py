"""Offline fork adapter for the shared synthetic corpus."""

import hashlib
import re
from importlib.resources import files
from pathlib import Path

from pbd_toolkit.core import skip_counters
from pbd_toolkit.core.engines import RegexEngine
from pbd_toolkit.core.exceptions import EngineError
from pbd_toolkit.core.matches import PiiMatchContainer
from pbd_toolkit.core.regex_runtime import regex_session
from pbd_toolkit.eval.runner import build_config
from pbd_toolkit.file_processors import FileProcessorRegistry


def _document(path: Path, engine: RegexEngine, patterns: list[str]) -> dict:
    processor = FileProcessorRegistry.get_processor(path.suffix, str(path), "")
    if processor is None:
        return {"status": "skipped", "reason": "unsupported", "text": "", "hits": []}

    # As in eval.extraction, join pages with a newline. Retain the completed
    # pages if the iterator fails partway through and flag all partial results.
    chunks: list[str] = []
    reason = None
    skip_counters.drain()
    try:
        result = processor.extract_text(str(path))
        chunks.extend([result] if isinstance(result, str) else result)
    except Exception:
        # The format libraries have different exception hierarchies. Their
        # messages may include absolute paths or fragments of input.
        reason = "extraction_error"
    if skip_counters.drain():
        reason = "extraction_incomplete"
    text = "\n".join(chunks)
    if not text.strip():
        return {
            "status": "failed",
            "reason": reason or "empty_extraction",
            "text": text,
            "hits": [],
        }

    try:
        results = engine.detect(text)
    except EngineError as exc:
        results = exc.partial_results
        reason = "detection_error"

    matches = PiiMatchContainer(whitelist=patterns, enable_deduplication=False)
    errors: list[str] = []
    matches.add_detection_results(
        results, path.name, source_text=text, on_whitelist_error=errors.append
    )
    if errors:
        reason = "whitelist_error"
    hits = []
    for match in matches.pii_matches:
        start = match.char_offset
        if start is None or text[start : start + len(match.text)] != match.text:
            raise ValueError("Invalid regex match offset")
        hits.append(
            {
                "type": match.metadata["canonical_type"],
                "text": match.text,
                "start": start,
                "end": start + len(match.text),
            }
        )
    if reason:
        return {"status": "partial", "reason": reason, "text": text, "hits": hits}
    return {"status": "ok", "text": text, "hits": hits}


@regex_session()
def run(directory: Path, names: list[str], whitelist: tuple[str, ...]) -> dict:
    """Detect every occurrence independently in each extracted document."""
    engine = RegexEngine(build_config(["regex"]))
    if not engine.is_available():
        raise RuntimeError("Bundled regex rules are unavailable")
    rules = files("pbd_toolkit.core").joinpath("config_types.json").read_bytes()
    # Plain whitelist entries match substrings. Anchor escaped literals so
    # benchmark exclusions apply only to complete, case-sensitive values.
    patterns = [rf"regex:\A{re.escape(value)}\Z" for value in whitelist]
    return {
        "config": {
            "engine": "regex",
            "rules_sha256": hashlib.sha256(rules).hexdigest(),
            "deduplicate": False,
            "whitelist": list(whitelist),
        },
        "documents": {
            name: _document(directory / name, engine, patterns) for name in names
        },
    }
