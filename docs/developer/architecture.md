# Architecture

This document provides an overview of the pbD Toolkit's architecture and design principles.

## Overview

The pbD Toolkit is a modular, extensible system for detecting personally identifiable information (PII) in various file formats.

## Core Components

### Main Entry Point

The installed `pbd-toolkit` script calls `pbd_toolkit.core.cli:cli`.
`python -m pbd_toolkit` and `python -m pbd_toolkit.core.cli` use the same
entry point.

Each command has its own module under `pbd_toolkit/core/cli/`. For example,
`install-hook` lives in `install_hook.py`. To add a command, import `app`
from `pbd_toolkit.core.cli.app`, decorate the function with `@app.command()`
and import it in `cli/__init__.py`. The import order determines the order
in `--help`. Global options such as `--version` live in `cli/app.py`.

The `scan` command spans several modules.

- `cli/scan.py` declares the command signature and invokes `ScanRunner`.
  `cli/engine_params.py` and `cli/scan_params.py` define the Typer arguments,
  flags and help text.
- `cli/common.py` resolves options, validates the configuration and builds
  output paths. `core/bootstrap.py` provides the logging, localization and
  telemetry helpers.
- `core/scan_runner.py` coordinates file discovery, processing, caching
  and writing for both the CLI and REST API.
- `cli/scan_results.py` runs the requested post-scan integrations, prints
  the summary and applies the CLI exit codes.

### Core Modules

**Directory**: `pbd_toolkit/core/`

