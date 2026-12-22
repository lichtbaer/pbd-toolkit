"""Tests for detection engines."""

from unittest.mock import Mock, patch

import pytest

from pbd_toolkit.core.config import Config
from pbd_toolkit.core.engines import EngineRegistry
from pbd_toolkit.core.engines.gliner_engine import GLiNEREngine
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.core.exceptions import EngineError


class TestEngineRegistry:
    """Tests for EngineRegistry."""

    def test_register_engine(self):
        """Test engine registration.

        Uses ``isolated()`` so the fake "test" engine doesn't leak into the
        global registry for every test that runs afterwards in this process.
        """

        class TestEngine:
            name = "test"
            enabled = True

            def detect(self, text, labels=None):
                return []

            def is_available(self):
                return True

        with EngineRegistry.isolated():
            EngineRegistry.register("test", TestEngine)
            assert EngineRegistry.is_registered("test")

        assert not EngineRegistry.is_registered("test")

    def test_isolated_restores_registry_on_exception(self):
        """isolated() must restore the previous table even if the block raises."""

        class TestEngine:
            name = "boom"
            enabled = True

            def detect(self, text, labels=None):
                return []

            def is_available(self):
                return True

        with pytest.raises(ValueError):
            with EngineRegistry.isolated():
                EngineRegistry.register("boom", TestEngine)
                assert EngineRegistry.is_registered("boom")
                raise ValueError("boom")

        assert not EngineRegistry.is_registered("boom")

    def test_isolated_does_not_affect_concurrent_lookups_after_exit(self):
        """Registrations inside isolated() are invisible once the block exits."""
        assert not EngineRegistry.is_registered("scoped-only")
        with EngineRegistry.isolated():

            class ScopedEngine:
                name = "scoped-only"
                enabled = True

                def detect(self, text, labels=None):
                    return []

                def is_available(self):
                    return True

            EngineRegistry.register("scoped-only", ScopedEngine)
            assert "scoped-only" in EngineRegistry.list_engines()

        assert "scoped-only" not in EngineRegistry.list_engines()

    def test_snapshot_is_independent_of_later_registrations(self):
        """A snapshot must not see engines registered after it was taken."""
        snapshot = EngineRegistry.snapshot()
        assert snapshot.is_registered("regex")

        with EngineRegistry.isolated():

            class LateEngine:
                name = "late"
                enabled = True

                def detect(self, text, labels=None):
                    return []

                def is_available(self):
                    return True

            EngineRegistry.register("late", LateEngine)
            assert EngineRegistry.is_registered("late")
            # The snapshot taken before this registration must be unaffected.
            assert not snapshot.is_registered("late")
            assert "late" not in snapshot.list_engines()

    def test_snapshot_get_engine_behaves_like_registry(self):
        """Snapshot.get_engine should construct engines the same way the registry does."""
        snapshot = EngineRegistry.snapshot()
        mock_config = Mock(spec=Config)
        mock_config.use_regex = True
        mock_config.regex_pattern = Mock()

        engine = snapshot.get_engine("regex", mock_config)
        assert engine is not None
        assert engine.name == "regex"
        assert snapshot.get_engine("nonexistent", mock_config) is None

    def test_construction_failure_returns_none_without_leaking(self):
        """An engine whose constructor raises should not propagate the exception."""

        class BrokenEngine:
            name = "broken"
            enabled = True

            def __init__(self, config):
                raise ImportError("optional dependency missing")

            def detect(self, text, labels=None):
                return []

            def is_available(self):
                return True

        with EngineRegistry.isolated():
            EngineRegistry.register("broken", BrokenEngine)
            mock_config = Mock()
            mock_config.verbose = False
            engine = EngineRegistry.get_engine("broken", mock_config)
            assert engine is None

    def test_get_engine(self):
        """Test getting engine instance."""
        mock_config = Mock(spec=Config)
        mock_config.use_regex = True
        mock_config.regex_pattern = Mock()

        engine = EngineRegistry.get_engine("regex", mock_config)
        assert engine is not None
        assert engine.name == "regex"

    def test_get_nonexistent_engine(self):
        """Test getting non-existent engine."""
        mock_config = Mock()
        engine = EngineRegistry.get_engine("nonexistent", mock_config)
        assert engine is None

    def test_list_engines(self):
        """Test listing registered engines."""
        engines = EngineRegistry.list_engines()
        assert "regex" in engines
        assert "gliner" in engines


