"""System and health check endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from pbd_toolkit.api.models import EngineInfo, HealthResponse
from pbd_toolkit.core import constants
from pbd_toolkit.core.scan_options import EngineName

router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Health check endpoint."""
    return HealthResponse(status="ok", version=constants.VERSION)


@router.get("/system/engines", response_model=list[EngineInfo])
def available_engines() -> list[EngineInfo]:
    """List available detection engines and their install status."""
    engines: list[EngineInfo] = []

    # Regex is always available (built-in)
    engines.append(
        EngineInfo(
            name=EngineName.REGEX.value,
            available=True,
            description="Regular expression patterns",
        )
    )

    # GLiNER
    try:
        import gliner  # noqa: F401

        engines.append(
            EngineInfo(
                name=EngineName.GLINER.value,
                available=True,
                description="GLiNER NER model",
            )
        )
    except ImportError:
        engines.append(
            EngineInfo(
                name=EngineName.GLINER.value,
                available=False,
                description="GLiNER NER model (pip install gliner)",
            )
        )

    # spaCy
    try:
        import spacy  # noqa: F401

        engines.append(
            EngineInfo(
                name=EngineName.SPACY.value,
                available=True,
                description="spaCy NER models",
            )
        )
    except ImportError:
        engines.append(
            EngineInfo(
                name=EngineName.SPACY.value,
                available=False,
                description="spaCy NER models (pip install spacy)",
            )
        )

    # PydanticAI
    try:
        import pydantic_ai  # noqa: F401

        engines.append(
            EngineInfo(
                name=EngineName.PYDANTIC_AI.value,
                available=True,
                description="PydanticAI unified LLM engine",
            )
        )
    except ImportError:
        engines.append(
            EngineInfo(
                name=EngineName.PYDANTIC_AI.value,
                available=False,
                description="PydanticAI LLM engine (pip install pydantic-ai)",
            )
        )

    # Vector search
    try:
        import sentence_transformers  # noqa: F401

        engines.append(
            EngineInfo(
                name=EngineName.VECTOR.value,
                available=True,
                description="Semantic similarity via sentence-transformers",
            )
        )
    except ImportError:
        engines.append(
            EngineInfo(
                name=EngineName.VECTOR.value,
                available=False,
                description="Vector search (pip install sentence-transformers)",
            )
        )

    return engines


@router.get("/system/profiles")
def available_profiles() -> list[dict[str, str]]:
    """List available scan profiles."""
    try:
        from pbd_toolkit.core.profiles import list_profiles

        return list_profiles()
    except ImportError:
        return []
