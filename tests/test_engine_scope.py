"""Engine construction must receive only the immutable detection settings."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from pbd_toolkit.core.config import Config, EngineConfig
from pbd_toolkit.core.engines.gliner_engine import GLiNEREngine
from pbd_toolkit.core.engines.pydantic_ai_engine import PydanticAIEngine
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.core.engines.registry import EngineRegistry, EngineRegistryLike
from pbd_toolkit.core.engines.spacy_engine import SpacyNEREngine
from pbd_toolkit.core.engines.vector_engine import VectorEngine
from pbd_toolkit.core.matches import PiiMatchContainer
from pbd_toolkit.core.processor import TextProcessor


def test_processor_scopes_settings_before_calling_an_injected_registry():
    config = Config(path="/private", outname="findings.csv", use_regex=True)
    registry = Mock(spec=EngineRegistryLike)
    registry.get_engine.return_value = None
    processor = TextProcessor(config, PiiMatchContainer(), engine_registry=registry)
    registry.get_engine.assert_called_once_with("regex", config.engine)
    settings = registry.get_engine.call_args.args[1]
    assert isinstance(settings, EngineConfig)
    for name in ("path", "outname", "csv_writer", "ner_stats", "scan", "output"):
        assert not hasattr(settings, name)

    # Legacy clients can still change flags after constructing the processor.
    config.use_regex = False
    config.use_ollama = True
    config.use_openai_compatible = True
    registry.reset_mock()
    processor.process_text("hello", "example.txt")
    registry.get_engine.assert_called_once_with("pydantic-ai", config.engine)
    assert settings.use_regex and not settings.use_ollama


def test_registry_and_snapshot_narrow_legacy_config_for_third_party_engines():
    config = Config(use_regex=True)
    factory = Mock()
    factory.return_value.is_available.return_value = True
    with EngineRegistry.isolated() as registry:
        registry.register("external", factory)
        for source in (registry, registry.snapshot()):
            factory.reset_mock()
            assert source.get_engine("external", config) is factory.return_value
            factory.assert_called_once_with(config.engine)


@pytest.mark.parametrize(
    "factory",
    [RegexEngine, GLiNEREngine, SpacyNEREngine, PydanticAIEngine, VectorEngine],
)
def test_builtin_engines_retain_only_engine_settings(factory):
    config = Config(path="/private", outname="findings.csv")
    settings = config.engine
    assert factory(config).config == settings
    assert factory(settings).config is settings


def test_legacy_namespace_cannot_pass_unrelated_fields_to_an_engine():
    config = SimpleNamespace(use_regex=True, path="/private", csv_writer=Mock())
    engine = RegexEngine(config)
    assert engine.config == EngineConfig(use_regex=True)
    assert not hasattr(engine.config, "path")
    assert not hasattr(engine.config, "csv_writer")


def test_gliner_keeps_the_snapshot_and_honours_frozen_label_thresholds():
    model = Mock()
    model.predict_entities.return_value = [
        {"text": "Ada", "label": "person", "score": 0.6}
    ]
    config = Config(
        use_ner=True,
        ner_model=model,
        ner_labels=["person"],
        ner_threshold=0.8,
        ner_label_thresholds={"person": 0.5},
    )
    engine = GLiNEREngine(config)
    assert isinstance(engine.config, EngineConfig)
    config.ner_labels.clear()
    config.ner_label_thresholds.clear()

    assert [r.text for r in engine.detect("Ada")] == ["Ada"]
    model.predict_entities.assert_called_once_with("Ada", ["person"], threshold=0.5)


def test_llm_honours_frozen_concurrency_limits_and_label_descriptions():
    config = Config(
        use_ollama=True,
        ollama_labels=[{"term": "name", "description": "full name"}],
        engine_concurrency_limits={"pydantic-ai": 3},
    )
    with patch(
        "pbd_toolkit.core.engines.pydantic_ai_engine.threading.BoundedSemaphore"
    ) as semaphore:
        engine = PydanticAIEngine(config.engine)
    semaphore.assert_called_once_with(value=3)
    assert "- name: full name" in engine._create_prompt("Ada", None)