class TestRegexEngine:
    """Tests for RegexEngine."""

    def test_regex_engine_initialization(self):
        """Test regex engine initialization."""
        mock_config = Mock(spec=Config)
        mock_config.use_regex = True
        mock_config.regex_pattern = Mock()
        mock_config.regex_pattern.finditer = Mock(return_value=[])

        engine = RegexEngine(mock_config)
        assert engine.name == "regex"
        assert engine.enabled is True

    def test_regex_engine_not_enabled(self):
        """Test regex engine when disabled."""
        mock_config = Mock(spec=Config)
        mock_config.use_regex = False
        mock_config.regex_pattern = None

        engine = RegexEngine(mock_config)
        assert engine.is_available() is False

    def test_regex_engine_detect(self):
        """Test regex engine detection."""
        mock_config = Mock(spec=Config)
        mock_config.use_regex = True
        mock_config.regex_pattern = Mock()

        # Mock regex match
        mock_match = Mock()
        mock_match.group.return_value = "test@example.com"
        mock_match.groups.return_value = (None, "test@example.com", None)
        mock_match.start.return_value = 0

        mock_config.regex_pattern.finditer = Mock(return_value=[mock_match])

        # Mock config_regex_sorted
        with patch(
            "pbd_toolkit.core.engines.regex_engine.config_regex_sorted",
            {1: {"label": "REGEX_EMAIL"}},
        ):
            engine = RegexEngine(mock_config)
            results = engine.detect("test@example.com")

            assert len(results) == 1
            assert results[0].text == "test@example.com"
            assert results[0].engine_name == "regex"
            assert results[0].entity_type == "REGEX_EMAIL"

    def test_regex_engine_validation(self):
        """Test regex engine with validation."""
        mock_config = Mock(spec=Config)
        mock_config.use_regex = True
        mock_config.regex_pattern = Mock()

        # Mock credit card match
        mock_match = Mock()
        mock_match.group.return_value = "4111111111111111"
        mock_match.start.return_value = 0
        mock_match.groups.return_value = (
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            "4111111111111111",
        )

        mock_config.regex_pattern.finditer = Mock(return_value=[mock_match])

        # Mock config with validation
        config_entry = {"label": "REGEX_CREDIT_CARD", "validation": "luhn"}

        with patch(
            "pbd_toolkit.core.engines.regex_engine.config_regex_sorted",
            {11: config_entry},
        ):
            with patch(
                "pbd_toolkit.core.engines.regex_engine.CreditCardValidator"
            ) as mock_validator:
                mock_validator.validate.return_value = (True, "visa")

                engine = RegexEngine(mock_config)
                engine.detect("4111111111111111")

                # Should validate and include if valid
                mock_validator.validate.assert_called()


