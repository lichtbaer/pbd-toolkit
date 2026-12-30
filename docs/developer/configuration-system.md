# Configuration System

This document describes the configuration system used by the pbD Toolkit.

## Overview

The configuration system manages:
- Command-line argument parsing
- NER model loading and initialization
- Regex pattern compilation
- Logging setup
- Output file handling

## Configuration Class

Both the CLI and the REST API pass resolved `ScanOptions` to
`Config.from_options` in `pbd_toolkit/core/config.py`.

```python
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.scan_options import ScanOptions

options = ScanOptions(path="./samples", regex=True)
config = Config.from_options(options)
```

## Configuration Sources

### 1. Command-Line Arguments

Typer parses the `scan` command in `pbd_toolkit/core/cli/scan.py`.
The parameter definitions live in `cli/engine_params.py` and
`cli/scan_params.py`. Run `pbd-toolkit scan --help` for the full list.

- `scan <path>`: Root directory to scan
- `--regex`: Enable regex detection
- `--ner`: Enable NER detection
- `--outname`: Custom output name
- `--whitelist`: Whitelist file path
- `--stop-count`: Limit number of files
- `--output-dir`: Output directory
- `--format`: Output format (csv/json/xlsx)
- `--verbose`: Verbose logging

### 2. Configuration File

**File**: `config_types.json`

JSON file containing:
- Settings (thresholds, limits, etc.)
- Regex patterns
- NER labels

### 3. Environment Variables

- `LANGUAGE`: Interface language (de/en)

### 4. Constants

**File**: `constants.py`

Application-wide constants:
- `NER_MODEL_NAME`: Model identifier
- `NER_THRESHOLD`: Default confidence threshold
- `OUTPUT_DIR`: Default output directory
- `CONFIG_FILE`: Configuration file path

## Configuration File Structure

### Settings

```json
{
  "settings": {
    "ner_threshold": 0.5,
    "min_pdf_text_length": 10,
    "max_file_size_mb": 500.0,
    "max_processing_time_seconds": 300,
    "max_pending_futures": 512,
    "engine_concurrency_limits": {
      "pydantic-ai": 2,
      "gliner": 1,
      "spacy-ner": 1
    },
    "supported_extensions": [".pdf", ".docx", ...],
    "logging": {
      "level": "INFO",
      "format": "detailed"
    }
  }
}
```

**Performance settings**:
- `max_pending_futures`: Limits how many pending async file-processing tasks the scanner keeps before draining completed tasks (prevents unbounded memory growth on large scans).
- `engine_concurrency_limits`: Per-engine concurrency caps. Engines that implement internal concurrency limiting (notably `pydantic-ai`) will respect this to avoid overwhelming local endpoints.

### Regex Patterns

```json
{
  "regex": [
    {
      "label": "REGEX_EMAIL",
      "value": "Regex: Email address",
      "regex_compiled_pos": 2,
      "expression": "\\b[\\w\\-\\.]+@(?:[\\w+\\-]+\\.)+\\w{2,10}\\b"
    }
  ]
}
```

### NER Labels

```json
{
  "ai-ner": [
    {
      "label": "NER_PERSON",
      "value": "AI-NER: Person",
      "term": "Person's Name"
    }
  ]
}
```

### Ollama Labels

Ollama uses a dedicated configuration with descriptions to guide the LLM:

```json
{
  "ollama-ner": [
    {
      "label": "OLLAMA_PERSON",
      "value": "Ollama: Person",
      "term": "Person's Name",
      "description": "Full names of individuals, including titles if present."
    }
  ]
}
```

## Configuration Loading

### Initialization Flow

1. `cli/common.py` calls `ScanOptions.resolve` with environment settings,
   the selected profile, the YAML or JSON file supplied by `--config` and
   explicit CLI values, in increasing order of precedence. Typer tracks
   which arguments the user supplied, including zero and false values.
2. The CLI validates the input paths, prepares the output directory and
   sets up the logger through `core/bootstrap.py`.
3. `Config.from_options` loads runtime settings from `config_types.json`,
   compiles regex patterns and loads the NER model if enabled.
4. The CLI validates the configuration before opening the findings writer
   and passing a `ScanRequest` to `ScanRunner`.

### Regex Compilation

