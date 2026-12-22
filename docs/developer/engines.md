# Detection Engines Architecture

## Overview

The pbD Toolkit uses a plugin-based engine architecture that allows multiple detection engines to run in parallel. This design enables easy extension with new detection methods without modifying core processing logic.

In the current implementation, enabled engines are executed **sequentially per text chunk/file** (with per-engine locks to ensure thread safety). The architecture is designed so future parallel execution can be added safely, but it is not enabled today.

## Engine Architecture

### Engine Protocol

All detection engines implement the `DetectionEngine` protocol:

```python
class DetectionEngine(Protocol):
    name: str
    enabled: bool
    
    def detect(text: str, labels: list[str] | None = None) -> list[DetectionResult]:
        """Detect PII in text."""
        pass
    
    def is_available(self) -> bool:
        """Check if engine is available."""
        pass
```

### DetectionResult

All engines return `DetectionResult` objects:

```python
@dataclass
class DetectionResult:
    text: str
    entity_type: str
    confidence: float | None = None
    engine_name: str = ""
    metadata: dict = field(default_factory=dict)
```

## Engine Registry

Engines are registered in `pbd_toolkit/core/engines/__init__.py`:

```python
EngineRegistry.register("regex", RegexEngine)
EngineRegistry.register("gliner", GLiNEREngine)
EngineRegistry.register("spacy-ner", SpacyNEREngine)
EngineRegistry.register("pydantic-ai", PydanticAIEngine)
EngineRegistry.register("vector-search", VectorEngine)
```

## Available Engines

### RegexEngine

**Location**: `pbd_toolkit/core/engines/regex_engine.py`

Fast pattern-based detection using compiled regex patterns.

**Features**:
- Credit card validation (Luhn algorithm)
- Thread-safe
- No external dependencies

### GLiNEREngine

**Location**: `pbd_toolkit/core/engines/gliner_engine.py`

AI-powered NER using GLiNER model.

**Features**:
- Thread-safe model calls
- Confidence scores
- GPU support

### SpacyNEREngine

**Location**: `pbd_toolkit/core/engines/spacy_engine.py`

German-optimized NER using spaCy models.

**Features**:
- Multiple model sizes (sm, md, lg)
- German-specific optimization
- Local execution

### PydanticAIEngine

**Location**: `pbd_toolkit/core/engines/pydantic_ai_engine.py`

Unified LLM-based detection using PydanticAI. Replaces the old OllamaEngine, OpenAICompatibleEngine, and MultimodalEngine.

**Features**:
- Type-safe structured outputs with Pydantic models
- Supports multiple providers: Ollama, OpenAI, Anthropic
- Completely offline (with Ollama)
- Cloud-based (with OpenAI/Anthropic)
- Multimodal image detection support
- Adaptive rate limiting (preserved from OllamaEngine)
- Automatic retry mechanism
- Unified interface for all LLM providers

### VectorEngine

**Location**: `pbd_toolkit/core/engines/vector_engine.py`
**Supporting module**: `pbd_toolkit/core/indexer/` (`DocumentIndexer`, `pii_queries`)

Semantic similarity-based detection using sentence-transformers embeddings. Operates in two modes:

**Inline mode** (default with `--vector-search`):
- Embeds each text chunk and computes cosine similarity against pre-computed exemplar vectors
- Returns `VECTOR_*` category results for chunks that exceed the threshold
- Thread-safe; model is lazily loaded and cached at the class level

**Triage mode** (`--vector-triage`):
- Exposes a `triage_pass(text) -> bool` method called by `TextProcessor` before the main engine loop
- Chunks without a PII signal are skipped entirely – other engines never see them
- Useful for reducing LLM API costs on large collections

**Optional index persistence** (`--vector-save-index`):
- After the scan, `finalize()` is called by `TextProcessor` and the FAISS index is written to disk
- A saved index can be reloaded with `--vector-load-index` for cross-document queries

**`pbd_toolkit/core/indexer/pii_queries.py`** defines 13 PII categories with 7 exemplar texts each (DE + EN):
`VECTOR_PERSON`, `VECTOR_ADDRESS`, `VECTOR_EMAIL`, `VECTOR_PHONE`, `VECTOR_ID_DOCUMENT`,
`VECTOR_SSN`, `VECTOR_FINANCIAL`, `VECTOR_CREDITCARD`, `VECTOR_HEALTH`, `VECTOR_BIOMETRIC`,
`VECTOR_LOCATION`, `VECTOR_VEHICLE`, `VECTOR_CREDENTIALS`

**`pbd_toolkit/core/indexer/document_indexer.py`** – `DocumentIndexer`:
- Lazily loads the sentence-transformers model (class-level cache, shared across instances)
- Pre-computes and normalises all exemplar embeddings on first use (built-in + custom)
- `detect(text)` → embed + cosine similarity → sorted `CategoryMatch` list
- `add_chunk(text, file_path, file_hash)` + `save_index()` / `_load_faiss_index()` for FAISS persistence
- `query_similar_chunks(text, top_k, threshold)` → dispatches to `_faiss_search()` (disk-loaded index) or `_brute_force_search()` (in-memory)
- `get_indexed_file_hashes()` → `dict[str, str]` mapping file path → SHA-256 hash (for incremental updates)

