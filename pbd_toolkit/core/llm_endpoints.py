"""Resolution of the network endpoints that receive scanned content.

This is the single place that decides *where* text and images are sent, so that
one rule holds everywhere: scanned content only reaches a cloud API the user
selected. In particular, a local text provider (Ollama) never implies a cloud
endpoint for images, and enabling image detection never redirects text.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Callable
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from pbd_toolkit.core.exceptions import ConfigurationError

if TYPE_CHECKING:
    from pbd_toolkit.core.config import EngineConfig

DEFAULT_OPENAI_API_BASE = "https://api.openai.com/v1"
_DEFAULT_ANTHROPIC_API_BASE = "https://api.anthropic.com"


def _flag(config: EngineConfig, name: str) -> bool:
    return bool(getattr(config, name, False))


def text_llm_selected(config: EngineConfig) -> bool:
    """Return True if an LLM engine was selected for text, not just for images."""
    return (
        _flag(config, "use_ollama")
        or _flag(config, "use_pydantic_ai")
        or _flag(config, "use_openai_compatible")
    )


def text_provider(config: EngineConfig) -> str:
    """Return the provider used for text (``ollama``, ``openai``, ``anthropic``)."""
    if _flag(config, "use_ollama"):
        return "ollama"
    if _flag(config, "use_pydantic_ai"):
        return getattr(config, "pydantic_ai_provider", None) or "openai"
    return "openai"


def text_base_url(config: EngineConfig) -> str | None:
    """Return the base URL for text, or None if the provider default applies.

    With ``--multimodal`` as the only LLM option, text uses the image endpoint;
    None then means that no endpoint was configured.
    """
    provider = text_provider(config)
    if provider == "ollama":
        # --ollama-url belongs to the legacy --ollama flag.
        base = getattr(config, "pydantic_ai_base_url", None)
        if base and not _flag(config, "use_ollama"):
            # The engine appends "/v1" itself.
            return str(base).rstrip("/").removesuffix("/v1")
        return getattr(config, "ollama_base_url", "http://localhost:11434")
    if not text_llm_selected(config) and _flag(config, "use_multimodal"):
        return multimodal_base_url(config)
    if provider == "openai":
        if _flag(config, "use_pydantic_ai"):
            base = getattr(config, "pydantic_ai_base_url", None)
            if base:
                return str(base)
        return getattr(config, "openai_api_base", None) or DEFAULT_OPENAI_API_BASE
    return getattr(config, "pydantic_ai_base_url", None)


def multimodal_base_url(config: EngineConfig) -> str | None:
    """Return the endpoint for images, or None if the user did not choose one.

    Order: ``--multimodal-api-base``, a non-default ``--openai-api-base``, then the
    endpoint of an OpenAI text provider. The OpenAI cloud default is only used in
    that last case, where text already goes to the same place.
    """
    base = getattr(config, "multimodal_api_base", None)
    if base:
        return str(base)

    base = getattr(config, "openai_api_base", None)
    if base and str(base).rstrip("/") != DEFAULT_OPENAI_API_BASE:
        return str(base)

    if text_llm_selected(config) and text_provider(config) == "openai":
        return text_base_url(config)
    return None


def require_multimodal_base_url(
    config: EngineConfig, *, translate_func: Callable[[str], str] = str
) -> str:
    """Return the endpoint for images.

    Raises:
        ConfigurationError: If no endpoint was chosen.
    """
    base = multimodal_base_url(config)
    if base is None:
        raise ConfigurationError(
            translate_func(
                "--multimodal needs an explicit endpoint, because images are sent to it. "
                "Set --multimodal-api-base, e.g. http://localhost:8000/v1 for a local "
                "server or {} for the OpenAI cloud."
            ).format(DEFAULT_OPENAI_API_BASE)
        )
    return base


def _remote_host(url: str) -> str | None:
    """Return the host of *url*, or None if it is this machine."""
    host = urlsplit(url if "://" in url else f"//{url}").hostname
    if not host or host == "localhost":
        return None
    try:
        return None if ipaddress.ip_address(host).is_loopback else host
    except ValueError:
        return host


def remote_destinations(config: EngineConfig) -> list[tuple[str, str]]:
    """List ``(content, host)`` for every other machine that receives scanned data."""
    targets: list[tuple[str, str | None]] = []
    if text_llm_selected(config) or _flag(config, "use_multimodal"):
        url = text_base_url(config)
        if url is None and text_provider(config) == "anthropic":
            url = _DEFAULT_ANTHROPIC_API_BASE
        targets.append(("text", url))
    if _flag(config, "use_multimodal"):
        targets.append(("images", multimodal_base_url(config)))

    result = []
    for content, url in targets:
        host = _remote_host(str(url)) if url else None
        if host:
            result.append((content, host))
    return result