When regex is enabled, `Config` calls `compile_regex_rules` from
`pbd_toolkit.core.regex_rules`. Each alternative has a generated outer name
encoding the UTF-8 label, optional validator and occurrence number for that
combination. This lets a `re.Match` carry its own rule identity. The compiled
pattern also contributes these settings to the incremental scan fingerprint.

The outer group closes last. Direct callers resolve `match.lastgroup`. The
isolated worker sends the corresponding `lastindex` with the full match span.
Each engine maps that index through its own pattern's `groupindex`. Captures
inside a rule never select another rule. Legacy `regex_compiled_pos` values
are optional and ignored during matching.

See [authoring regex rules](config-reference.md#authoring-regex-rules) for
YAML and JSON loading, inline flags, validation and overlap handling.

### NER Model Loading

The GLiNER model is loaded on-demand:

```python
if use_ner:
    from gliner import GLiNER
    model = GLiNER.from_pretrained("urchade/gliner_medium-v2.1")
```

Model loading can fail if:
- Model not downloaded
- Insufficient memory
- Network issues (if downloading)

## Configuration Validation

### Path Validation

```python
def validate_path(self) -> tuple[bool, Optional[str]]:
    """Validate the search path."""
    if not os.path.exists(self.path):
        return False, "Path does not exist"
    if not os.path.isdir(self.path):
        return False, "Path is not a directory"
    return True, None
```

### File Path Validation

```python
def validate_file_path(self, file_path: str) -> tuple[bool, Optional[str]]:
    """Validate file path (security check)."""
    # Check for path traversal
    # Check file size
    # Return validation result
```

## Accessing Configuration

### In Main Code

```python
from pbd_toolkit.core.config import Config

config = Config.from_options(options)
engine = config.engine
if engine.use_regex:
    # Use regex detection
    pass

if engine.use_ner:
    # Use NER detection
    entities = engine.ner_model.predict_entities(...)
```

### In Processors

Configuration is passed as a parameter:

```python
def process_text(text: str, file_path: str, pmc: PiiMatchContainer, config: Config):
    if config.use_regex:
        # Process with regex
        pass
```

## Internationalization

Configuration supports multiple languages:

```python
config._("Error message")  # Translated string
```

Translation files are in `pbd_toolkit/locales/` directory.

## Logging Configuration

Once the output directory exists, the CLI configures the scan log and
console output through `pbd_toolkit/core/bootstrap.py`.

```python
from pbd_toolkit.core.bootstrap import setup_logger

logger = setup_logger(options, outslug=outslug, output_dir=output_dir)
```

## Extending Configuration

### Adding New Settings

1. Add to `config_types.json`:
```json
{
  "settings": {
    "new_setting": "value"
  }
}
```

2. Access in `Config` class:
```python
self.new_setting = settings.get("new_setting", default_value)
```

### Adding CLI Options

For a new `scan` option, keep the Typer declaration and runtime defaults in sync.

1. Define the field and default in `ScanOptions` in `pbd_toolkit/core/scan_options.py`.
2. Declare the Typer option in `core/cli/engine_params.py` for engine
   settings or `core/cli/scan_params.py` for general options. Reference the
   `ScanOptions` default and use a literal [help string](i18n.md#typer-help).
3. Add the typed parameter to the `scan` signature in `core/cli/scan.py`.
   Use the resolved value in `Config.from_options` or `ScanRequest.from_options`
   as appropriate. For example, `regex: bool = engine_params.regex`
   connects the `--regex` option to the `regex` field.
4. Decide whether to [expose the option to REST clients](architecture.md#configuration-system).
   Run `python -m pytest tests/test_scan_options.py tests/test_config_sync.py`.

Options specific to another command belong in that command's module.
For example, the `report` command declares its options in `core/cli/report.py`.

## Best Practices

1. **Validation**: Always validate user input
2. **Defaults**: Provide sensible defaults
3. **Error Messages**: Use translated error messages
4. **Type Safety**: Use type hints
5. **Documentation**: Document all configuration options

## Testing Configuration

Test configuration loading:

```python
def test_config_loading():
    config = Config.from_options(ScanOptions(path=".", regex=True))
    assert config.path is not None
    assert config.use_regex or config.use_ner
```

Test validation:

```python
def test_path_validation():
    config = Config(...)
    is_valid, error = config.validate_path()
    assert is_valid or error is not None
```
