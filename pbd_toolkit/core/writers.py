"""Output writers for PII findings."""

from __future__ import annotations

import abc
import csv
import html
import json
import logging
import os
import re
import shutil
import tempfile
import unicodedata
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, TextIO

if TYPE_CHECKING:
    import _csv

    from pbd_toolkit.core.matches import PiiMatch
    from pbd_toolkit.core.protocols import CsvRowWriter

from pbd_toolkit.core.exceptions import OutputError
from pbd_toolkit.core.private_files import create_private, open_private

_logger = logging.getLogger(__name__)

# Chunk size used when merging the streamed findings body into the final
# JSON output file, so finalize() never holds more than one chunk in memory.
_JSON_MERGE_CHUNK_SIZE = 1024 * 1024


class OutputWriter(abc.ABC):
    """Abstract base class for output writers."""

    def __init__(self, file_path: str, include_header: bool = True):
        self.file_path = file_path
        self.include_header = include_header

    @abc.abstractmethod
    def write_match(self, match: PiiMatch) -> None:
        """Write a single match to the output."""
        pass

    @abc.abstractmethod
    def finalize(self, metadata: dict | None = None) -> None:
        """Finalize the output (e.g. close file, write footer/metadata)."""
        pass

    @property
    @abc.abstractmethod
    def supports_streaming(self) -> bool:
        """Return True if the writer supports streaming (writing matches as they are found)."""
        pass

    # Optional method for backward compatibility
    def get_writer(self) -> Any:
        return None

    @property
    def file_handle(self) -> Any | None:
        return None


_FINDING_COLUMNS = ["Match", "File", "Type", "Score", "Engine", "Severity"]


def finding_row(match: PiiMatch) -> list[str | float | None]:
    """Build a fresh row for CSV and XLSX without altering the finding."""
    return [
        match.text,
        match.file,
        match.type,
        match.ner_score,
        match.engine,
        match.severity,
    ]


def _csv_cell(value: Any) -> Any:
    """Prefix risky text before CSV quoting. Preserve the full original suffix."""
    if isinstance(value, str):
        for char in value:
            if char in "=+-@＝＋－＠\t\r\n":
                return "'" + value
            # Importers may ignore spaces, controls and invisible format
            # characters such as a BOM before interpreting a formula marker.
            if not (char.isspace() or unicodedata.category(char) in ("Cc", "Cf")):
                break
    return value


def write_csv_row(writer: CsvRowWriter, row: Iterable[Any], *, raw: bool) -> Any:
    """Apply the policy once, including for a legacy csv.writer."""
    # get_writer() returns a CsvWriter that applies its own configured mode.
    if not raw and not isinstance(writer, CsvWriter):
        row = [_csv_cell(value) for value in row]
    return writer.writerow(row)


class CsvWriter(OutputWriter):
    """Write spreadsheet-oriented CSV by default, or raw CSV for data imports."""

    def __init__(
        self, file_path: str, include_header: bool = True, *, raw: bool = False
    ):
        self._raw = raw
        super().__init__(file_path, include_header)
        try:
            self._file: TextIO | None = open_private(file_path, "w", newline="")
            self._writer = csv.writer(self._file)
            if self.include_header:
                self._writer.writerow(_FINDING_COLUMNS)
        except OSError as e:
            raise OutputError(f"Failed to open output file: {e}")

    def write_match(self, match: PiiMatch) -> None:
        self.writerow(finding_row(match))

    def writerow(self, row: Iterable[Any]) -> Any:
        return write_csv_row(self._writer, row, raw=self._raw)

    def writerows(self, rows: Iterable[Iterable[Any]]) -> None:
        for row in rows:
            self.writerow(row)

    @property
    def dialect(self) -> _csv.Dialect:
        return self._writer.dialect

    def finalize(self, metadata: dict | None = None) -> None:
        if self._file:
            self._file.close()
            self._file = None

    @property
    def supports_streaming(self) -> bool:
        return True

    def get_writer(self) -> CsvWriter:
        # Legacy callers must get the same policy as write_match().
        return self

    @property
    def file_handle(self) -> TextIO | None:
        return self._file