class TestGLiNEREngine:
    """Tests for GLiNEREngine."""

    def test_gliner_engine_initialization(self):
        """Test GLiNER engine initialization."""
        mock_config = Mock(spec=Config)
        mock_config.use_ner = True
        mock_config.ner_model = Mock()
        mock_config.ner_labels = ["Person's Name"]
        mock_config.ner_threshold = 0.5
        mock_config.logger = Mock()

        engine = GLiNEREngine(mock_config)
        assert engine.name == "gliner"
        assert engine.enabled is True

    def test_gliner_engine_not_enabled(self):
        """Test GLiNER engine when disabled."""
        mock_config = Mock(spec=Config)
        mock_config.use_ner = False
        mock_config.ner_model = None

        engine = GLiNEREngine(mock_config)
        assert engine.is_available() is False

    def test_gliner_engine_detect(self):
        """Test GLiNER engine detection."""
        mock_config = Mock(spec=Config)
        mock_config.use_ner = True
        mock_config.ner_model = Mock()
        mock_config.ner_labels = ["Person's Name"]
        mock_config.ner_threshold = 0.5
        mock_config.logger = Mock()

        # Mock GLiNER model response
        mock_config.ner_model.predict_entities.return_value = [
            {"text": "John Doe", "label": "Person's Name", "score": 0.95}
        ]

        # Mock config_ainer_sorted
        with patch(
            "pbd_toolkit.core.engines.gliner_engine.config_ainer_sorted",
            {"Person's Name": {"label": "NER_PERSON"}},
        ):
            engine = GLiNEREngine(mock_config)
            results = engine.detect("John Doe is here")

            assert len(results) == 1
            assert results[0].text == "John Doe"
            assert results[0].engine_name == "gliner"
            assert results[0].entity_type == "NER_PERSON"
            assert results[0].confidence == 0.95

    def test_gliner_engine_propagates_offset(self):
        """GLiNER's entity 'start' is propagated to DetectionResult.offset."""
        mock_config = Mock(spec=Config)
        mock_config.use_ner = True
        mock_config.ner_model = Mock()
        mock_config.ner_labels = ["Person's Name"]
        mock_config.ner_threshold = 0.5
        mock_config.logger = Mock()

        mock_config.ner_model.predict_entities.return_value = [
            {
                "text": "John Doe",
                "label": "Person's Name",
                "score": 0.95,
                "start": 5,
                "end": 13,
            }
        ]

        with patch(
            "pbd_toolkit.core.engines.gliner_engine.config_ainer_sorted",
            {"Person's Name": {"label": "NER_PERSON"}},
        ):
            engine = GLiNEREngine(mock_config)
            results = engine.detect("Hi   John Doe is here")

        assert len(results) == 1
        assert results[0].offset == 5

    def test_gliner_engine_offset_none_when_absent(self):
        """When the model omits 'start', offset stays None (robust fallback)."""
        mock_config = Mock(spec=Config)
        mock_config.use_ner = True
        mock_config.ner_model = Mock()
        mock_config.ner_labels = ["Person's Name"]
        mock_config.ner_threshold = 0.5
        mock_config.logger = Mock()

        mock_config.ner_model.predict_entities.return_value = [
            {"text": "John Doe", "label": "Person's Name", "score": 0.95}
        ]

        with patch(
            "pbd_toolkit.core.engines.gliner_engine.config_ainer_sorted",
            {"Person's Name": {"label": "NER_PERSON"}},
        ):
            engine = GLiNEREngine(mock_config)
            results = engine.detect("John Doe is here")

        assert len(results) == 1
        assert results[0].offset is None

    def test_gliner_per_label_threshold_filters(self):
        """A per-label threshold drops entities below it while keeping others."""
        mock_config = Mock(spec=Config)
        mock_config.use_ner = True
        mock_config.ner_model = Mock()
        mock_config.ner_labels = ["Person's Name", "Health Data"]
        mock_config.ner_threshold = 0.3
        # Person must clear 0.9; health keeps the global 0.3.
        mock_config.ner_label_thresholds = {"Person's Name": 0.9}
        mock_config.logger = Mock()

        mock_config.ner_model.predict_entities.return_value = [
            {"text": "Maybe Name", "label": "Person's Name", "score": 0.55},
            {"text": "Diabetes", "label": "Health Data", "score": 0.40},
        ]

        with patch(
            "pbd_toolkit.core.engines.gliner_engine.config_ainer_sorted",
            {
                "Person's Name": {"label": "NER_PERSON"},
                "Health Data": {"label": "NER_HEALTH"},
            },
        ):
            engine = GLiNEREngine(mock_config)
            results = engine.detect("text")

        # The model is queried at the lowest relevant threshold (0.3).
        _, kwargs = mock_config.ner_model.predict_entities.call_args
        assert kwargs["threshold"] == 0.3
        # Person 0.55 < 0.9 -> dropped; Health 0.40 >= 0.3 -> kept.
        types = {r.entity_type for r in results}
        assert types == {"NER_HEALTH"}

    def test_gliner_engine_error_handling(self):
        """Test GLiNER engine error handling."""
        mock_config = Mock(spec=Config)
        mock_config.use_ner = True
        mock_config.ner_model = Mock()
        mock_config.ner_labels = ["Person's Name"]
        mock_config.ner_threshold = 0.5
        mock_config.logger = Mock()

        # Mock error
        mock_config.ner_model.predict_entities.side_effect = Exception("Model error")

        engine = GLiNEREngine(mock_config)
        with pytest.raises(EngineError, match="Model error"):
            engine.detect("test")


