# Configuration

The pbD Toolkit can be configured through command-line arguments, configuration files (YAML or JSON), and environment variables.

## Configuration Precedence

When the same setting is specified in multiple places, the following precedence order applies (highest wins):

1. **CLI arguments** (e.g. `--regex`, `--format json`) — always take precedence
2. **Configuration file** (via `--config config.yaml`) — overrides defaults, overridden by CLI
3. **Scan profiles** (via `--profile deep`) — applied before config file
4. **Environment variables** (e.g. `OPENAI_API_KEY`, `LANGUAGE`)
5. **Built-in defaults** — fallback values

Explicit CLI values take effect even when they equal the built-in default.
For example, `--text-chunk-size 0` disables chunking even when a profile or
configuration file sets a positive chunk size. For the REST request fields
and server-managed cache, see [API scan options](../user-guide/api-server.md#scan-options-and-profiles).

## Command-Line Configuration

All configuration can be done via command-line arguments. See the [CLI documentation](../user-guide/cli.md) for complete details.

## Configuration Files

You can use a configuration file (YAML or JSON) to set default values, which can then be overridden by command-line arguments.

### Usage

```bash
pbd-toolkit scan /data --config config.yaml
```

**Note**: CLI arguments take precedence over config file values. The scan path can be provided as positional `<path>`, via `--path`, or inside the config file as `path: ...`.

### YAML Configuration File

Example `config.yaml`:

```yaml
path: "/path/to/scan"
regex: true
ner: true
spacy_ner: false
spacy_model: "de_core_news_lg"
ollama: false
ollama_url: "http://localhost:11434"
ollama_model: "llama3.2"
openai_compatible: false
openai_api_base: "https://api.openai.com/v1"
openai_api_key: null
openai_model: "gpt-4o-mini"

# Recommended unified LLM engine:
pydantic_ai: false
pydantic_ai_provider: "openai"
pydantic_ai_model: null
pydantic_ai_api_key: null
pydantic_ai_base_url: null

# Image detection (OpenAI-compatible vision endpoint):
multimodal: false
multimodal_api_base: null
multimodal_api_key: null
multimodal_model: "gpt-4-vision-preview"  # default; any vision-capable model works
multimodal_timeout: 60

# Vector search:
vector_search: false
vector_triage: false
vector_model: "sentence-transformers/all-MiniLM-L6-v2"
vector_threshold: 0.75
vector_save_index: null
vector_load_index: null
vector_custom_exemplars: null

# File type detection:
use_magic_detection: false
magic_fallback: true

format: "json"
verbose: false
output_dir: "./output/"
whitelist: "./whitelist.txt"
stop_count: 1000
mode: "balanced"
jobs: null
summary_format: "human"
no_header: false
quiet: false

# Privacy-focused statistics output:
statistics_mode: false
statistics_strict: false
statistics_output: null
```

### JSON Configuration File

Example `config.json`:

```json
{
  "path": "/path/to/scan",
  "regex": true,
  "ner": true,
  "spacy_ner": false,
  "ollama": false,
  "openai_compatible": false,
  "pydantic_ai": false,
  "multimodal": false,
  "format": "json",
  "verbose": false,
  "output_dir": "./output/",
  "whitelist": "./whitelist.txt",
  "stop_count": 1000
}
```

### Supported Configuration Options

All command-line arguments can be specified in the config file using their long form (without `--`):
- `path`, `regex`, `ner`, `spacy_ner`, `ollama`, `openai_compatible`
- `spacy_model`, `ollama_url`, `ollama_model`
- `openai_api_base`, `openai_api_key`, `openai_model`
- `multimodal`, `multimodal_api_base`, `multimodal_api_key`, `multimodal_model`, `multimodal_timeout`
- `pydantic_ai`, `pydantic_ai_provider`, `pydantic_ai_model`, `pydantic_ai_api_key`, `pydantic_ai_base_url`
- `vector_search`, `vector_triage`, `vector_model`, `vector_threshold`
- `vector_save_index`, `vector_load_index`, `vector_custom_exemplars`
- `use_magic_detection`, `magic_fallback`
- `outname`, `whitelist`, `stop_count`, `output_dir`, `format`
- `mode`, `jobs`
- `summary_format`, `no_header`, `verbose`, `quiet`
- `statistics_mode`, `statistics_strict`, `statistics_output`

See example files: `docs/CONFIG_FILE_EXAMPLE.yaml` and `docs/CONFIG_FILE_EXAMPLE.json`

## Configuration File: `config_types.json`

The `config_types.json` file controls which PII types are detected and how they are matched.

### Structure

The configuration file contains:

- **Settings**: Global configuration options
- **Regex**: Regular expression patterns for pattern matching
- **AI-NER**: Labels for AI-based Named Entity Recognition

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
    "supported_extensions": [".pdf", ".docx", ".html", ".txt", ...],
    "logging": {
      "level": "INFO",
      "format": "detailed"
    }
  }
}
```

**Performance-related settings**:
- `max_pending_futures`: Bounds memory usage during parallel scans by limiting how many pending worker tasks are kept before draining completed tasks.
- `engine_concurrency_limits`: Per-engine concurrency caps (useful for local model servers). For example, keep `pydantic-ai` low to avoid overwhelming vLLM/LocalAI/Ollama.

### Regex Patterns

Each regex pattern defines:

- `label`: Internal identifier (e.g., `REGEX_EMAIL`)
- `value`: Display name in output (e.g., `"Regex: Email address"`)
- `regex_compiled_pos`: Optional legacy value ignored during detection
- `expression`: The regular expression pattern

Example:

```json
{
  "label": "REGEX_EMAIL",
  "value": "Regex: Email address",
  "regex_compiled_pos": 2,
  "expression": "\\b[\\w\\-\\.]+@(?:[\\w+\\-]+\\.)+\\w{2,10}\\b"
}
```

### AI-NER Labels

Each NER label defines:

- `label`: Internal identifier (e.g., `NER_PERSON`)
- `value`: Display name in output (e.g., `"AI-NER: Person"`)
- `term`: Term used by the AI model for matching

Example:

```json
{
  "label": "NER_PERSON",
  "value": "AI-NER: Person",
  "term": "Person's Name"
}
```

## Environment Variables

### LANGUAGE

English is the default. Set `LANGUAGE=de` to use German for CLI help and
human-readable output. Other language codes fall back to English.

```bash
LANGUAGE=de pbd-toolkit scan --help
LANGUAGE=en pbd-toolkit scan /data --regex
```

## Default Values

### Output Directory

- Default: `./output/`
- Override with: `--output-dir /path/to/output`

### Output Format

- Default: `csv`
- Choose `csv` for spreadsheet import or `csv-raw` for machine imports only.
  See [output formats](../user-guide/output-formats.md) for JSON, JSONL and XLSX.
- Override with: `--format json`

### NER Threshold

- Default: `0.5` (from `config_types.json`)
- Controls minimum confidence for AI-based matches

### File Size Limit

- Default: `500 MB` (from `config_types.json`)
- Files larger than this are skipped

## Customizing Detection

### Adding New Regex Patterns

1. Add a `label` and `expression` to the `regex` array in `pbd_toolkit/core/config_types.json`.
2. Order the rules by priority for matches at the same start position.
3. Run `pbd-toolkit doctor` and test with `pbd-toolkit test-pattern --text "probe@example.test"`.

See [authoring regex rules](../developer/config-reference.md#authoring-regex-rules)
for loading external YAML or JSON files in Python and migrating numeric backreferences.

### Modifying NER Labels

1. Edit `config_types.json`
2. Modify entries in the `ai-ner` array
3. Ensure `term` values match what the GLiNER model expects
4. Test with `--ner` flag

## Best Practices

1. **Backup Configuration**: Always backup `config_types.json` before making changes
2. **Test Changes**: Test regex patterns with a small dataset first
3. **Documentation**: Document any custom patterns you add
4. **Version Control**: Keep configuration files in version control