class JsonWriter(OutputWriter):
    """Writes findings to a JSON file with bounded memory usage.

    Each match is appended to a temporary body file as it is written, so
    memory usage stays constant regardless of how many findings a scan
    produces. Metadata is only known at ``finalize()`` time (after the scan
    completes) and must appear before the ``findings`` array in the output,
    so finalize() merges the temporary body into the final file by copying
    it in fixed-size chunks rather than loading it into memory as a whole.

    Output structure is unchanged from previous versions::

        {"metadata": {...}, "findings": [{...}, {...}, ...]}
    """

    def __init__(self, file_path: str, include_header: bool = True):
        super().__init__(file_path, include_header)
        self._count = 0
        self._body_path = file_path + ".findings.tmp"
        try:
            self._body_file = open_private(self._body_path, "w")
        except OSError as e:
            raise OutputError(f"Failed to open output file: {e}")

    def write_match(self, match: PiiMatch) -> None:
        match_dict = {
            "text": match.text,
            "file": match.file,
            "type": match.type,
            "score": match.ner_score,
            "engine": match.engine,
            "severity": match.severity,
            "metadata": match.metadata,
        }
        if match.context_before is not None:
            match_dict["context_before"] = match.context_before
        if match.context_after is not None:
            match_dict["context_after"] = match.context_after
        if match.char_offset is not None:
            match_dict["char_offset"] = match.char_offset

        prefix = ",\n" if self._count > 0 else ""
        self._body_file.write(prefix + json.dumps(match_dict, ensure_ascii=False))
        self._count += 1

    def finalize(self, metadata: dict | None = None) -> None:
        try:
            self._body_file.close()
            with open_private(self.file_path, "w") as out:
                out.write(
                    '{"metadata": '
                    + json.dumps(metadata or {}, ensure_ascii=False)
                    + ', "findings": ['
                )
                if self._count > 0:
                    with open(self._body_path, encoding="utf-8") as body:
                        shutil.copyfileobj(body, out, _JSON_MERGE_CHUNK_SIZE)
                out.write("]}")
        except OSError as e:
            raise OutputError(f"Failed to write JSON output: {e}")
        finally:
            if os.path.exists(self._body_path):
                os.remove(self._body_path)

    @property
    def supports_streaming(self) -> bool:
        return True


class StreamingJsonWriter(OutputWriter):
    """Writes findings to a JSON file using streaming (incremental writes).

    Unlike ``JsonWriter`` which holds all matches in memory, this writer
    appends each match to disk immediately, producing valid JSON output.
    Metadata is written during ``finalize()``.

    The output structure is identical to ``JsonWriter``::

        {"metadata": {...}, "findings": [{...}, {...}, ...]}
    """

    def __init__(self, file_path: str, include_header: bool = True):
        super().__init__(file_path, include_header)
        self._count = 0
        try:
            self._file = open_private(file_path, "w")
            # Write the opening of the JSON structure; findings will be appended.
            self._file.write('{"metadata": null, "findings": [\n')
        except OSError as e:
            raise OutputError(f"Failed to open output file: {e}")

    def write_match(self, match: PiiMatch) -> None:
        payload = {
            "text": match.text,
            "file": match.file,
            "type": match.type,
            "score": match.ner_score,
            "engine": match.engine,
            "severity": match.severity,
            "metadata": match.metadata,
        }
        if match.context_before is not None:
            payload["context_before"] = match.context_before
        if match.context_after is not None:
            payload["context_after"] = match.context_after
        if match.char_offset is not None:
            payload["char_offset"] = match.char_offset

        prefix = ",\n" if self._count > 0 else ""
        self._file.write(prefix + json.dumps(payload, ensure_ascii=False))
        self._count += 1

    def finalize(self, metadata: dict | None = None) -> None:
        try:
            # Close the findings array
            self._file.write("\n]")
            # Rewrite metadata by appending it as a top-level key
            # We need to patch the initial null placeholder.
            # Approach: close the object and re-write metadata via seek.
            self._file.write("}")
            self._file.close()

            # Now patch the metadata placeholder at the start
            if metadata:
                with open(self.file_path, encoding="utf-8") as f:
                    content = f.read()
                content = content.replace(
                    '"metadata": null',
                    '"metadata": ' + json.dumps(metadata, ensure_ascii=False),
                    1,
                )
                with open_private(self.file_path, "w") as f:
                    f.write(content)
        except OSError as e:
            raise OutputError(f"Failed to write streaming JSON output: {e}")

    @property
    def supports_streaming(self) -> bool:
        return True

    @property
    def file_handle(self) -> TextIO:
        return self._file


