"""Locate detected values when producing text copies of original source files."""

import re
from dataclasses import replace

from pbd_toolkit.core.matches import PiiMatch


def source_matches(content: str, findings: list[PiiMatch]) -> list[PiiMatch]:
    """Resolve report values against the actual copy, including repeated occurrences.

    Extraction may add CSV labels or strip markup. Its offsets do not refer to
    this text, and a deduplicated report may retain just one offset per value.
    If a decoded value cannot be located, do not export an unverified source copy.
    """
    seen: set[str] = set()
    resolved: list[PiiMatch] = []
    for finding in findings:
        value = finding.text
        if not value:
            raise ValueError("Empty match in source copy")
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        start = len(resolved)
        for occurrence in re.finditer(re.escape(value), content, flags=re.IGNORECASE):
            resolved.append(replace(finding, char_offset=occurrence.start()))
        if len(resolved) == start:
            raise ValueError("Extracted value cannot be located in the original text")
    return resolved