class TestSpacyNEREngine:
    """Tests for SpacyNEREngine."""

    def test_spacy_engine_initialization(self):
        """Test spaCy engine initialization (runs whenever spaCy is importable).

        The model itself need not be downloaded: a missing model is handled by
        ``_load_model`` and leaves ``engine.model`` as ``None``.
        """
        pytest.importorskip("spacy")
        mock_config = Mock(spec=Config)
        mock_config.use_spacy_ner = True
        mock_config.spacy_model_name = "de_core_news_sm"
        mock_config.logger = Mock()

        from pbd_toolkit.core.engines.spacy_engine import SpacyNEREngine

        engine = SpacyNEREngine(mock_config)
        assert engine.name == "spacy-ner"

    def test_spacy_engine_not_installed(self):
        """Test spaCy engine when spaCy is not installed."""
        mock_config = Mock(spec=Config)
        mock_config.use_spacy_ner = True
        mock_config.spacy_model_name = "de_core_news_sm"
        mock_config.logger = Mock()

        real_import = __import__

        def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "spacy" or name.startswith("spacy."):
                raise ImportError("No module named 'spacy'")
            return real_import(name, globals, locals, fromlist, level)

        with patch("builtins.__import__", side_effect=fake_import):
            from pbd_toolkit.core.engines.spacy_engine import SpacyNEREngine

            engine = SpacyNEREngine(mock_config)
            assert engine.is_available() is False

        # Tests for old engines (OllamaEngine, OpenAICompatibleEngine) removed
        # These engines have been replaced by PydanticAIEngine
        # See tests for PydanticAIEngine instead
        results = engine.detect("test")

        assert len(results) == 0
        mock_config.logger.warning.assert_called()

    def test_spacy_engine_propagates_offset(self):
        """spaCy's ent.start_char is propagated to DetectionResult.offset."""
        from pbd_toolkit.core.engines.spacy_engine import SpacyNEREngine

        mock_config = Mock(spec=Config)
        # Keep _load_model a no-op by disabling, then inject a fake model.
        mock_config.use_spacy_ner = False
        mock_config.spacy_model_name = "de_core_news_sm"
        mock_config.logger = Mock()

        class _Ent:
            def __init__(self, text, label_, start_char, end_char):
                self.text = text
                self.label_ = label_
                self.label = 0
                self.start_char = start_char
                self.end_char = end_char

        class _Doc:
            ents = [_Ent("Anna Schmidt", "PER", 7, 19)]

        engine = SpacyNEREngine(mock_config)
        engine.enabled = True
        engine.model = Mock(return_value=_Doc())

        results = engine.detect("Hallo, Anna Schmidt!")

        assert len(results) == 1
        assert results[0].entity_type == "NER_PERSON"
        assert results[0].offset == 7
        assert results[0].metadata["start_char"] == 7
