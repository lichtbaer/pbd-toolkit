"""Build immutable, component-specific settings from the legacy Config facade.

ScanOptions resolves CLI, profile, configuration file and API inputs. Config
owns the flat, writable compatibility fields while models and runtime resources
are prepared. Consumers take a scoped snapshot at their setup boundary.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from gliner import GLiNER

    from pbd_toolkit.core.protocols import CsvRowWriter

from pbd_toolkit.core import constants
from pbd_toolkit.core.llm_endpoints import require_multimodal_base_url
from pbd_toolkit.core.regex_rules import compile_regex_rules
from pbd_toolkit.core.resources import load_config_types
from pbd_toolkit.core.scan_options import OPTION_NAMES, ScanOptions


@dataclass
class NerStats:
    """Statistics for NER processing."""

    total_chunks_processed: int = 0
    total_entities_found: int = 0
    total_processing_time: float = 0.0
    entities_by_type: dict[str, int] = field(default_factory=dict)
    errors: int = 0


@dataclass(frozen=True, slots=True)
class ScanConfig:
    """File discovery and safety-limit parameters for a scan run."""

    path: str = ""
    whitelist_path: str | None = None
    stop_count: int | None = None
    use_magic_detection: bool = False
    image_privacy: bool = False
    image_ocr: bool = False
    image_faces: bool = False
    image_raw_size: str | None = None
    magic_detection_fallback: bool = True
    use_incremental: bool = False
    cache_path: str | None = None
    # 500 MB: prevents OOM on memory-constrained systems while still covering
    # large database dumps and mail archives common in GDPR audit scenarios.
    # Can be raised via config file for environments with sufficient RAM.
    max_file_size_mb: float = 500.0
    # 5-minute hard timeout per file prevents infinite loops caused by
    # malformed archives (e.g. recursive ZIPs, cyclic XML includes, corrupt PDFs).
    max_processing_time_seconds: int = 300
    # Backpressure cap: limits the number of in-flight async file callbacks so
    # that the scanner does not exhaust OS file descriptors on deep directory trees.
    max_pending_futures: int = 512
    # Glob patterns for files/directories to skip during scanning.
    exclude_patterns: tuple[str, ...] = ()
    max_whitelist_regex_len: int = field(default=500, metadata={"export": False})

    def __post_init__(self) -> None:
        object.__setattr__(self, "exclude_patterns", tuple(self.exclude_patterns))

    def validate_path(
        self, translate: Callable[[str], str] | None = None
    ) -> tuple[bool, str | None]:
        """Validate the search path.

        Args:
            translate: Optional translation function for the error message
                (``Config`` passes its own ``_`` here so translated CLI output
                is preserved even though ``ScanConfig`` has no translation
                function of its own).

        Returns:
            Tuple of (is_valid, error_message)
        """
        translate_func = translate or (lambda x: x)
        if not self.path:
            return False, translate_func("--path parameter cannot be empty")

        if not os.path.exists(self.path):
            return False, translate_func("Path does not exist: {}").format(self.path)

        if not os.path.isdir(self.path):
            return False, translate_func("Path is not a directory: {}").format(
                self.path
            )

        if not os.access(self.path, os.R_OK):
            return False, translate_func("Path is not readable: {}").format(self.path)

        return True, None

    def validate_file_path(self, file_path: str) -> tuple[bool, str | None]:
        """Validate file path and check for path traversal.

        Args:
            file_path: Path to validate

        Returns:
            Tuple of (is_valid, error_message)
        """
        try:
            # Resolve to absolute paths to prevent path traversal
            real_base = os.path.realpath(self.path)
            real_file = os.path.realpath(file_path)

            # Check if file is within base directory
            if not real_file.startswith(real_base + os.sep) and real_file != real_base:
                return False, "Path traversal attempt detected"

            # Check file size limit
            if os.path.isfile(file_path):
                file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
                if file_size_mb > self.max_file_size_mb:
                    return (
                        False,
                        f"File too large: {file_size_mb:.2f} MB (max: {self.max_file_size_mb} MB)",
                    )

            return True, None
        except (OSError, ValueError) as e:
            return False, f"Path validation error: {str(e)}"


@dataclass(frozen=True, slots=True)
class EngineConfig:
    """Configuration related to detection engines."""

    # Engine flags
    use_regex: bool = False
    use_ner: bool = False
    use_spacy_ner: bool = False
    use_ollama: bool = False
    use_openai_compatible: bool = False
    use_multimodal: bool = False
    use_pydantic_ai: bool = False

    # spaCy
    spacy_model_name: str = "de_core_news_lg"

    # Ollama
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    ollama_timeout: int = 30  # seconds; generous for local inference on CPU

    # OpenAI-compatible
    openai_api_base: str = "https://api.openai.com/v1"
    openai_api_key: str | None = field(default=None, repr=False)
    openai_model: str = "gpt-4o-mini"
    openai_timeout: int = 30  # seconds; network API; 30 s is P99 for most providers

    # Multimodal gets 2× the text timeout because image payloads are sent as
    # base64-encoded data URLs, which are substantially larger than text prompts
    # and cause higher network and server processing latency.
    multimodal_api_base: str | None = None
    multimodal_api_key: str | None = field(default=None, repr=False)
    multimodal_model: str = "gpt-4-vision-preview"
    multimodal_timeout: int = 60

    # PydanticAI unified engine
    pydantic_ai_provider: str = "openai"
    pydantic_ai_model: str | None = None
    pydantic_ai_api_key: str | None = field(default=None, repr=False)
    pydantic_ai_base_url: str | None = None

    # LLM retry
    llm_max_retries: int = 3
    llm_retry_base_delay: float = 1.0

    # Vector search
    use_vector_search: bool = False
    use_vector_triage: bool = False
    vector_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    vector_threshold: float = 0.75
    vector_save_index: str | None = None
    vector_load_index: str | None = None
    vector_custom_exemplars: str | None = None
    vector_index_store_text: bool = True

    # Concurrency
    engine_concurrency_limits: Mapping[str, int] = field(default_factory=dict)

    # Detection inputs and diagnostics are deliberately excluded from export.
    regex_pattern: re.Pattern | None = field(
        default=None, repr=False, metadata={"export": False}
    )
    ner_model: GLiNER | None = field(
        default=None, repr=False, metadata={"export": False}
    )
    ner_labels: tuple[str, ...] = field(default=(), metadata={"export": False})
    ner_threshold: float = field(
        default=constants.NER_THRESHOLD, metadata={"export": False}
    )
    ner_label_thresholds: Mapping[str, float] = field(
        default_factory=dict, metadata={"export": False}
    )
    ollama_labels: tuple[Mapping[str, str], ...] = field(
        default=(), metadata={"export": False}
    )
    logger: logging.Logger | None = field(
        default=None, repr=False, metadata={"export": False}
    )
    verbose: bool = field(default=False, metadata={"export": False})
    _: Callable[[str], str] = field(
        default=str, repr=False, compare=False, metadata={"export": False}
    )

    def __post_init__(self) -> None:
        # Own the backing dictionaries. A proxy alone would track changes to the caller's dict.
        object.__setattr__(self, "ner_labels", tuple(self.ner_labels))
        object.__setattr__(
            self,
            "ollama_labels",
            tuple(MappingProxyType(dict(label)) for label in self.ollama_labels),
        )
        for name in ("engine_concurrency_limits", "ner_label_thresholds"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))


@dataclass(frozen=True, slots=True)
class OutputConfig:
    """Configuration related to output and processing behaviour."""

    outname: str | None = None
    enable_deduplication: bool = False
    min_confidence: float = 0.0
    text_chunk_size: int = 0
    text_chunk_overlap: int = 200
    context_chars: int = 0
    analytics_enabled: bool = False
    analytics_db_path: str = ".pbd_analytics.db"
    min_severity: str | None = field(default=None, metadata={"export": False})
    fail_on_severity: str | None = field(default=None, metadata={"export": False})
    dedup_max_entries: int = field(default=500_000, metadata={"export": False})


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    """Runtime services shared across components: logging, verbosity, CSV sink.

    These are cross-cutting dependencies rather than scan/engine/output
    *settings*, but they are still needed by low-level components (e.g. the
    scanner) that should not otherwise depend on the full ``Config`` object.
    """

    logger: logging.Logger | None = field(default=None)
    verbose: bool = False
    csv_writer: CsvRowWriter | None = field(default=None)
    csv_file_handle: object | None = field(default=None)

    ner_stats: NerStats = field(default_factory=NerStats)
    _: Callable[[str], str] = field(default=lambda x: x, repr=False)


@dataclass
class Config:
    """Compatibility facade and construction boundary for scan settings.

    Legacy callers can still assign flat attributes. Each group is built on
    demand from these fields, so no second copy needs synchronisation. A group
    already passed to a component stays stable when the facade changes.
    Runtime services such as loggers, models and counters retain their identity.
    """

    # CLI Arguments (top-level for convenience)
    path: str = ""
    use_regex: bool = False
    use_ner: bool = False
    verbose: bool = False
    outname: str | None = None
    whitelist_path: str | None = None
    stop_count: int | None = None

    # New engine flags
    use_spacy_ner: bool = False
    use_ollama: bool = False
    use_openai_compatible: bool = False
    use_multimodal: bool = False
    use_pydantic_ai: bool = (
        False  # Unified LLM engine (replaces ollama, openai-compatible, multimodal)
    )

    # File type detection
    use_magic_detection: bool = False
    image_privacy: bool = False
    image_ocr: bool = False
    image_faces: bool = False
    image_raw_size: str | None = None
    magic_detection_fallback: bool = True

    # Dependencies
    logger: logging.Logger | None = field(default=None)
    csv_writer: CsvRowWriter | None = field(default=None)
    csv_file_handle: object | None = field(default=None)

    # Processing configuration
    regex_pattern: re.Pattern | None = field(default=None)
    ner_model: GLiNER | None = field(default=None)
    ner_labels: list[str] = field(default_factory=list)
    ner_threshold: float = field(default=constants.NER_THRESHOLD)
    # Optional per-label confidence thresholds for GLiNER, keyed by the GLiNER label
    # (e.g. {"Person's Name": 0.7, "Health Data": 0.4}).  Labels not listed fall back
    # to ner_threshold.  Lets operators tighten high-precision categories while keeping
    # recall on harder ones.
    ner_label_thresholds: dict = field(default_factory=dict)
    ner_stats: NerStats = field(default_factory=NerStats)

    # Ollama configuration
    ollama_labels: list[dict] = field(default_factory=list)

    # Engine-specific configuration
    spacy_model_name: str = "de_core_news_lg"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    ollama_timeout: int = 30
    openai_api_base: str = "https://api.openai.com/v1"
    openai_api_key: str | None = field(default=None, repr=False)
    openai_model: str = "gpt-4o-mini"
    openai_timeout: int = 30

    # Multimodal engine configuration
    multimodal_api_base: str | None = None
    multimodal_api_key: str | None = field(default=None, repr=False)
    multimodal_model: str = "gpt-4-vision-preview"
    multimodal_timeout: int = 60

    # PydanticAI unified engine configuration
    pydantic_ai_provider: str = "openai"  # ollama, openai, anthropic
    pydantic_ai_model: str | None = None  # Auto-determined from provider if None
    pydantic_ai_api_key: str | None = field(default=None, repr=False)
    pydantic_ai_base_url: str | None = None

    # Exponential backoff for transient LLM errors (rate limits, 503s).
    # 3 retries with 1 s base delay → waits 1 s, 2 s, 4 s before giving up.
    # Not applied to auth errors (401/403) or model-not-found errors (404),
    # which are permanent and should surface immediately to the operator.
    llm_max_retries: int = 3
    llm_retry_base_delay: float = 1.0

    # Incremental scanning: skip files whose content has not changed since last scan
    use_incremental: bool = False
    cache_path: str | None = None

    # Deduplication: skip identical (text, file, type) matches across engines
    enable_deduplication: bool = False

    # Vector search engine configuration
    use_vector_search: bool = False
    use_vector_triage: bool = False  # Use vector engine as pre-filter for other engines
    vector_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    vector_threshold: float = 0.75
    vector_save_index: str | None = None  # Path prefix to save FAISS index after scan
    vector_load_index: str | None = None  # Path prefix to load pre-built FAISS index
    vector_custom_exemplars: str | None = (
        None  # Path to YAML/JSON with custom PII exemplar categories
    )
    vector_index_store_text: bool = True  # False: saved .meta keeps no chunk text

    # Text chunking: split large texts into overlapping segments for NER.
    # 0 disables chunking (default). Recommended value: 2000 characters.
    text_chunk_size: int = 0
    text_chunk_overlap: int = 200

    # Context extraction: number of chars to capture around each finding (0 = disabled)
    context_chars: int = 0

    # Analytics: persist scan results to an analytics database for dashboards
    analytics_enabled: bool = False
    analytics_db_path: str = ".pbd_analytics.db"

    # Minimum confidence threshold for all engines (0.0 = accept all, 1.0 = only perfect matches)
    min_confidence: float = 0.0

    # Output severity filter: only include findings at or above this level in output
    min_severity: str | None = None

    # CI/CD: exit with non-zero code when findings at or above this level are present
    fail_on_severity: str | None = None

    # Path exclusion: glob patterns for files/directories to skip during scanning
    exclude_patterns: list[str] = field(default_factory=list)

    # Resource limits
    max_file_size_mb: float = 500.0
    max_processing_time_seconds: int = 300
    # Performance tuning
    # - max_pending_futures: bounds memory usage in FileScanner for async callbacks
    # - engine_concurrency_limits: per-engine concurrency caps (applied by engines that manage concurrency internally)
    max_pending_futures: int = 512
    engine_concurrency_limits: dict[str, int] = field(default_factory=dict)

    # Tuning limits (configurable via settings file)
    dedup_max_entries: int = 500_000
    max_whitelist_regex_len: int = 500

    # Translation function
    _: Callable[[str], str] = field(default=lambda x: x)

    def __post_init__(self):
        """Initialize derived configuration after object creation."""
        if self._ is None or not callable(self._):
            # Fallback if translation not set
            self._ = lambda x: x

    def _values_for(
        self, scope: type[ScanConfig | EngineConfig | OutputConfig | RuntimeConfig]
    ) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(scope)}

    @property
    def scan(self) -> ScanConfig:
        return ScanConfig(**self._values_for(ScanConfig))

    @property
    def engine(self) -> EngineConfig:
        return EngineConfig(**self._values_for(EngineConfig))

    @property
    def output(self) -> OutputConfig:
        return OutputConfig(**self._values_for(OutputConfig))

    @property
    def runtime(self) -> RuntimeConfig:
        return RuntimeConfig(**self._values_for(RuntimeConfig))

    def validate_path(self) -> tuple[bool, str | None]:
        """Validate the search path.

        Returns:
            Tuple of (is_valid, error_message)
        """
        return self.scan.validate_path(self._)

    def validate_file_path(self, file_path: str) -> tuple[bool, str | None]:
        """Validate file path and check for path traversal.

        Delegates to ``self.scan`` — kept as a thin top-level convenience
        method since most callers still hold a full ``Config``, but the
        scan-scoped logic itself lives on ``ScanConfig`` so components that
        only depend on ``config.scan`` (e.g. ``FileScanner``) can call it
        without needing the full ``Config`` object.

        Args:
            file_path: Path to validate

        Returns:
            Tuple of (is_valid, error_message)
        """
        return self.scan.validate_file_path(file_path)

    @classmethod
    def from_args(
        cls,
        args: argparse.Namespace,
        logger: logging.Logger,
        csv_writer: CsvRowWriter | None,
        csv_file_handle: object | None,
        translate_func: Callable[[str], str],
    ) -> Config:
        """Compatibility adapter for existing argparse callers."""
        values = {k: v for k, v in vars(args).items() if k in OPTION_NAMES}
        if values.get("multimodal") and "multimodal_api_key" not in values:
            # Only legacy callers without a separate key had this fallback.
            values["multimodal_api_key"] = values.get("openai_api_key")
        return cls.from_options(
            ScanOptions.resolve(values),
            logger,
            csv_writer,
            csv_file_handle,
            translate_func,
        )

    @classmethod
    def from_options(
        cls,
        options: ScanOptions,
        logger: logging.Logger | None = None,
        csv_writer: CsvRowWriter | None = None,
        csv_file_handle: object | None = None,
        translate_func: Callable[[str], str] | None = None,
    ) -> Config:
        """Build the same runtime configuration for CLI and API scans."""
        config = cls(
            path=options.path or "",
            use_regex=options.regex,
            use_ner=options.ner,
            use_spacy_ner=options.spacy_ner,
            use_ollama=options.ollama,
            use_openai_compatible=options.openai_compatible,
            use_multimodal=options.multimodal,
            use_pydantic_ai=options.pydantic_ai,
            image_privacy=options.image_privacy,
            image_ocr=options.image_ocr,
            image_raw_size=options.image_raw_size,
            image_faces=options.image_faces,
            use_magic_detection=options.use_magic_detection,
            magic_detection_fallback=options.magic_fallback,
            use_vector_search=options.vector_search,
            use_vector_triage=options.vector_triage,
            verbose=options.verbose,
            outname=options.outname,
            whitelist_path=options.whitelist,
            stop_count=options.stop_count,
            spacy_model_name=options.spacy_model,
            ollama_base_url=options.ollama_url,
            ollama_model=options.ollama_model,
            openai_api_base=options.openai_api_base,
            openai_api_key=options.openai_api_key,
            openai_model=options.openai_model,
            multimodal_api_base=options.multimodal_api_base,
            multimodal_api_key=options.multimodal_api_key,
            multimodal_model=options.multimodal_model,
            multimodal_timeout=options.multimodal_timeout,
            vector_model=options.vector_model,
            vector_threshold=options.vector_threshold,
            vector_save_index=options.vector_save_index or None,
            vector_load_index=options.vector_load_index or None,
            vector_custom_exemplars=options.vector_custom_exemplars or None,
            vector_index_store_text=not options.vector_index_no_text,
            pydantic_ai_provider=options.pydantic_ai_provider,
            pydantic_ai_model=options.pydantic_ai_model,
            pydantic_ai_api_key=options.pydantic_ai_api_key,
            pydantic_ai_base_url=options.pydantic_ai_base_url,
            use_incremental=options.incremental_enabled,
            cache_path=options.cache_path,
            enable_deduplication=options.deduplicate or options.confidence_fusion,
            text_chunk_size=max(0, options.text_chunk_size),
            text_chunk_overlap=options.text_chunk_overlap
            if options.text_chunk_overlap >= 0
            else ScanOptions.text_chunk_overlap,
            context_chars=max(0, options.context_chars),
            min_confidence=options.min_confidence,
            min_severity=options.min_severity.upper() if options.min_severity else None,
            fail_on_severity=options.fail_on_severity.upper()
            if options.fail_on_severity
            else None,
            exclude_patterns=list(options.exclude),
            analytics_enabled=options.analytics,
            analytics_db_path=options.analytics_db,
            logger=logger or logging.getLogger(__name__),
            csv_writer=csv_writer,
            csv_file_handle=csv_file_handle,
            _=translate_func or (lambda text: text),
        )
        config._load_runtime_settings()

        # Fail before anything is scanned if images have no chosen destination.
        if config.use_multimodal:
            config.multimodal_api_base = require_multimodal_base_url(
                config.engine, translate_func=config._
            )

        if config.use_regex:
            config._load_regex_pattern()

        # Load NER model if needed
        if config.use_ner:
            config._load_ner_model()

        return config

    def _load_runtime_settings(self) -> None:
        """Load runtime settings from config_types.json.

        This is best-effort: missing keys or malformed values should not break scans.
        """
        try:
            cfg = load_config_types()
        except FileNotFoundError:
            self.logger.debug("config_types.json not found, skipping runtime settings")
            return
        except Exception as exc:
            self.logger.warning(
                self._("Failed to load config_types.json for runtime settings: %s"), exc
            )
            return

        settings = cfg.get("settings", {}) if isinstance(cfg, dict) else {}
        if not isinstance(settings, dict):
            return

        max_file_size_mb = settings.get("max_file_size_mb")
        if isinstance(max_file_size_mb, (int, float)) and max_file_size_mb > 0:
            self.max_file_size_mb = float(max_file_size_mb)

        max_processing_time_seconds = settings.get("max_processing_time_seconds")
        if (
            isinstance(max_processing_time_seconds, int)
            and max_processing_time_seconds > 0
        ):
            self.max_processing_time_seconds = int(max_processing_time_seconds)

        max_pending_futures = settings.get("max_pending_futures")
        if isinstance(max_pending_futures, int) and max_pending_futures > 0:
            self.max_pending_futures = int(max_pending_futures)

        limits = settings.get("engine_concurrency_limits")
        if isinstance(limits, dict):
            cleaned: dict[str, int] = {}
            for k, v in limits.items():
                if isinstance(k, str) and isinstance(v, int) and v >= 1:
                    cleaned[k] = v
            self.engine_concurrency_limits = cleaned

    def _load_regex_pattern(self) -> None:
        """Clear stale rules and fail the scan if the replacement cannot compile."""
        self.regex_pattern = None
        try:
            data = load_config_types()
            if not isinstance(data, dict):
                raise ValueError(self._("Expected a configuration object"))
            entries = data.get("regex", [])
        except (OSError, ValueError) as exc:
            raise ValueError(
                self._("Failed to load regex rules: {}").format(exc)
            ) from exc
        pattern = compile_regex_rules(entries, translate_func=self._)
        if self.logger and any(
            entry.get("regex_compiled_pos", i) != i for i, entry in enumerate(entries)
        ):
            self.logger.warning(
                self._(
                    "Ignoring inconsistent legacy regex_compiled_pos values. "
                    "Each expression uses its own label and validator."
                )
            )
        self.regex_pattern = pattern

    def _load_ner_model(self) -> None:
        """Load NER model and labels.

        Loads the GLiNER model from HuggingFace and configures labels and threshold
        from config_types.json. Handles various error cases with specific error messages.
        Automatically detects and uses GPU if available (unless FORCE_CPU is True).
        """
        try:
            self.logger.info(self._("Loading NER model..."))

            # Disable telemetry for privacy
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            os.environ.setdefault("TORCH_DISABLE_TELEMETRY", "1")

            # Check for GPU availability
            device = "cpu"
            if not constants.FORCE_CPU:
                try:
                    import torch

                    if torch.cuda.is_available():
                        device = "cuda"
                        gpu_name = torch.cuda.get_device_name(0)
                        self.logger.info(self._("GPU detected: {}").format(gpu_name))
                    else:
                        self.logger.info(self._("Using CPU for NER processing"))
                except ImportError:
                    self.logger.debug("PyTorch not available, using CPU")
                except Exception as e:
                    self.logger.warning(
                        self._("GPU detection failed, using CPU: {}").format(e)
                    )
            else:
                self.logger.info(
                    self._("CPU forced for NER processing (FORCE_CPU=True)")
                )

            from gliner import GLiNER

            self.ner_model = GLiNER.from_pretrained(constants.NER_MODEL_NAME)

            # Move model to device if supported
            if device == "cuda" and hasattr(self.ner_model, "to"):
                try:
                    self.ner_model = self.ner_model.to(device)
                    self.logger.info(self._("NER model moved to GPU"))
                except Exception as e:
                    self.logger.warning(
                        self._("Failed to move model to GPU, using CPU: {}").format(e)
                    )

            self.logger.info(
                self._("NER model loaded: {}").format(constants.NER_MODEL_NAME)
            )

            config_data = load_config_types()

            # Load NER labels
            ner_config = config_data.get("ai-ner", [])
            self.ner_labels = [c["term"] for c in ner_config]

            # Load Ollama labels
            ollama_config = config_data.get("ollama-ner", [])
            # If no Ollama specific config, fallback to NER labels structure but adapted
            if not ollama_config:
                self.ollama_labels = [
                    {"term": c["term"], "description": c["term"]} for c in ner_config
                ]
            else:
                self.ollama_labels = ollama_config

            if not self.ner_labels:
                self.logger.warning(self._("No NER labels configured"))

            # Load threshold from config, fallback to constant
            settings = config_data.get("settings", {})
            self.ner_threshold = settings.get("ner_threshold", constants.NER_THRESHOLD)
            # Optional per-label thresholds (keyed by GLiNER label) for finer control.
            _label_thresholds = settings.get("ner_label_thresholds", {})
            if isinstance(_label_thresholds, dict):
                self.ner_label_thresholds = {
                    str(k): float(v) for k, v in _label_thresholds.items()
                }

            if self.verbose:
                self.logger.debug(f"NER threshold: {self.ner_threshold}")
                if self.ner_label_thresholds:
                    self.logger.debug(
                        f"NER per-label thresholds: {self.ner_label_thresholds}"
                    )
                self.logger.debug(f"NER labels: {self.ner_labels}")

            # Warm-up: First call to initialize model (reduces latency on first real use)
            if self.ner_model and self.ner_labels:
                try:
                    dummy_text = "This is a test sentence for model warm-up."
                    # Use first label for warm-up to minimize overhead
                    warmup_labels = self.ner_labels[:1] if self.ner_labels else []
                    if warmup_labels:
                        self.ner_model.predict_entities(
                            dummy_text, warmup_labels, threshold=self.ner_threshold
                        )
                        if self.verbose:
                            self.logger.debug("NER model warmed up")
                except Exception as e:
                    # Warm-up failure is not critical, but users should know
                    self.logger.warning(
                        self._("NER warm-up failed (non-critical): {}").format(e)
                    )

        except FileNotFoundError as e:
            error_msg = (
                self._("NER model not found. Please download it first:\n")
                + f"  hf download {constants.NER_MODEL_NAME}\n"
                + self._("Original error: {}").format(str(e))
            )
            self.logger.error(error_msg)
            raise RuntimeError(error_msg) from e
        except ImportError as e:
            error_msg = (
                self._("GLiNER library not installed. Install with:\n")
                + "  pip install gliner\n"
                + self._("Original error: {}").format(str(e))
            )
            self.logger.error(error_msg)
            raise RuntimeError(error_msg) from e
        except json.JSONDecodeError as e:
            error_msg = self._("Failed to parse configuration file: {}").format(
                "config_types.json"
            ) + f"\n{self._('Original error: {}')}".format(str(e))
            self.logger.error(error_msg)
            raise RuntimeError(error_msg) from e
        except Exception as e:
            error_msg = self._("Failed to load NER model: {}").format(str(e))
            self.logger.error(error_msg, exc_info=True)
            raise RuntimeError(error_msg) from e


def load_extended_config(config_file: str = constants.CONFIG_FILE) -> dict:
    """Load extended configuration from JSON file.

    Args:
        config_file: Path to configuration file

    Returns:
        Dictionary with configuration
    """
    try:
        if config_file == constants.CONFIG_FILE:
            config = load_config_types()
        else:
            with open(config_file) as f:
                config = json.load(f)

        # Set defaults for extended settings if not present
        if "settings" not in config:
            config["settings"] = {}

        settings = config["settings"]

        # Set defaults
        defaults = {
            "ner_threshold": constants.NER_THRESHOLD,
            "min_pdf_text_length": constants.MIN_PDF_TEXT_LENGTH,
            "max_file_size_mb": 500.0,
            "max_processing_time_seconds": 300,
            "supported_extensions": [".pdf", ".docx", ".html", ".txt"],
            "logging": {"level": "INFO", "format": "detailed"},
        }

        for key, value in defaults.items():
            if key not in settings:
                settings[key] = value

        return config
    except (FileNotFoundError, json.JSONDecodeError) as e:
        raise ValueError(f"Failed to load configuration: {e}")
