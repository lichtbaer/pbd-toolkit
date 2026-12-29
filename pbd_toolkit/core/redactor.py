"""PII redaction: produce sanitized copies of files with PII replaced by placeholders."""

import os
from pathlib import Path

from pbd_toolkit.core.matches import PiiMatch
from pbd_toolkit.core.private_files import open_private
from pbd_toolkit.core.source_matches import source_matches


def redact_text(text: str, matches: list[PiiMatch]) -> str:
    """Replace all PII matches in text with [REDACTED:TYPE] placeholders.

    Overlapping matches are resolved by keeping the longest span first (ties
    break on earliest start): different engines can report overlapping
    boundaries for the same real-world PII (e.g. a full name vs. a
    NER-detected surname), and letting a shorter, contained match win would
    leave part of the PII unredacted. Selected replacements are then applied
    from end to start to preserve character offsets.
    """
    if not matches or not text:
        return text

    # Build list of (start, end, replacement) from matches that have offsets
    # or fall back to simple string replacement
    replacements = []
    for m in matches:
        placeholder = f"[REDACTED:{m.type}]"
        if m.char_offset is not None:
            start = m.char_offset
            end = start + len(m.text)
            replacements.append((start, end, placeholder))
        else:
            # Fallback: replace all occurrences of the match text
            idx = 0
            while True:
                pos = text.find(m.text, idx)
                if pos == -1:
                    break
                replacements.append((pos, pos + len(m.text), placeholder))
                idx = pos + len(m.text)

    if not replacements:
        return text

    # Resolve overlaps by preferring the longest span first.
    replacements.sort(key=lambda r: (-(r[1] - r[0]), r[0]))
    cleaned: list[tuple[int, int, str]] = []
    for start, end, placeholder in replacements:
        if not any(start < c_end and end > c_start for c_start, c_end, _ in cleaned):
            cleaned.append((start, end, placeholder))

    # Apply replacements from end to start to preserve offsets.
    cleaned.sort(key=lambda r: r[0], reverse=True)
    result = text
    for start, end, placeholder in cleaned:
        result = result[:start] + placeholder + result[end:]

    return result


def redact_files(
    matches_by_file: dict[str, list[PiiMatch]],
    output_dir: str,
    file_processors_registry=None,
    logger=None,
) -> dict[str, str]:
    """Create redacted copies of files that contain PII.

    For text-based files, PII is replaced with [REDACTED:TYPE] placeholders.
    Binary files (PDF, DOCX, etc.) get a .redacted.txt companion with the
    redacted extracted text.

    Args:
        matches_by_file: Dict mapping file paths to their PII matches.
        output_dir: Directory to write redacted files to.
        file_processors_registry: Optional file processor registry for text extraction.
        logger: Optional logger.

    Returns:
        Dict mapping original file paths to redacted output paths.
    """
    os.makedirs(output_dir, exist_ok=True)
    output_paths = {}

    # Text-based extensions that can be redacted in-place
    TEXT_EXTENSIONS = {
        ".txt",
        ".csv",
        ".json",
        ".xml",
        ".html",
        ".htm",
        ".md",
        ".markdown",
        ".yaml",
        ".yml",
        ".eml",
        ".properties",
        ".ini",
        ".cfg",
        ".conf",
        ".env",
        ".rtf",
    }

    for file_path, file_matches in matches_by_file.items():
        if not file_matches:
            continue

        try:
            ext = Path(file_path).suffix.lower()
            basename = Path(file_path).name
            out_path = os.path.join(output_dir, basename + ".redacted.txt")

            # Ensure unique output file names
            counter = 1
            while os.path.exists(out_path):
                out_path = os.path.join(
                    output_dir, f"{basename}.redacted.{counter}.txt"
                )
                counter += 1

            if ext in TEXT_EXTENSIONS:
                # Read original text and apply redaction
                with open(file_path, encoding="utf-8", errors="replace") as f:
                    content = f.read()

                redacted = redact_text(content, source_matches(content, file_matches))

                with open_private(out_path) as f:
                    f.write(redacted)
            else:
                # For binary files, create a redacted text summary
                lines = []
                lines.append(f"# Redacted content from: {file_path}")
                lines.append(f"# Original format: {ext}")
                lines.append(f"# PII findings redacted: {len(file_matches)}\n")

                for m in file_matches:
                    lines.append(
                        f"[REDACTED:{m.type}] (was: {len(m.text)} chars, engine: {m.engine})"
                    )

                with open_private(out_path) as f:
                    f.write("\n".join(lines) + "\n")

            output_paths[file_path] = out_path

            if logger:
                logger.info(f"Redacted: {file_path} -> {out_path}")

        except Exception as e:
            if logger:
                logger.warning(f"Failed to redact {file_path}: {e}")

    return output_paths
