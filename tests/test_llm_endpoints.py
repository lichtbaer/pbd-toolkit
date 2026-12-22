"""Scanned content must only reach endpoints the user selected."""

import argparse
import importlib.util
import logging

import pytest

from pbd_toolkit.core.config import Config
from pbd_toolkit.core.engines.pydantic_ai_engine import (
    _PYDANTIC_AI_AVAILABLE,
    PydanticAIEngine,
)
from pbd_toolkit.core.exceptions import ConfigurationError
from pbd_toolkit.core.llm_endpoints import (
    DEFAULT_OPENAI_API_BASE,
    multimodal_base_url,
    remote_destinations,
    text_base_url,
)

LOCAL = "http://localhost:8000/v1"
OLLAMA = {"use_pydantic_ai": True, "pydantic_ai_provider": "ollama"}


@pytest.mark.parametrize(
    "options",
    [
        {},
        OLLAMA,
        {"use_ollama": True},
        {"use_pydantic_ai": True, "pydantic_ai_provider": "anthropic"},
        {**OLLAMA, "pydantic_ai_base_url": LOCAL},
        {"openai_api_base": DEFAULT_OPENAI_API_BASE + "/"},
    ],
)
def test_images_have_no_implicit_cloud_endpoint(make_config, options):
    assert multimodal_base_url(make_config(use_multimodal=True, **options)) is None


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({**OLLAMA, "multimodal_api_base": LOCAL}, LOCAL),
        ({**OLLAMA, "openai_api_base": LOCAL}, LOCAL),
        # An explicitly chosen cloud endpoint is respected.
        (
            {**OLLAMA, "multimodal_api_base": DEFAULT_OPENAI_API_BASE},
            DEFAULT_OPENAI_API_BASE,
        ),
        # Text already goes to OpenAI, so images may follow.
        ({"use_pydantic_ai": True}, DEFAULT_OPENAI_API_BASE),
        ({"use_openai_compatible": True}, DEFAULT_OPENAI_API_BASE),
        # A local server behind the OpenAI provider also receives the images.
        ({"use_pydantic_ai": True, "pydantic_ai_base_url": LOCAL}, LOCAL),
    ],
)
def test_images_go_to_the_selected_endpoint(make_config, options, expected):
    config = make_config(use_multimodal=True, **options)
    assert multimodal_base_url(config) == expected


def test_multimodal_does_not_redirect_ollama_text(make_config):
    """--multimodal used to switch the text provider from Ollama to OpenAI."""
    engine = PydanticAIEngine(
        make_config(
            use_multimodal=True,
            multimodal_api_base=DEFAULT_OPENAI_API_BASE,
            pydantic_ai_model="llama3.2",
            **OLLAMA,
        )
    )
    assert engine.provider == "ollama"
    assert engine.base_url == "http://localhost:11434"
    assert engine.api_key is None


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({**OLLAMA, "pydantic_ai_base_url": "http://gpu:11434"}, "http://gpu:11434"),
        # The engine appends "/v1", so a given suffix must not be doubled.
        (
            {**OLLAMA, "pydantic_ai_base_url": "http://gpu:11434/v1/"},
            "http://gpu:11434",
        ),
        (OLLAMA, "http://localhost:11434"),
        ({"use_ollama": True, "ollama_base_url": "http://x:1"}, "http://x:1"),
    ],
)
def test_ollama_provider_honours_the_base_url(make_config, options, expected):
    assert text_base_url(make_config(**options)) == expected


def test_multimodal_does_not_redirect_openai_compatible_text(make_config):
    engine = PydanticAIEngine(
        make_config(
            use_openai_compatible=True,
            openai_api_base=LOCAL,
            openai_model="local-text",
            use_multimodal=True,
            multimodal_api_base=DEFAULT_OPENAI_API_BASE,
            multimodal_api_key="image-key",
            openai_api_key="text-key",
        )
    )
    assert (engine.base_url, engine.model, engine.api_key) == (
        LOCAL,
        "local-text",
        "text-key",
    )
    assert engine.multimodal_base_url == DEFAULT_OPENAI_API_BASE


def test_engine_refuses_to_guess_an_endpoint(make_config, tmp_path, monkeypatch):
    """Also holds for a Config that was not built through ``from_args``."""
    import requests

    def no_network(*args, **kwargs):
        raise AssertionError("no request may be sent")

    monkeypatch.setattr(requests, "post", no_network)
    image = tmp_path / "a.png"
    image.write_bytes(b"x")
    engine = PydanticAIEngine(make_config(use_multimodal=True))

    assert text_base_url(engine.config) is None
    with pytest.raises(ConfigurationError):
        engine.detect("", image_path=str(image))
    with pytest.raises(ConfigurationError):
        engine._get_agent()


@pytest.mark.skipif(
    importlib.util.find_spec("pydantic_ai") is None, reason="llm extra not installed"
)
def test_installed_pydantic_ai_is_usable():
    """The engine hides import errors, so a broken locked version went unnoticed."""
    assert _PYDANTIC_AI_AVAILABLE


def _args(**options) -> argparse.Namespace:
    return argparse.Namespace(
        path=".",
        regex=True,
        ner=False,
        verbose=False,
        outname=None,
        whitelist=None,
        stop_count=None,
        **options,
    )


def _from_args(args: argparse.Namespace) -> Config:
    return Config.from_args(
        args=args,
        logger=logging.getLogger("tests.llm_endpoints"),
        csv_writer=None,
        csv_file_handle=None,
        translate_func=lambda s: s,
    )


def test_from_args_rejects_multimodal_without_endpoint():
    with pytest.raises(ConfigurationError, match="--multimodal-api-base"):
        _from_args(
            _args(multimodal=True, pydantic_ai=True, pydantic_ai_provider="ollama")
        )


def test_from_args_accepts_an_explicit_endpoint():
    config = _from_args(_args(multimodal=True, multimodal_api_base=LOCAL))
    assert config.multimodal_api_base == LOCAL


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({"use_regex": True}, []),
        (OLLAMA, []),
        ({"use_ollama": True, "ollama_base_url": "http://127.0.0.1:11434"}, []),
        ({"use_ollama": True, "ollama_base_url": "gpu:11434"}, [("text", "gpu")]),
        ({"use_pydantic_ai": True}, [("text", "api.openai.com")]),
        (
            {"use_pydantic_ai": True, "pydantic_ai_provider": "anthropic"},
            [("text", "api.anthropic.com")],
        ),
        (
            {
                **OLLAMA,
                "use_multimodal": True,
                "multimodal_api_base": "https://user:secret@vision.example/v1",
            },
            [("images", "vision.example")],
        ),
    ],
)
def test_remote_destinations(make_config, options, expected):
    assert remote_destinations(make_config(**options)) == expected
