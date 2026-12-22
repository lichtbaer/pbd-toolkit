# Supported File Formats

The pbD Toolkit supports a wide range of file formats for PII detection. Files are identified by their extension and processed using specialized processors.

## Document Formats

### PDF (`.pdf`)

Portable Document Format files.

**Processor**: `PdfProcessor`
- Extracts text from PDF files
- Handles PDFs with embedded text
- Processes large PDFs in chunks for memory efficiency
- Skips PDFs with very short text (likely image-only)

**Limitations**:
- OCR is optional: image-based/scanned pages are skipped unless the `[ocr]` extra is installed (`pip install ".[ocr]"`, plus the system `tesseract` and `poppler` binaries). When installed, OCR runs automatically as a fallback for pages with no embedded text
- Password-protected PDFs are reported as errors

### DOCX (`.docx`)

Microsoft Word documents (Office Open XML format).

**Processor**: `DocxProcessor`
- Extracts text from document body, tables, and section headers/footers
- Preserves paragraph structure (paragraphs are joined with newlines so entities don't fuse across paragraph boundaries)
- Handles Unicode characters

**Limitations**:
- Password-protected documents are reported as errors

### ODT (`.odt`)

OpenDocument Text format (used by LibreOffice, OpenOffice).

**Processor**: `OdtProcessor`
- Extracts text from ODT documents
- Handles standard ODT structure

### RTF (`.rtf`)

Rich Text Format documents.

**Processor**: `RtfProcessor`
- Extracts plain text from RTF files
- Strips RTF formatting codes

## Spreadsheet Formats

### XLSX (`.xlsx`)

Microsoft Excel spreadsheets (Office Open XML format).

**Processor**: `XlsxProcessor`
- Extracts text from all cells
- Processes all worksheets
- Handles formulas (extracts displayed values)

### XLS (`.xls`)

Microsoft Excel spreadsheets (Excel 97-2003 format).

**Processor**: `XlsProcessor`
- Extracts text from all cells
- Processes all worksheets
- Handles older Excel file format

### ODS (`.ods`)

OpenDocument Spreadsheet format.

**Processor**: `OdsProcessor`
- Extracts text from all cells
- Processes all sheets

### CSV (`.csv`)

Comma-separated values files.

**Processor**: `CsvProcessor`
- Reads CSV files
- Extracts all cell values
- Handles various delimiters and encodings

## Presentation Formats

### PPTX (`.pptx`)

Microsoft PowerPoint presentations (PowerPoint 2007+ format).

**Processor**: `PptxProcessor`
- Extracts text from slides
- Processes all slides in presentation
- Extracts text from text boxes and shapes
- Extracts text from notes pages

### PPT (`.ppt`)

Legacy PowerPoint 97-2003 presentations.

**Processor**: `PptProcessor`
- `python-pptx` only reads the PowerPoint 2007+ (`.pptx`) format, so text is extracted directly
  from the file's OLE compound-document structure (via `olefile`) instead — no LibreOffice or
  other external converter required
- Extracts the raw text runs from slides and speaker notes (formatting, images, and the
  slide/notes boundary are not preserved — sufficient for PII detection, not for reconstructing
  the presentation)

## Web Formats

### HTML (`.html`, `.htm`)

HyperText Markup Language files.

**Processor**: `HtmlProcessor`
- Extracts text content from HTML
- Removes HTML tags and scripts
- Handles various HTML encodings

### XML (`.xml`)

eXtensible Markup Language files.

**Processor**: `XmlProcessor`
- Extracts text content from XML
- Preserves text structure
- Handles various XML encodings

## Email Formats

### EML (`.eml`)

Email message files (RFC 822 format).

**Processor**: `EmlProcessor`
- Extracts text from email body
- Handles plain text and HTML emails
- Extracts email headers (subject, from, to, etc.), also of forwarded emails
- Reads attachments, see [Attachments](#attachments)

### MSG (`.msg`)

Microsoft Outlook message files.

**Processor**: `MsgProcessor`
- Extracts email content
- Handles Outlook-specific format
- Extracts the names of attachments and reads their content, including attached Outlook
  messages, see [Attachments](#attachments)

### MBOX (`.mbox`)

Unix mailbox format files.

**Processor**: `MboxProcessor`
- Extracts emails from MBOX mailboxes
- Processes multiple emails in a single file
- Used by Thunderbird, Gmail exports, and other mail clients
- Extracts headers and body content from each email
- Reads attachments, see [Attachments](#attachments)

### Attachments

An attachment is read like a file on disk, by the processor for its type. Limits: 50 MB per
attachment, 50 attachments per email, and three levels of nesting. Attachments that are not
read, such as images and unsupported types, make the email count as "partly scanned"; the
report gives the reason.

## Calendar Formats

### iCalendar (`.ics`, `.ical`)

iCalendar format files.

**Processor**: `IcalProcessor`
- Extracts calendar event information
- Processes participants, locations, descriptions, and notes
- May contain PII in event details, attendees, and locations

**Note**: Calendar files often contain contact information, meeting participants, and location data.

## Data Formats

### JSON (`.json`)

JavaScript Object Notation files.

**Processor**: `JsonProcessor`
- Extracts string values from JSON
- Handles nested structures
- Preserves text content

### YAML (`.yaml`, `.yml`)

YAML Ain't Markup Language files.

**Processor**: `YamlProcessor`
- Extracts string values from YAML
- Handles nested structures
- Preserves text content

## Plain Text

### TXT (`.txt` or no extension)

Plain text files.

**Processor**: `TextProcessor`
- Reads plain text files
- Handles various encodings (UTF-8, Latin-1, etc.)
- Also processes files without extension if MIME type is `text/plain`

### Markdown (`.md`, `.markdown`)

Markdown documentation files.

**Processor**: `MarkdownProcessor`
- Extracts text content from Markdown files
- Strips Markdown syntax while preserving text
- Handles code blocks (may contain sensitive data)
- Removes formatting but keeps all text content

## Archive Formats

### ZIP (`.zip`)

ZIP archive files.

**Processor**: `ZipProcessor`
- Reads documents, emails and databases in the archive with the processor for their type
- Reads archives inside archives, up to three levels
- Reads all other text files as plain text, whatever their extension

**Limitations** (the report lists what was not read, and why):
- Images, password-protected entries and hidden files are not read
- Files of unsupported types, such as `.doc`, are only searched for readable strings
- At most 100 MB per file and 512 MB per archive, including the archives in it, are unpacked
- Entries compressed by more than 100:1 are skipped as possible ZIP bombs

## Database Formats

### SQLite (`.sqlite`, `.sqlite3`, `.db`)

SQLite database files.

**Processor**: `SqliteProcessor`
- Extracts text from all tables in the database
- Reads text and BLOB values from all columns, whatever their name and declared type
- Handles multiple tables and schemas

**Limitations**:
- Encrypted databases are reported as errors
- Numbers are not read, for example phone numbers in an `INTEGER` column
- Binary BLOB fields are skipped

## Contact Formats

### VCF (`.vcf`)

vCard contact files.

**Processor**: `VcfProcessor`
- Extracts contact information from vCard files
- High PII density (names, phones, emails, addresses)
- Handles vCard formatting and escaping

**Note**: vCard files typically contain extensive personal information.

## Configuration Formats

### Properties/INI (`.properties`, `.ini`, `.cfg`, `.conf`, `.env`)

Configuration files.

**Processor**: `PropertiesProcessor`
- Extracts key-value pairs from configuration files
- Handles Java properties format and INI format
- Processes environment files (`.env`)

**Note**: Configuration files often contain credentials, API keys, and sensitive settings. Handle with care.

## Image Formats

### Supported Image Types

The toolkit can detect PII in images when multimodal detection is enabled.

**Supported Formats**:
- JPEG (`.jpg`, `.jpeg`)
- PNG (`.png`)
- GIF (`.gif`)
- BMP (`.bmp`)
- TIFF (`.tiff`, `.tif`)
- WebP (`.webp`)

**Processor**: `ImageProcessor`
- Prepares images for multimodal model processing
- Encodes images as base64 for API transmission
- Extracts MIME type information

**Detection**: Requires `--multimodal` flag and a compatible API (OpenAI, vLLM, or LocalAI).

**Note**: Image processing is slower than text processing and requires API access. See [Detection Methods](detection-methods.md#multimodal-image-detection-openai-compatible) for details.

## Known Unsupported Formats

There are currently no formats that are recognized by the toolkit but yield no extracted text —
every format listed above extracts text once its processor's dependencies are installed (see
[Installation](../getting-started/installation.md) for the `office`/`ocr`/etc. extras).

## File Processing

### How Files Are Identified

By default, files are identified by their extension (case-insensitive). The registry automatically selects the appropriate processor.

### Magic Number Detection (Optional)

When enabled with `--use-magic-detection`, the toolkit can identify file types using magic numbers (file headers) instead of or in addition to file extensions.

**Usage**:

```bash
pbd-toolkit scan /data --regex --use-magic-detection
```

**When It's Useful**:
- Files without extensions
- Files with incorrect extensions
- Verifying file type matches extension
- Handling files where extension is unreliable

**Configuration**:
- `--use-magic-detection`: Enable magic number detection
- `--magic-fallback`: Use magic detection as fallback when extension doesn't match (default: True)

**How It Works**:
1. File extension is checked first (if present)
2. If magic detection is enabled, file header is analyzed
3. MIME type is detected from magic numbers
4. Processor is selected based on MIME type or extension
5. If file has no extension, extension may be inferred from MIME type

**Dependencies**:
- `python-magic` (requires libmagic system library) - primary method
- `filetype` (pure Python) - fallback if python-magic not available

**System Requirements**:
- Linux: Install `libmagic1` package
- macOS: Install via Homebrew: `brew install libmagic`
- Windows: Use `python-magic-bin` package

**Performance**: Magic detection adds minimal overhead. It's only used when:
- File has no extension, OR
- `--magic-fallback` is enabled **and** the file extension is unsupported (helps with wrong/missing extensions without scanning every file)

### Processing Order

1. File extension is extracted
2. (Optional) Magic number detection identifies MIME type if enabled
3. Registry finds matching processor (using extension and/or MIME type)
4. Processor extracts text content (or prepares image for multimodal analysis)
5. Text/image is analyzed for PII using enabled detection engines
6. Results are written to output file

### Error Handling

Files that cannot be processed are logged with error information:
- Password-protected files
- Corrupted files
- Permission errors
- Unsupported formats (no processor available)

### Performance Considerations

- Large files are processed in chunks (PDFs)
- Text extraction is optimized for each format
- Unsupported files are skipped quickly

## Adding Support for New Formats

See the [Developer Documentation](../developer/adding-processors.md) for information on adding support for additional file formats.
