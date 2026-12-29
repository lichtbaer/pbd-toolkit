"""Integration tests for multiple engines working together."""

import re
from unittest.mock import Mock, patch

import pytest

from pbd_toolkit.core.config import Config, NerStats
from pbd_toolkit.core.matches import PiiMatchContainer
from pbd_toolkit.core.processor import TextProcessor

pytestmark = pytest.mark.integration


class TestMultipleEnginesIntegration:
    """Integration tests for multiple engines."""

    def test_regex_and_gliner_together(self):
        """Test regex and GLiNER engines working together."""
        mock_config = Mock(spec=Config)
        mock_config.use_regex = True
        mock_config.use_ner = True
        mock_config.regex_pattern = re.compile(r"(other)|(test@example\.com)")
        mock_config.ner_model = Mock()
        mock_config.ner_labels = ["Person's Name"]
        mock_config.ner_threshold = 0.5
        mock_config.ner_stats = NerStats()
        mock_config.verbose = False
        mock_config.logger = Mock()
        mock_config.text_chunk_size = 0
        mock_config.text_chunk_overlap = 200
        mock_config.context_chars = 0

        # Mock GLiNER match
        mock_config.ner_model.predict_entities.return_value = [
            {"text": "John Doe", "label": "Person's Name", "score": 0.95}
        ]

        pmc = PiiMatchContainer()
        processor = TextProcessor(mock_config, pmc)

        # Process text with both engines
        with patch(
            "pbd_toolkit.core.engines.regex_engine.config_regex_sorted",
            {1: {"label": "REGEX_EMAIL"}},
        ):
            with patch(
                "pbd_toolkit.core.engines.gliner_engine.config_ainer_sorted",
                {"Person's Name": {"label": "NER_PERSON"}},
            ):
                processor.process_text("John Doe test@example.com", "/test/file.txt")

        # Both engines should have run
        assert len(processor.engines) >= 2

    def test_engine_results_aggregated(self):
        """Test that results from multiple engines are aggregated."""
        mock_config = Mock(spec=Config)
        mock_config.use_regex = True
        mock_config.use_ner = True
        mock_config.regex_pattern = re.compile(r"(other)|(test@example\.com)")
        mock_config.ner_model = Mock()
        mock_config.ner_labels = ["Person's Name"]
        mock_config.ner_threshold = 0.5
        mock_config.ner_stats = NerStats()
        mock_config.verbose = False
        mock_config.logger = Mock()
        mock_config.text_chunk_size = 0
        mock_config.text_chunk_overlap = 200
        mock_config.context_chars = 0

        # Mock GLiNER match
        mock_config.ner_model.predict_entities.return_value = [
            {"text": "John Doe", "label": "Person's Name", "score": 0.95}
        ]

        pmc = PiiMatchContainer()
        processor = TextProcessor(mock_config, pmc)

        # Process text
        with patch(
            "pbd_toolkit.core.engines.regex_engine.config_regex_sorted",
            {1: {"label": "REGEX_EMAIL"}},
        ):
            with patch(
                "pbd_toolkit.core.engines.gliner_engine.config_ainer_sorted",
                {"Person's Name": {"label": "NER_PERSON"}},
            ):
                processor.process_text("John Doe test@example.com", "/test/file.txt")

        assert {m.engine for m in pmc.pii_matches} == {"regex", "gliner"}

    def test_engine_failure_doesnt_stop_others(self):
        """Test that one engine failure doesn't stop others."""
        mock_config = Mock(spec=Config)
        mock_config.use_regex = True
        mock_config.use_ner = True
        mock_config.regex_pattern = re.compile(r"(other)|(test@example\.com)")
        mock_config.ner_model = Mock()
        mock_config.ner_labels = ["Person's Name"]
        mock_config.ner_threshold = 0.5
        mock_config.ner_stats = NerStats()
        mock_config.verbose = False
        mock_config.logger = Mock()
        mock_config.text_chunk_size = 0
        mock_config.text_chunk_overlap = 200
        mock_config.context_chars = 0

        # Mock GLiNER error (fails)
        mock_config.ner_model.predict_entities.side_effect = RuntimeError("GPU error")

        pmc = PiiMatchContainer()
        processor = TextProcessor(mock_config, pmc)

        # Process text - regex should still work
        with patch(
            "pbd_toolkit.core.engines.regex_engine.config_regex_sorted",
            {1: {"label": "REGEX_EMAIL"}},
        ):
            processor.process_text("test@example.com", "/test/file.txt")

        assert [m.text for m in pmc.pii_matches] == ["test@example.com"]
