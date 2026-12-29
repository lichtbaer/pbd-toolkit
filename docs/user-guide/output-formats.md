# Output Formats Documentation

## Overview

The pbD Toolkit supports these output formats for findings:
- **CSV** (default) - Comma-separated values for spreadsheet import
- **Raw CSV** - Original field values for machine imports
- **JSON** - Structured JSON format with metadata
- **JSONL** - JSON Lines format (streaming; one match per line)
- **XLSX** - Excel spreadsheet format

## Usage

### CSV Format (Default)

```bash
pbd-toolkit scan /data --regex
# or explicitly
pbd-toolkit scan /data --regex --format csv
```

**Output**: `[timestamp]_findings.csv`

Both CSV modes use UTF-8 without a BOM, a comma delimiter, double quotes for
fields with commas, quotes or line breaks, and doubled embedded quotes. Open
files with a CSV parser and preserve newlines inside fields. The optional
header and the six columns are the same in both modes.

```csv
Match,File,Type,Score,Engine,Severity
user@example.com,/data/file1.pdf,REGEX_EMAIL,0.8,regex,MEDIUM
'+49 176 1234567,/data/file2.txt,REGEX_PHONE,0.8,regex,MEDIUM
```

The default writer adds a single ASCII apostrophe at the **start** of text
that could be read as a formula. It checks for `=`, `+`, `-`, `@`, their
full-width forms, tab, carriage return and line feed. Leading whitespace,
control characters and invisible Unicode format characters do not hide these
markers. The original characters follow the apostrophe unchanged. This
applies to findings, file paths, type, engine and severity labels. Numeric
scores keep their normal representation.

CSV has no type information. Quoting keeps fields together but each spreadsheet
application decides how to interpret them. Use the comma delimiter and import
text columns as text. Prefer XLSX for explicit cell types. Some importers display
the apostrophe or reinterpret values after saving and reopening a CSV.

### Raw CSV for machine imports

```bash
pbd-toolkit scan /data --regex --format csv-raw
```

Use `csv-raw` when a parser must read the original strings, including signed
numbers, phone numbers and existing apostrophes. **Do not open raw exports in
a spreadsheet.** Both modes produce `*_findings.csv`. Keep raw exports separate
from files intended for manual review. As in earlier versions, absent values
and empty strings both produce empty CSV fields.

Use JSON or JSONL for lossless findings with context, offsets, metadata and
nulls. Spreadsheet formatting never changes those reports, the stored match
or the REST API's JSON response. The API does not export spreadsheets.

### JSON Format

```bash
pbd-toolkit scan /data --regex --format json
```

**Output**: `[timestamp]_findings.json`

**Format**:
```json
{
  "metadata": {
    "start_time": "2024-01-15T10:30:00.123456",
    "end_time": "2024-01-15T10:30:05.789012",
    "duration_seconds": 5.665556,
    "path": "/data",
    "methods": {
      "regex": true,
      "ner": false,
      "spacy_ner": false,
      "ollama": true,
      "openai_compatible": false,
      "multimodal": false,
      "pydantic_ai": false
    },
    "total_files": 1234,
    "analyzed_files": 567,
    "matches_found": 89,
    "error_count": 12,
    "coverage": {
      "complete": false,
      "files": {
        "scanned_completely": 540,
        "partly_scanned": 4,
        "no_text_found": 11,
        "unsupported_type": 655,
        "failed": 12,
        "unchanged": 0,
        "excluded": 12
      },
      "unsupported_by_extension": {".exe": 401, ".doc": 254},
      "unreadable_directories": [],
      "stopped_early": false,
      "partly_scanned_files": [
        {"file": "/data/backup.zip", "reasons": ["zip_entry_encrypted"]}
      ],
      "no_text_files": ["/data/scan.pdf"]
    },
    "statistics": {
      "files_scanned": 1234,
      "files_analyzed": 567,
      "matches_found": 89,
      "errors": 12,
      "throughput_files_per_sec": 113.4
    },
    "file_extensions": {
      ".pdf": 42,
      ".docx": 23,
      ".html": 15,
      ".txt": 487
    },
    "errors": [
      {
        "type": "Permission denied",
        "files": ["/data/file1.pdf", "/data/file2.docx"]
      }
    ]
  },
  "findings": [
    {
      "text": "user@example.com",
      "file": "/data/file1.pdf",
      "type": "REGEX_EMAIL",
      "score": null,
      "engine": "regex",
      "metadata": {}
    },
    {
      "text": "DE89370400440532013000",
      "file": "/data/file2.docx",
      "type": "REGEX_IBAN",
      "score": null,
      "engine": "regex",
      "metadata": {}
    },
    {
      "text": "Max Mustermann",
      "file": "/data/file3.txt",
      "type": "NER_PERSON",
      "score": 0.85,
      "engine": "gliner",
      "metadata": {"gliner_label": "Person's Name"}
    }
  ]
}
```

