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

**File**: `config.py`

The `Config` class is the central configuration object:

```python
from config import Config

config = Config.from_args(
    args=args,  # argparse-like namespace (created by Typer adapter)
    logger=logger,
    csv_writer=csv_writer,
    csv_file_handle=csv_file_handle,
    translate_func=translate_func,
)
```

## Configuration Sources

### 1. Command-Line Arguments

Parsed by `pbd_toolkit/core/cli.py` using Typer (and adapted into an argparse-like namespace):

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

1. **Setup Phase** (`setup.py`):
   - (Legacy) This fork now uses `pbd_toolkit/core/cli.py` (Typer) + `cli_setup.py` helpers instead of `setup.py`

2. **Config Creation** (`config.py`, invoked via `cli_setup.py`):
   - Load `config_types.json`
   - Compile regex patterns
   - Load NER model (if enabled)
   - Validate configuration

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
from config import Config

config = create_config(...)  # From cli_setup.py

# Access configuration
if config.use_regex:
    # Use regex detection
    pass

if config.use_ner:
    # Use NER detection
    entities = config.ner_model.predict_entities(...)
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

Logging is configured via helpers in `cli_setup.py`:

```python
logger = __setup_logger(args, outslug=outslug)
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

1. Add to `pbd_toolkit/core/cli.py` (Typer):
```python
new_option: str = typer.Option("default", "--new-option", help="...")
```

2. Access via `args`:
```python
config.new_option = args.new_option
```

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
    config = Config.from_args(...)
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