class JsonlWriter(OutputWriter):
    """Writes findings to a JSON Lines (JSONL) file.

    Each match is written as one JSON object per line for streaming and easy
    incremental processing. Metadata is appended as a final line with the key
    "_metadata".
    """

    def __init__(self, file_path: str, include_header: bool = True):
        super().__init__(file_path, include_header)
        try:
            self._file: TextIO | None = open_private(file_path, "w")
        except OSError as e:
            raise OutputError(f"Failed to open output file: {e}")

    def write_match(self, match: PiiMatch) -> None:
        assert self._file is not None
        payload: dict[str, Any] = {
            "text": match.text,
            "file": match.file,
            "type": match.type,
            "score": match.ner_score,
            "engine": match.engine,
            "severity": match.severity,
            "metadata": match.metadata,
        }
        if match.context_before is not None:
            payload["context_before"] = match.context_before
        if match.context_after is not None:
            payload["context_after"] = match.context_after
        if match.char_offset is not None:
            payload["char_offset"] = match.char_offset
        self._file.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def finalize(self, metadata: dict | None = None) -> None:
        if metadata and self._file:
            self._file.write(
                json.dumps({"_metadata": metadata}, ensure_ascii=False) + "\n"
            )
        if self._file:
            self._file.close()
            self._file = None

    @property
    def supports_streaming(self) -> bool:
        return True

    @property
    def file_handle(self) -> TextIO | None:
        return self._file


_XLSX_CELL_LIMIT = 32_767
# XML 1.0 Char production, excluding tab, CR and LF which are valid text.
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


class XlsxWriter(OutputWriter):
    """Writes findings to an Excel file (streaming, write-only workbook)."""

    def __init__(self, file_path: str, include_header: bool = True):
        super().__init__(file_path, include_header)
        try:
            import openpyxl
        except ImportError:
            raise OutputError(
                "openpyxl is required for XLSX output but is not installed."
            )

        # Use write_only mode to avoid holding all rows in memory.
        self._openpyxl = openpyxl
        self._wb = openpyxl.Workbook(write_only=True)
        self._ws = self._wb.create_sheet("Findings")
        self._error: str | None = None
        if self.include_header:
            self._append(self._ws, _FINDING_COLUMNS)

    def _append(self, sheet: Any, values: Iterable[Any]) -> None:
        """Set the literal type after binding, which can infer formulas or errors."""
        if self._error:
            return

        cells: list[Any] = []
        for value in values:
            if not isinstance(value, str):
                cells.append(value)
                continue
            # Validate before openpyxl can truncate the value or include it in
            # an exception. Report failure at finalize(), where the runner
            # handles output errors separately from individual file errors.
            if len(value) > _XLSX_CELL_LIMIT or _INVALID_XML.search(value):
                self._error = (
                    f"Cannot export a {sheet.title} cell to XLSX. Text must be valid "
                    "XML and at most 32,767 characters. Use JSON or JSONL instead."
                )
                return
            # An ordinary empty string is read back as None by openpyxl.
            if value == "":
                from openpyxl.cell.rich_text import CellRichText

                value = CellRichText([""])
            cell = self._openpyxl.cell.WriteOnlyCell(sheet, value=value)
            cell.data_type = "s"
            cells.append(cell)
        sheet.append(cells)

    def write_match(self, match: PiiMatch) -> None:
        self._append(self._ws, finding_row(match))

    def finalize(self, metadata: dict | None = None) -> None:
        if metadata and not self._error:
            sheet = self._wb.create_sheet("Metadata")
            self._append(sheet, ["Key", "Value"])
            for key, value in metadata.items():
                if isinstance(value, (dict, list)):
                    # Per-file statistics can exceed a cell even on ordinary
                    # scans. Keep both columns and concatenate by key on read.
                    encoded = json.dumps(value)
                    for i in range(0, len(encoded), _XLSX_CELL_LIMIT):
                        self._append(sheet, [key, encoded[i : i + _XLSX_CELL_LIMIT]])
                else:
                    self._append(sheet, [key, value])

        try:
            if self._error:
                # Saving drains openpyxl's write-only streams and removes its
                # temporary sheets. Never publish a partial workbook.
                with tempfile.TemporaryFile() as discarded:
                    self._wb.save(discarded)
                raise OutputError(self._error)
            create_private(self.file_path)
            self._wb.save(self.file_path)
        except OSError as e:
            raise OutputError(f"Failed to save Excel file: {e}") from e

    @property
    def supports_streaming(self) -> bool:
        return True