`coverage` shows what was and was not read. Every file found has exactly one status, so the
numbers under `files` add up to `total_files`. "No findings" says nothing about files that
are not in `scanned_completely` or `unchanged`. All formats except CSV contain this section;
CSV users find it in the console summary and the log.

**Features**:
- Structured data with metadata
- Includes statistics and error information
- Easy to parse programmatically
- UTF-8 encoding with proper Unicode support

### Excel Format (XLSX)

```bash
pbd-toolkit scan /data --regex --format xlsx
```

**Output**: `[timestamp]_findings.xlsx`

The **Findings** sheet uses the six CSV columns in the same order. Text cells
are explicitly stored as strings, including values such as `=1+1`, `#N/A` and
`+49 176 1234567`. No apostrophe is added. Scores stay numeric. Missing values
are blank.

The **Metadata** sheet contains top-level keys and values. Text keys and
values use the same literal type. Numbers and booleans keep their native
types. Lists and objects are stored as JSON. If the encoded JSON exceeds
32,767 characters, the writer repeats the key on consecutive rows. Join
those value fragments in row order before parsing the JSON.

A finding, metadata key or scalar text value over 32,767 characters, or text
that cannot be represented in XML, makes finalization fail. No partial
workbook is published for this error. Use JSON or JSONL for these scans.

The tests reload workbooks with openpyxl. Behavior across spreadsheet
applications and import settings may vary.

## Format Comparison

| Feature | CSV | JSON | JSONL | XLSX |
|---------|-----|------|------|------|
| Human-readable | ✅ | ⚠️ | ⚠️ | ✅ |
| Machine-readable | ⚠️ | ✅ | ✅ | ⚠️ |
| Metadata included | ❌ | ✅ | ✅ (final line: `_metadata`) | ✅ (separate sheet) |
| Statistics included | ❌ | ✅ (inside metadata) | ✅ (inside `_metadata`) | ✅ (inside metadata sheet) |
| Error information | ❌ | ✅ (inside metadata) | ✅ (inside `_metadata`) | ✅ (inside metadata sheet) |
| Streaming writes | ✅ | ❌ | ✅ | ✅ (write-only workbook; saved at end) |
| Styled formatting | ❌ | ❌ | ❌ | ❌ |
| File size | Small | Medium | Medium | Medium |
| Processing speed | Fast | Fast | Fast | Medium |

## Examples

### Basic Usage

```bash
# CSV (default)
pbd-toolkit scan /data --regex

# JSON
pbd-toolkit scan /data --regex --format json

# JSONL (streaming)
pbd-toolkit scan /data --regex --format jsonl

# Excel
pbd-toolkit scan /data --regex --format xlsx
```

### With Custom Output Directory

```bash
pbd-toolkit scan /data --regex --format json --output-dir ./results/
```

### With Custom Output Name

```bash
pbd-toolkit scan /data --regex --format xlsx --outname "leak-2024"
# Output: 2024-01-15 10-30-00 leak-2024_findings.xlsx
```

### Full Example

```bash
pbd-toolkit \
  scan /var/data-leak/ \
  --regex \
  --ner \
  --format json \
  --outname "Großes Datenleck" \
  --whitelist stopwords.txt \
  --output-dir ./results/ \
  --verbose
```

## Implementation Details

### CSV Format
- Written incrementally during processing
- Header written at start (unless `--no-header`)
- Each match written immediately when found
- File remains open during entire analysis

### JSON Format
- Matches collected in memory during processing
- Complete JSON structure written at end
- Includes metadata (including statistics and errors) inside the `metadata` object
- Pretty-printed with 2-space indentation

### JSONL Format
- Written incrementally during processing
- One JSON object per line (each line is a finding)
- A final line is appended containing `{"_metadata": {...}}`

### Excel Format
- Written incrementally during processing (write-only workbook)
- Excel file is saved at end
- Optional second "Metadata" sheet is written if metadata is present

## Backward Compatibility

- CSV remains the default. Scripts that compare original text should select
  `--format csv-raw` explicitly. Removing an apostrophe from every CSV field
  could corrupt a legitimate leading apostrophe.
- An explicit `--format csv` overrides `format: csv-raw` in a configuration file.
- `--no-header` omits the findings header in both CSV modes and XLSX.
- Python integrations can use `CsvWriter(path, raw=True)` or
  `create_output_writer("csv-raw", path)`. The compatibility handle from
  `get_writer()` applies the same policy to `writerow` and `writerows`.
  For a bare `csv.writer` injected into `PiiMatchContainer`, select raw mode
  with `set_output_format("csv-raw")`.

## Error Handling

### Missing openpyxl for Excel Format

If `openpyxl` is not installed and Excel format is requested:
- The run fails during output finalization with an error

To install:
```bash
pip install openpyxl
```

## Performance Considerations

- **CSV**: Fastest, writes incrementally, low memory usage
- **JSON**: Fast, writes at end, moderate memory usage (all matches in memory)
- **JSONL**: Fast, writes incrementally, low memory usage
- **XLSX**: Slower, write-only workbook, low memory usage

For very large result sets (>100k matches), CSV format is recommended for best performance.
