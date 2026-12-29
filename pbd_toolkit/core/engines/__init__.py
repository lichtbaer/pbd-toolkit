"""Detection engines for PII analysis."""

from pbd_toolkit.core.engines.base import DetectionEngine, DetectionResult
from pbd_toolkit.core.engines.gliner_engine import GLiNEREngine

# Import engines to register them
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.core.engines.registry import EngineRegistry
from pbd_toolkit.core.scan_options import EngineName

# Register built-in engines
EngineRegistry.register(EngineName.REGEX, RegexEngine)
EngineRegistry.register(EngineName.GLINER, GLiNEREngine)

# Optional engines (will be registered if dependencies are available)
try:
    from pbd_toolkit.core.engines.spacy_engine import SpacyNEREngine

    EngineRegistry.register(EngineName.SPACY, SpacyNEREngine)
except ImportError:
    pass

# PydanticAI unified engine (replaces ollama, openai-compatible, multimodal)
try:
    from pbd_toolkit.core.engines.pydantic_ai_engine import PydanticAIEngine

    EngineRegistry.register(EngineName.PYDANTIC_AI, PydanticAIEngine)
except ImportError:
    pass

# Vector-search engine (requires sentence-transformers)
try:
    from pbd_toolkit.core.engines.vector_engine import VectorEngine

    EngineRegistry.register(EngineName.VECTOR, VectorEngine)
except ImportError:
    pass

__all__ = [
    "DetectionEngine",
    "DetectionResult",
    "EngineRegistry",
    "RegexEngine",
    "GLiNEREngine",
    "PydanticAIEngine",
    "VectorEngine",
]
