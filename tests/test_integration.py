"""Integration tests for the PII toolkit."""

import pytest

from pbd_toolkit.core.matches import PiiMatchContainer

pytestmark = pytest.mark.integration


class TestIntegration:
    """Integration tests."""

    def test_whitelist_filtering(self, sample_text_file, monkeypatch):
        """Test that whitelist correctly filters matches."""
        container = PiiMatchContainer()
        container.whitelist = ["test@example.com"]

        # Mock csvwriter
        written_rows = []

        class MockCsvWriter:
            def writerow(self, row):
                written_rows.append(row)

        mock_csv_writer = MockCsvWriter()
        container.set_csv_writer(mock_csv_writer)
        container.set_output_format("csv")

        # Compile whitelist pattern
        container._compile_whitelist_pattern()

        # Test that whitelisted text is filtered
        assert container._whitelist_pattern is not None
        assert container._whitelist_pattern.search("test@example.com")
        assert not container._whitelist_pattern.search("other@example.com")

    def test_file_processor_integration(self, sample_html_file):
        """Test integration of file processor with text extraction."""
        from pbd_toolkit.file_processors import HtmlProcessor

        processor = HtmlProcessor()
        text = processor.extract_text(sample_html_file)

        # Verify text was extracted correctly
        assert len(text) > 0
        assert "user@example.com" in text
        # HTML tags should be removed
        assert "<" not in text and ">" not in text