**Custom exemplars** (`--vector-custom-exemplars`):
- `DocumentIndexer.__init__` accepts `custom_exemplars_path: str | None`
- Loads YAML or JSON: `{category_label: [exemplar_text, ...], ...}`
- Merged with built-in exemplars; custom entries override built-in ones for the same key
- Passed through from `VectorEngine` via the `vector_custom_exemplars` config field

**File context tracking** (`VectorEngine`):
- `VectorEngine.set_current_file(file_path, file_hash)` stores per-thread state via `threading.local()`
- Called by `Processor.process_file()` before each file is processed (when `--vector-save-index` is active)
- Enables `add_chunk()` to associate each indexed chunk with the correct source file and hash

**`pbd-toolkit query <index> <text>`** CLI subcommand:
- Loads a saved FAISS index from `<index>.faiss` + `<index>.meta`
- Calls `query_similar_chunks()` to find semantically similar chunks
- Outputs results in `human` (default) or `json` format

**Key design decisions**:
- `text` in `DetectionResult` is the full chunk (not an exact span) – use alongside NER/regex for precise spans
- Confidence is the cosine similarity score (0.0–1.0)
- Privacy-first defaults: local model, no network calls, FAISS index stores only embeddings + file paths
- SHA-256 file hashes in `.meta` lay the foundation for a future incremental index (skip unchanged files)

## Adding a New Engine

### Step 1: Create Engine Class

Create a new file in `pbd_toolkit/core/engines/`:

```python
# pbd_toolkit/core/engines/my_engine.py
from pbd_toolkit.core.engines.base import DetectionEngine, DetectionResult
from config import Config

class MyEngine:
    name = "my-engine"
    
    def __init__(self, config: Config):
        self.config = config
        self.enabled = getattr(config, 'use_my_engine', False)
        # Initialize your engine here
    
    def detect(self, text: str, labels: list[str] | None = None) -> list[DetectionResult]:
        # Your detection logic
        results = []
        # ... detection code ...
        return results
    
    def is_available(self) -> bool:
        return self.enabled and self._model_loaded
```

### Step 2: Register Engine

Add to `pbd_toolkit/core/engines/__init__.py`:

```python
try:
    from pbd_toolkit.core.engines.my_engine import MyEngine
    EngineRegistry.register("my-engine", MyEngine)
except ImportError:
    pass
```

### Step 3: Add Configuration

Update `config.py`:

```python
@dataclass
class Config:
    # ... existing fields ...
    use_my_engine: bool = False
    my_engine_setting: str = "default"
```

### Step 4: Add CLI Arguments

Update `setup.py`:

```python
parser.add_argument("--my-engine", action="store_true",
                   help="Use my engine for detection")
parser.add_argument("--my-engine-setting", default="default",
                   help="My engine setting")
```

### Step 5: Update TextProcessor

The `TextProcessor` automatically discovers engines from the registry, so no changes needed if you follow the protocol.

## Thread Safety

Each engine should handle thread safety:

1. **Stateless engines** (like regex): No special handling needed
2. **Model-based engines** (like GLiNER): Use locks for model calls
3. **API-based engines** (like Ollama): Use locks or connection pooling

Example:

```python
import threading

class MyEngine:
    def __init__(self, config):
        self._lock = threading.Lock()
    
    def detect(self, text, labels=None):
        with self._lock:
            # Thread-safe model call
            results = self.model.predict(text)
        return results
```

## Error Handling

Raise `EngineError` when a text could not be analysed. An empty list means "analysed,
nothing found", so returning one after a failure hides the gap from the user:

```python
def detect(self, text: str, labels: list[str] | None = None) -> list[DetectionResult]:
    try:
        # Detection logic
        return results
    except Exception as e:
        raise EngineError(f"MyEngine detection failed: {e}") from e
```

`TextProcessor` logs the failure, lists the file in the scan's errors and keeps the findings
of the other engines and text chunks. Pass `partial_results=` to keep findings from the
part that was analysed.

If a requested engine returns `False` from `is_available()` or fails to construct, the scan
is not started. Log the reason as a warning.

## Testing

Create tests in `tests/test_engines.py`:

```python
def test_my_engine_detect():
    mock_config = Mock(spec=Config)
    mock_config.use_my_engine = True
    # ... setup ...
    
    engine = MyEngine(mock_config)
    results = engine.detect("test text")
    
    assert len(results) > 0
```

## Best Practices

1. **Visible failures**: Raise `EngineError`; never return an empty list on failure
2. **Logging**: Log why the engine is unavailable; use debug for verbose info
3. **Configuration**: Use `getattr()` with defaults for optional config
4. **Documentation**: Document engine-specific requirements
5. **Testing**: Test both success and error cases

## Performance Considerations

- **Fast engines** (regex): Can run in parallel without locks
- **Slow engines** (LLMs): Consider batching or rate limiting (e.g., PydanticAIEngine implements adaptive rate limiting)
- **Resource-intensive**: Check availability before processing
- **Caching**: Consider caching for repeated patterns

## Output Format

All engines should return results in the same format:

```python
DetectionResult(
    text="detected text",
    entity_type="ENTITY_TYPE",
    confidence=0.95,  # Optional
    engine_name="my-engine",
    metadata={"custom": "data"}  # Optional
)
```

The `TextProcessor` aggregates results from all engines and adds them to the match container.