- **scanner.py**: FileScanner class for directory traversal and file discovery
- **processor.py**: TextProcessor class for text extraction and PII detection
- **statistics.py**: Statistics class for tracking processing metrics
- **context.py**: ApplicationContext dataclass for dependency injection
- **config_loader.py**: ConfigLoader for loading YAML/JSON config files
- **exceptions.py**: Custom exception types
- **engines/**: Detection engine implementations and registry

### Configuration System

The CLI and REST service both resolve inputs to `ScanOptions` in
`core/scan_options.py`. Typer provides parameter sources and the API uses
Pydantic's supplied fields. Explicit zero and false values survive the
merge. `Config.from_options` applies engine settings, loads runtime settings
and initializes models. `ScanRequest.from_options` passes the corresponding
controls to the runner. Callers supply their own output writers, worker
counts and registry snapshots. `Config.from_args` remains a compatibility
adapter for existing argparse callers.

For a new option, define its type and default on `ScanOptions` and expose
the matching Typer parameter. Decide whether REST clients should control
it. Update the API model, service and allowlist for a public field, or
record the exclusion in `tests/test_scan_options.py`. That test compares
the three surfaces, including aliases defined by `EngineName`. Built-in
registrations use those aliases. Plugin registrations keep their string keys.

The [API cache](../user-guide/api-server.md#incremental-scans) is local to
the service. Both entry points use the same file eligibility checks and
scan fingerprint in `core/scan_cache.py`. Only the CLI accepts a cache path.

### Scoped configuration

`Config` keeps the writable fields used by existing Python callers during
setup. Each of its four properties returns a frozen snapshot. Read the
property once when constructing a component. Later changes to the facade
affect future snapshots only.

- `config.scan` (`ScanConfig`) controls discovery, validation, exclusions,
  resource limits and image processing. `FileScanner` takes these settings
  and uses the logger and verbosity from the optional runtime argument.
- `config.engine` (`EngineConfig`) holds the enabled engines, models,
  thresholds, labels, endpoint settings and diagnostics. Registered engine
  factories receive this type, including factories in registry snapshots.
- `config.output` (`OutputConfig`) controls filtering, deduplication,
  chunking, result formatting and analytics. `ApplicationContext.for_reporting()`
  combines these settings with the scan path, enabled method flags and
  reporting services. This keeps model objects and API keys out of reports.
- `config.runtime` (`RuntimeConfig`) carries the logger, verbosity, CSV
  handles, translation function and NER counters.

Collections of settings use tuples and read-only copies of mappings.
Models, loggers, streams and counters keep their identity so components
can share the same resources during a scan.

```python
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.scanner import FileScanner

config = Config(path="data", exclude_patterns=["*.bak"])
scanner = FileScanner(config.scan, runtime=config.runtime)
config.exclude_patterns.append("*.tmp")
assert scanner.scan_config.exclude_patterns == ("*.bak",)
assert config.scan.exclude_patterns == ("*.bak", "*.tmp")
```

### File Processing

**Directory**: `pbd_toolkit/file_processors/`

Modular file processor system:
- **Base Processor**: `base_processor.py` - Abstract base class
- **Registry**: `registry.py` - Automatic processor discovery
- **Processors**: Individual processors for each file format

### PII Detection

**Files**: `matches.py`, `pbd_toolkit/core/processor.py`, `pbd_toolkit/core/engines/`

The detection system consists of:
- **TextProcessor** (`pbd_toolkit/core/processor.py`): Coordinates text extraction and PII detection
- **Engine Registry** (`pbd_toolkit/core/engines/registry.py`): Manages multiple detection engines
- **Detection Engines**: RegexEngine, GLiNEREngine, SpacyNEREngine, PydanticAIEngine
- **PiiMatchContainer** (`matches.py`): Stores detected PII matches, handles whitelist filtering

**Note**: Output writing is handled by `pbd_toolkit/core/writers.py`, not `matches.py`.

### Constants

**File**: `constants.py`

- Application-wide constants
- Output directory configuration
- NER model configuration

Each scan carries its settings and runtime services through `Config` and
`ApplicationContext`.

## Design Patterns

### Processor Pattern

File processors follow a consistent interface:

```python
class BaseFileProcessor:
    def can_process(self, extension: str, file_path: str = "") -> bool:
        """Check if this processor can handle the file."""
        pass
    
    def extract_text(self, file_path: str) -> str:
        """Extract text content from the file."""
        pass
```

### Registry Pattern

The `FileProcessorRegistry` automatically discovers and manages processors:
- Processors register themselves on import
- Registry selects appropriate processor for each file
- Caching for performance optimization

The `EngineRegistry` follows the same pattern for detection engines.

**Registration lifecycle**: both registries hold process-wide, class-level state
populated exactly once, at import time — `pbd_toolkit/file_processors/__init__.py` and
`pbd_toolkit/core/engines/__init__.py` respectively call `register()` at module scope before
any worker thread or request handler runs. Application code (CLI, API, scanner
workers) never registers anything itself; it only reads the registry through
`get_processor`/`get_engine` and friends.

**Thread safety**: `register()` is not thread-safe and must only be called during
import or from a single-threaded setup/test context. Reads are safe to call
concurrently once import-time registration has finished — CPython's GIL makes
individual dict/list reads atomic, and the tables are not mutated during a scan.

**Isolation for tests and API/server use**: because the registries are shared,
process-wide state, calling `register()` or `clear()` directly in a test leaks
into every test that runs afterwards in the same process. Both registries expose:
- `isolated()` — a context manager that scopes `register()`/`clear()` calls to a
  `with` block and restores the previous table on exit, even if the block raises.
  Use this in tests instead of calling `register()`/`clear()` directly.
- `snapshot()` — returns an independent, read-only view (`EngineRegistrySnapshot` /
  `FileProcessorRegistrySnapshot`) of what was registered at that moment, unaffected
  by later `register()` calls against the global registry. Useful for a long-lived
  API/server process that wants a stable engine/processor set for a request.

**Injecting a registry into the scan pipeline**: a snapshot is only useful if the
pipeline can be told to use it, so the scan components accept one explicitly:

| Component | Parameter(s) | Default when omitted |
| --- | --- | --- |
| `FileScanner` | `file_processor_registry` | global `FileProcessorRegistry` |
| `TextProcessor` | `file_processor_registry`, `engine_registry` | global registries |
| `ScanRequest` → `ScanRunner.run` | `file_processor_registry`, `engine_registry` | `None` → globals |
| `ScannerService` | — (snapshots both at construction) | n/a |

The parameters are typed against the `FileProcessorRegistryLike` /
`EngineRegistryLike` protocols. Both the registry *class object* (whose
classmethods bind to exactly those signatures) and a snapshot instance satisfy
them, so a call site can be handed either — or a test double — unchanged.

Omitting the parameters preserves the previous behaviour exactly, which is what
the CLI wants: it is a short-lived process that registers once at import and
never mutates the registries afterwards. `ScannerService` is the opposite case —
it lives as long as the API server — so it captures one snapshot pair in
`__init__` and reuses it for every scan, ensuring a scan's processor/engine set
cannot shift underneath it.

> **Snapshot timing.** Registration happens as an *import side effect* of the
> `pbd_toolkit.file_processors` and `pbd_toolkit.core.engines` packages. `pbd_toolkit/api/app.py` imports neither, so
> `ScannerService.__init__` imports them explicitly before snapshotting. Without
> that, the snapshots would capture empty registries and every API scan would
> silently process zero files.

### Strategy Pattern

Detection methods (regex vs. NER) are implemented as strategies:
- Both methods can be enabled simultaneously
- Easy to add new detection methods
- Independent configuration

## Data Flow

```
1. Command Line Arguments (pbd_toolkit/core/cli/scan.py)
   ↓
2. Configuration Setup (pbd_toolkit/core/cli/common.py, ScanOptions, Config)
   ↓
3. Application Context Creation (pbd_toolkit/core/context.py)
   ↓
4. File Discovery (pbd_toolkit/core/scanner.py - FileScanner)
   ↓
5. Processor Selection (pbd_toolkit/file_processors/registry.py)
   ↓
6. Text Extraction (pbd_toolkit/file_processors/*.py)
   ↓
7. PII Detection (pbd_toolkit/core/processor.py - TextProcessor)
   ↓
   - Engine Registry (pbd_toolkit/core/engines/registry.py)
   - Multiple engines: regex, GLiNER, spaCy, Ollama, OpenAI
   ↓
8. Whitelist Filtering (matches.py - PiiMatchContainer)
   ↓
9. Output Generation (pbd_toolkit/core/writers.py - OutputWriter)
   ↓
10. CLI Summary and Exit Status (pbd_toolkit/core/cli/scan_results.py)
```

## Threading Model

The toolkit uses a callback-based approach for file processing, with concurrency
ownership centralized in one place (issue #79):

- `ScanRunner` (`pbd_toolkit/core/scan_runner.py`) is the **sole owner** of the file-worker
  thread pool: it decides whether to create a `ThreadPoolExecutor` from the
  resolved `worker_count` (`--mode safe` → 1, i.e. no file executor; `--jobs`
  or `--mode fast`/`balanced` → a real pool), submits work to it via the
  `file_callback` it hands to `FileScanner.scan`, and shuts it down in a
  `finally` block so cleanup happens even if scanning raises.
- `FileScanner` itself never constructs an executor. It stays sequential
  internally and only knows about `concurrent.futures.Future` in the abstract:
  if a callback returns one, the scanner tracks it in `pending_futures` and
  bounds that list (`max_pending_futures`) to avoid unbounded memory growth on
  very large directory trees, draining/awaiting futures and surfacing their
  exceptions as scan errors.
- The REST API (`pbd_toolkit/api/scanner_service.py`) forces `worker_count=1`, so API scans
  always take the sequential path through the same `ScanRunner`.
- Each detection engine handles thread safety internally (locks for model calls)
- Match storage uses locks for thread safety

### Regex workers

Python's `re` can hold the GIL throughout a search. A thread waiting on the
result cannot reliably interrupt it. `core/regex_runtime.py` shares up to four
local Python interpreters per application process across detection and
whitelist checks, including overlapping API scans. Each interpreter has one
thread for pipe I/O. Sequential scans reuse one worker. The last scan or
standalone operation closes the remaining workers.

The fixed command runs `core/_regex_worker.py` with `sys.executable -I -S`.
The helper uses only the standard library. The pattern, flags and input travel
over stdin. The helper sends back only positions and participating group
indices, or a whitelist hit, followed by a completion marker. Child stderr is
discarded. The parent assigns labels, validates checksums and applies filters.
Whitelist checks run outside the match storage lock.

Each operation takes the earlier of the monotonic file deadline and its own
deadline. Queueing and pipe I/O consume this budget. On cancellation the
parent kills and reaps the child before joining the I/O thread and returning
the slot. The next request can start a replacement. OS scheduling, request
encoding, process creation and cleanup can add latency. This bounds searches,
with no hard real-time guarantee for the entire scan. If the interpreter cannot
start, the scan reports [incomplete coverage](../user-guide/cli.md#fail-on-incomplete).

**Platform coverage.** The lifecycle tests use pipes and `Popen.kill()` without
requiring `fork` or Unix signals in application code. Linux CI covers CPython
3.11, 3.12 and 3.13. Windows and macOS remain unverified. Run
`python -m pytest tests/test_regex_deadlines.py tests/test_regex_engine.py`
on each platform to check cancellation, blocked writes, shutdown and reuse.

**Local timings.** Median milliseconds across five scans after one warm-up
on Linux x86-64, CPython 3.12.14. Each run called `ScanRunner.run` with the
regex engine and one file worker, including worker startup and cleanup.
All runs checked coverage and match counts. These synthetic measurements show
the startup cost and vary with host load.

| Input | Before (`ff90e9d`) | Isolated workers |
|---|---:|---:|
| One short text with two emails | 0.9 | 27.0 |
| 250 such files | 135.4 | 154.5 |
| 250 files with six emails each, half whitelisted | 520.0 | 430.4 |
| Five 84 kB ASCII files with two emails each | 296.0 | 341.1 |

## Error Handling

Errors are collected during processing:
- File-level errors (permission, corruption, etc.)
- Processing errors (extraction failures)
- NER model errors (GPU, memory, etc.)

All errors are logged and reported in the output.

## Internationalization

The CLI defaults to English. `LANGUAGE=de` selects German for help,
diagnostics and summaries. `core/cli/help.py` resolves Typer help at
invocation time. Gettext loads the compiled catalogs from
`pbd_toolkit/locales/`. See the [translation workflow](i18n.md).

## Extension Points

### Adding File Processors

See [Adding File Processors](adding-processors.md) for details.

### Adding Detection Methods

See [Engines Documentation](engines.md) for details on adding new detection engines.

For regex patterns:
1. Add pattern to `config_types.json`
2. Pattern is automatically compiled in `config.py`
3. RegexEngine automatically uses all patterns from config

### Adding Output Formats

1. Implement an `OutputWriter` in `pbd_toolkit/core/writers.py` and register it in `create_output_writer()`.
2. Map the format to its file extension in `pbd_toolkit/core/cli/common.py`.
3. Check the `--format` help in `pbd_toolkit/core/cli/scan_params.py` and test the generated file with `pbd-toolkit scan`.

## Performance Considerations

### Memory Management

- PDFs are processed in chunks
- Large files are handled efficiently
- Memory usage scales with number of matches

### Processing Speed

- Regex detection is very fast
- NER detection is slower (model inference)
- File I/O is optimized
- Progress tracking has minimal overhead

### Scalability

- Handles large directories (millions of files)
- Configurable file size limits
- Stop-count option for testing
- Progress reporting for long operations
- Per-engine concurrency limits to avoid overwhelming local model servers (e.g. vLLM/LocalAI/Ollama)

## Testing

See [Testing](testing.md) for information on the test suite.

## Dependencies

Key dependencies:
- `gliner`: NER model
- `pdfminer.six`: PDF processing
- `python-docx`: DOCX processing
- `beautifulsoup4`: HTML processing
- `openpyxl`: Excel output
- `tqdm`: Progress bars

See `requirements.txt` for complete list.
