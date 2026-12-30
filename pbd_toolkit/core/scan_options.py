"""Typed inputs shared by scan front ends, independent of Typer and FastAPI."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from enum import StrEnum
from typing import Any

from pbd_toolkit.core.constants import IMAGE_MAX_PIXELS
from pbd_toolkit.core.exceptions import InputError


def raw_dimensions(size: str) -> tuple[int, int]:
    """The layout of a headerless file must be explicit."""
    if not isinstance(size, str) or not re.fullmatch(
        r"[1-9][0-9]{0,4}[xX][1-9][0-9]{0,4}", size
    ):
        raise InputError("Expected image_raw_size in WIDTHxHEIGHT format")
    width, height = map(int, size.lower().split("x"))
    if width % 2 or height % 2 or width * height > IMAGE_MAX_PIXELS:
        raise InputError("RGGB requires even dimensions and at most 20 megapixels")
    return width, height


class EngineName(StrEnum):
    """Public names in detection order. Aliases share the same LLM backend."""

    REGEX = "regex"
    GLINER = "gliner"
    SPACY = "spacy"
    VECTOR = "vector"
    PYDANTIC_AI = "pydantic-ai"
    OLLAMA = "ollama"
    OPENAI = "openai"
    MULTIMODAL = "multimodal"

    @property
    def option(self) -> str:
        return _ENGINE_FLAGS[self]

    @property
    def registry_name(self) -> str:
        return _REGISTRY_NAMES.get(self, self.value)


_ENGINE_FLAGS = {
    EngineName.REGEX: "regex",
    EngineName.GLINER: "ner",
    EngineName.SPACY: "spacy_ner",
    EngineName.VECTOR: "vector_search",
    EngineName.PYDANTIC_AI: "pydantic_ai",
    EngineName.OLLAMA: "ollama",
    EngineName.OPENAI: "openai_compatible",
    EngineName.MULTIMODAL: "multimodal",
}
_REGISTRY_NAMES = {
    EngineName.SPACY: "spacy-ner",
    EngineName.VECTOR: "vector-search",
    EngineName.OLLAMA: EngineName.PYDANTIC_AI.value,
    EngineName.OPENAI: EngineName.PYDANTIC_AI.value,
    EngineName.MULTIMODAL: EngineName.PYDANTIC_AI.value,
}


@dataclass(frozen=True, kw_only=True)
class ScanOptions:
    """Resolved scan inputs. Runtime services and parser controls stay outside."""

    path: str | None = None
    regex: bool = False
    ner: bool = False
    spacy_ner: bool = False
    spacy_model: str = "de_core_news_lg"
    ollama: bool = False
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    openai_compatible: bool = False
    openai_api_base: str = "https://api.openai.com/v1"
    openai_api_key: str | None = field(default=None, repr=False)
    openai_model: str = "gpt-4o-mini"
    multimodal: bool = False
    multimodal_api_base: str | None = None
    multimodal_api_key: str | None = field(default=None, repr=False)
    multimodal_model: str = "gpt-4-vision-preview"
    multimodal_timeout: int = 60
    pydantic_ai: bool = False
    pydantic_ai_provider: str = "openai"
    pydantic_ai_model: str | None = None
    pydantic_ai_api_key: str | None = field(default=None, repr=False)
    pydantic_ai_base_url: str | None = None
    vector_search: bool = False
    vector_triage: bool = False
    vector_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    vector_threshold: float = 0.75
    vector_save_index: str | None = None
    vector_load_index: str | None = None
    vector_index_no_text: bool = False
    vector_custom_exemplars: str | None = None
    use_magic_detection: bool = False
    image_privacy: bool = False
    image_ocr: bool = False
    image_faces: bool = False
    image_raw_size: str | None = None
    magic_fallback: bool = True
    outname: str | None = None
    whitelist: str | None = None
    stop_count: int | None = None
    output_dir: str = "./output/"
    format: str | None = None
    summary_format: str = "human"
    mode: str = "balanced"
    jobs: int | None = None
    no_header: bool = False
    deduplicate: bool = False
    confidence_fusion: bool = False
    structured_validation: bool = True
    text_chunk_size: int = 0
    text_chunk_overlap: int = 200
    statistics_mode: bool = False
    statistics_strict: bool = False
    statistics_output: str | None = None
    min_confidence: float = 0.0
    context_chars: int = 0
    redact: bool = False
    redact_dir: str | None = None
    pseudonymize: bool = False
    pseudonymize_dir: str | None = None
    pseudonymize_key_file: str | None = None
    webhook_url: str | None = field(default=None, repr=False)
    incremental: bool = False
    cache_path: str | None = None
    verbose: bool = False
    quiet: bool = False
    analytics: bool = False
    analytics_db: str = ".pbd_analytics.db"
    min_severity: str | None = None
    fail_on_severity: str | None = None
    fail_on_incomplete: bool = False
    exclude: list[str] = field(default_factory=list)
    profile: str | None = None

    @property
    def engines(self) -> list[EngineName]:
        return [engine for engine in EngineName if getattr(self, engine.option)]

    @classmethod
    def resolve(cls, *layers: Mapping[str, Any]) -> ScanOptions:
        """Overlay only supplied values, in increasing order of precedence."""
        values: dict[str, Any] = {}
        for layer in layers:
            values.update(layer)
        # Keep the legacy config-file spelling for boolean switches.
        for name, value in values.items():
            if isinstance(value, str) and isinstance(getattr(cls, name, None), bool):
                if value.lower() in {"true", "false"}:
                    values[name] = value.lower() == "true"
        if "exclude" in values:
            values["exclude"] = list(values["exclude"] or ())
        if values.get("image_raw_size") is not None:
            raw_dimensions(values["image_raw_size"])
            values["image_privacy"] = True
        return cls(**values)

    @property
    def output_format(self) -> str:
        # Apply the fallback after merging to preserve an explicit --format csv.
        return self.format or "csv"

    @property
    def incremental_enabled(self) -> bool:
        """A saved vector index must contain even unchanged files."""
        return self.incremental and not self.vector_save_index

    def summary(self) -> dict[str, Any]:
        """Only report effective, non-sensitive settings to analytics."""
        summary: dict[str, Any] = {
            "engines": [engine.value for engine in self.engines],
            "profile": self.profile,
            "deduplicate": self.deduplicate or self.confidence_fusion,
            "incremental": self.incremental_enabled,
        }
        if self.image_privacy or self.image_ocr or self.image_faces:
            summary.update(
                image_privacy=True,
                image_ocr=self.image_ocr,
                image_faces=self.image_faces,
            )
        if self.image_raw_size:
            summary["image_raw_size"] = self.image_raw_size
        return summary


OPTION_NAMES = frozenset(f.name for f in fields(ScanOptions))