class PrivacyStatisticsWriter(OutputWriter):
    """Writes privacy-focused statistics to a JSON file.

    This writer generates aggregated statistics by privacy dimensions and
    detection modules without storing individual PII instances or file paths.
    """

    def __init__(self, file_path: str, include_header: bool = True):
        super().__init__(file_path, include_header)
        # This writer doesn't collect matches, but we need to implement write_match
        # for compatibility with the abstract base class
        self._match_count = 0

    def write_match(self, match: PiiMatch) -> None:
        """Write a match (for compatibility).

        Note: This writer doesn't actually store matches, but tracks count
        for validation purposes.

        Args:
            match: PiiMatch object (not stored, only counted)
        """
        self._match_count += 1

    def finalize(self, metadata: dict | None = None) -> None:
        """Write aggregated statistics to JSON file.

        Args:
            metadata: Dictionary containing:
                - statistics: Aggregated statistics from StatisticsAggregator
                - scan_metadata: Scan metadata (start_time, end_time, etc.)
        """
        if metadata is None:
            metadata = {}

        # Extract statistics and scan metadata
        statistics = metadata.get("statistics", {})
        scan_metadata = metadata.get("scan_metadata", {})

        # Build output structure
        output_data = {
            "metadata": scan_metadata,
            "statistics_by_dimension": statistics.get("statistics_by_dimension", {}),
            "statistics_by_module": statistics.get("statistics_by_module", {}),
            "statistics_by_file_type": statistics.get("statistics_by_file_type", {}),
            "summary": statistics.get("summary", {}),
            "performance_metrics": metadata.get("performance_metrics", {}),
        }

        try:
            with open_private(self.file_path, "w") as f:
                json.dump(output_data, f, indent=2, ensure_ascii=False)
        except OSError as e:
            raise OutputError(f"Failed to write statistics JSON output: {e}")

    @property
    def supports_streaming(self) -> bool:
        return False


def _coverage_html(coverage: dict | None) -> str:
    """Render how much was read, so that an empty report is not misread as clean."""
    if not coverage:
        return ""
    counts = ", ".join(
        f"{html.escape(name.replace('_', ' '))}: {count}"
        for name, count in coverage["files"].items()
        if count
    )
    unsupported = ", ".join(
        f"{html.escape(ext)}: {count}"
        for ext, count in coverage["unsupported_by_extension"].items()
    )
    parts = [f"<strong>Coverage (files):</strong> {counts or 'none'}"]
    if unsupported:
        parts.append(f"Unsupported types: {unsupported}")
    if not coverage["complete"]:
        parts.append(
            "Not everything was read, so there may be findings that are not reported."
        )
    css = "coverage" if coverage["complete"] else "coverage incomplete"
    return f'<div class="{css}">{"<br>".join(parts)}</div>\n'


class HtmlWriter(OutputWriter):
    """Writes findings to a self-contained HTML report with interactive dashboard."""

    def __init__(self, file_path: str, include_header: bool = True):
        super().__init__(file_path, include_header)
        self.matches: list[dict] = []

    def write_match(self, match: PiiMatch) -> None:
        self.matches.append(
            {
                "text": match.text,
                "file": match.file,
                "type": match.type,
                "score": match.ner_score,
                "engine": match.engine,
                "severity": match.severity,
            }
        )

    def finalize(self, metadata: dict | None = None) -> None:
        meta = metadata or {}
        start_time = html.escape(str(meta.get("start_time", "N/A")))
        seconds = meta.get("duration_seconds")
        duration = html.escape(
            str(meta.get("duration", "N/A" if seconds is None else f"{seconds:.1f} s"))
        )
        files_scanned = html.escape(
            str(meta.get("files_scanned", meta.get("total_files", "N/A")))
        )
        coverage_html = _coverage_html(meta.get("coverage"))
        total_findings = len(self.matches)

        sev_counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0}
        for m in self.matches:
            sev = m.get("severity", "LOW")
            if sev in sev_counts:
                sev_counts[sev] += 1

        # Build table rows
        rows_html = ""
        for m in self.matches:
            sev = html.escape(str(m.get("severity", "")))
            rows_html += (
                "<tr>"
                f"<td>{html.escape(str(m.get('file', '')))}</td>"
                f"<td>{html.escape(str(m.get('type', '')))}</td>"
                f'<td class="match-text">{html.escape(str(m.get("text", "")))}</td>'
                f"<td>{html.escape(str(m.get('engine', '')))}</td>"
                f'<td><span class="badge sev-{sev}" onclick="filterSev(\'{sev}\')">{sev}</span></td>'
                f"<td>{html.escape(str(m.get('score', '')))}</td>"
                "</tr>\n"
            )

        page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>PII Scan Report</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:system-ui,sans-serif;background:#f5f6fa;color:#23272f;padding:20px}}
