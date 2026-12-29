"""Public REST options and server-only policy, without a FastAPI dependency."""

from __future__ import annotations

import os
from typing import Any

from pbd_toolkit.core.profiles import get_profile
from pbd_toolkit.core.scan_options import EngineName, ScanOptions

# An explicit allowlist keeps future engines and local options opt-in.
DEFAULT_API_ENGINE = EngineName.REGEX
API_ENGINES = frozenset(
    {
        EngineName.REGEX,
        EngineName.GLINER,
        EngineName.SPACY,
        EngineName.OLLAMA,
        EngineName.OPENAI,
        EngineName.PYDANTIC_AI,
        EngineName.VECTOR,
    }
)
API_SETTINGS = frozenset(
    {
        "image_privacy",
        "image_ocr",
        "image_faces",
        "image_raw_size",
        "deduplicate",
        "incremental",
        "text_chunk_size",
        "min_confidence",
        "context_chars",
    }
)
# Built-in profiles may set thresholds, never filesystem paths, credentials,
# output destinations or post-scan actions.
_PROFILE_SETTINGS = (
    API_SETTINGS
    | {"min_severity", "fail_on_severity", "text_chunk_overlap"}
    | {engine.option for engine in API_ENGINES}
)


def resolve_api_options(
    path: str,
    engines: list[str] | None = None,
    profile: str | None = None,
    **settings: Any,
) -> ScanOptions:
    """Map REST inputs onto shared options without exposing CLI-only capabilities."""
    if settings.keys() - API_SETTINGS:
        raise ValueError("Unsupported API scan option")
    preset = get_profile(profile) if profile else {}
    inputs: dict[str, Any] = {
        "path": path,
        "profile": profile,
        "format": "json",
        "openai_api_key": os.environ.get("OPENAI_API_KEY"),
        **{key: value for key, value in settings.items() if value is not None},
    }
    # An explicit list is exhaustive. In particular a preset must never add
    # a remote engine to an explicit local-only request.
    if engines is not None:
        selected = set(engines or [DEFAULT_API_ENGINE])
        if selected - API_ENGINES:
            raise ValueError("Unknown API scan engine")
        inputs.update({engine.option: engine in selected for engine in API_ENGINES})
    return ScanOptions.resolve(
        {DEFAULT_API_ENGINE.option: True},
        {k: v for k, v in preset.items() if k in _PROFILE_SETTINGS},
        inputs,
    )