.header{{background:#23272f;color:#fff;padding:24px 32px;border-radius:8px;margin-bottom:20px}}
.header h1{{font-size:1.5rem;margin-bottom:8px}}
.meta span{{margin-right:18px;font-size:.9rem;opacity:.85}}
.cards{{display:flex;gap:12px;margin-bottom:20px;flex-wrap:wrap}}
.card{{flex:1;min-width:140px;padding:16px;border-radius:8px;text-align:center;color:#fff;font-weight:bold}}
.card .count{{font-size:2rem}}
.card .label{{font-size:.8rem;opacity:.9}}
.bg-crit{{background:#d32f2f}} .bg-high{{background:#ef6c00}}
.bg-med{{background:#f9a825}} .bg-low{{background:#388e3c}}
.controls{{margin-bottom:12px;display:flex;gap:10px;align-items:center;flex-wrap:wrap}}
#search{{padding:8px 12px;border:1px solid #ccc;border-radius:4px;width:280px;font-size:.9rem}}
#sevFilter{{padding:8px;border:1px solid #ccc;border-radius:4px;font-size:.9rem}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;box-shadow:0 1px 4px rgba(0,0,0,.08)}}
th{{background:#23272f;color:#fff;padding:10px 12px;cursor:pointer;user-select:none;font-size:.85rem;text-align:left}}
th:hover{{background:#3a3f4b}}
td{{padding:8px 12px;border-bottom:1px solid #eee;font-size:.85rem;max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
tr:hover{{background:#f0f4ff}}
.badge{{padding:3px 10px;border-radius:12px;font-size:.75rem;cursor:pointer;color:#fff;display:inline-block}}
.sev-CRITICAL{{background:#d32f2f}} .sev-HIGH{{background:#ef6c00}}
.sev-MEDIUM{{background:#f9a825;color:#333}} .sev-LOW{{background:#388e3c}}
.coverage{{background:#fff;border-left:6px solid #388e3c;border-radius:8px;padding:14px 18px;margin-bottom:20px;font-size:.9rem}}
.coverage.incomplete{{border-color:#d32f2f}}
.match-text{{font-family:monospace;font-size:.8rem}}
</style></head><body>
<div class="header">
<h1>PII Detection Report</h1>
<div class="meta">
<span>Start: {start_time}</span>
<span>Duration: {duration}</span>
<span>Files scanned: {files_scanned}</span>
<span>Total findings: {total_findings}</span>
</div></div>
{coverage_html}<div class="cards">
<div class="card bg-crit"><div class="count">{sev_counts["CRITICAL"]}</div><div class="label">CRITICAL</div></div>
<div class="card bg-high"><div class="count">{sev_counts["HIGH"]}</div><div class="label">HIGH</div></div>
<div class="card bg-med"><div class="count">{sev_counts["MEDIUM"]}</div><div class="label">MEDIUM</div></div>
<div class="card bg-low"><div class="count">{sev_counts["LOW"]}</div><div class="label">LOW</div></div>
</div>
<div class="controls">
<input id="search" placeholder="Search findings..." oninput="applyFilters()">
<select id="sevFilter" onchange="applyFilters()">
<option value="">All Severities</option>
<option value="CRITICAL">CRITICAL</option>
<option value="HIGH">HIGH</option>
<option value="MEDIUM">MEDIUM</option>
<option value="LOW">LOW</option>
</select>
</div>
<table><thead><tr>
<th onclick="sortTable(0)">File</th>
<th onclick="sortTable(1)">Type</th>
<th onclick="sortTable(2)">Match Text</th>
<th onclick="sortTable(3)">Engine</th>
<th onclick="sortTable(4)">Severity</th>
<th onclick="sortTable(5)">Score</th>
</tr></thead><tbody id="tbody">
{rows_html}</tbody></table>
<script>
let sortCol=-1,sortAsc=true;
function sortTable(c){{if(sortCol===c)sortAsc=!sortAsc;else{{sortCol=c;sortAsc=true}}
const tb=document.getElementById('tbody');
const rows=Array.from(tb.rows);
rows.sort((a,b)=>{{let va=a.cells[c].textContent,vb=b.cells[c].textContent;
if(c===5){{va=parseFloat(va)||0;vb=parseFloat(vb)||0;return sortAsc?va-vb:vb-va}}
return sortAsc?va.localeCompare(vb):vb.localeCompare(va)}});
rows.forEach(r=>tb.appendChild(r))}}
function applyFilters(){{const q=document.getElementById('search').value.toLowerCase();
const sev=document.getElementById('sevFilter').value;
const rows=document.getElementById('tbody').rows;
for(let r of rows){{const txt=r.textContent.toLowerCase();
const rSev=r.cells[4].textContent.trim();
r.style.display=(txt.includes(q)&&(!sev||rSev===sev))?'':'none'}}}}
function filterSev(s){{document.getElementById('sevFilter').value=s;applyFilters()}}
</script></body></html>"""

        try:
            with open_private(self.file_path, "w") as f:
                f.write(page)
        except OSError as e:
            raise OutputError(f"Failed to write HTML output: {e}")

    @property
    def supports_streaming(self) -> bool:
        return False


class SarifWriter(OutputWriter):
    """Writes findings as a SARIF 2.1.0 JSON file for CI/CD integration."""

    _SEVERITY_MAP = {
        "CRITICAL": "error",
        "HIGH": "error",
        "MEDIUM": "warning",
        "LOW": "note",
    }

    def __init__(self, file_path: str, include_header: bool = True):
        super().__init__(file_path, include_header)
        self._matches: list[PiiMatch] = []

    def write_match(self, match: PiiMatch) -> None:
        self._matches.append(match)

    def finalize(self, metadata: dict | None = None) -> None:
        # Build unique rules from PII types seen
        rule_ids: list[str] = []
        rule_index: dict[str, int] = {}
        for m in self._matches:
            if m.type not in rule_index:
                rule_index[m.type] = len(rule_ids)
                rule_ids.append(m.type)

        rules = [
            {"id": rid, "shortDescription": {"text": f"PII detected: {rid}"}}
            for rid in rule_ids
        ]

        # Build results
        results = []
        for m in self._matches:
            truncated = m.text[:100] if m.text else ""
            results.append(
                {
                    "ruleId": m.type,
                    "ruleIndex": rule_index[m.type],
                    "level": self._SEVERITY_MAP.get(m.severity or "", "note"),
                    "message": {"text": truncated},
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {"uri": m.file},
                            }
                        }
                    ],
                }
            )

        sarif = {
            "$schema": "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/main/sarif-2.1/schema/sarif-schema-2.1.0.json",
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "pbd-toolkit",
                            "rules": rules,
                        }
                    },
                    "results": results,
                    "properties": {"coverage": (metadata or {}).get("coverage")},
                }
            ],
        }

        try:
            with open_private(self.file_path, "w") as f:
                json.dump(sarif, f, indent=2, ensure_ascii=False)
        except OSError as e:
            raise OutputError(f"Failed to write SARIF output: {e}")

    @property
    def supports_streaming(self) -> bool:
        return False


def create_output_writer(
    output_format: str,
    file_path: str,
    include_header: bool = True,
) -> OutputWriter:
    """Factory function to create the appropriate output writer."""
    if output_format == "json":
        return JsonWriter(file_path, include_header)
    elif output_format == "streaming-json":
        return StreamingJsonWriter(file_path, include_header)
    elif output_format == "jsonl":
        return JsonlWriter(file_path, include_header)
    elif output_format == "xlsx":
        return XlsxWriter(file_path, include_header)
    elif output_format == "html":
        return HtmlWriter(file_path, include_header)
    elif output_format == "sarif":
        return SarifWriter(file_path, include_header)
    elif output_format == "statistics":
        return PrivacyStatisticsWriter(file_path, include_header)

    # Default to CSV
    return CsvWriter(file_path, include_header, raw=output_format == "csv-raw")
