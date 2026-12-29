"""Tests for application context."""

from dataclasses import FrozenInstanceError
from unittest.mock import Mock

import pytest

from pbd_toolkit.core.context import ApplicationContext, ReportingContext
from pbd_toolkit.core.matches import PiiMatchContainer
from pbd_toolkit.core.statistics import Statistics
from pbd_toolkit.core.writers import CsvWriter


@pytest.fixture
def csv_writer(tmp_path):
    writer = CsvWriter(str(tmp_path / "out.csv"))
    yield writer
    writer.finalize()


class TestApplicationContext:
    """Tests for ApplicationContext class."""

    def test_reporting_context_snapshots_only_public_scan_settings(self, make_config):
        config = make_config(
            path="/data",
            use_openai_compatible=True,
            openai_api_key="not-a-real-key",
            min_severity="HIGH",
        )
        app = ApplicationContext(
            config=config,
            logger=config.logger,
            statistics=Statistics(),
            match_container=PiiMatchContainer(),
            translate_func=lambda text: f"translated {text}",
        )
        report = app.for_reporting()
        assert isinstance(report, ReportingContext)
        assert not hasattr(report, "config")
        assert not hasattr(report, "engine")
        assert "not-a-real-key" not in repr(report)
        assert report.statistics is app.statistics
        assert report.coverage is app.coverage
        assert report._ is app.translate_func
        assert report._("Title") == "translated Title"

        config.path = "/another"
        config.use_openai_compatible = False
        config.min_severity = "LOW"
        assert report.scan_path == "/data"
        assert report.methods["openai_compatible"] is True
        assert report.output.min_severity == "HIGH"
        with pytest.raises(FrozenInstanceError):
            report.scan_path = "/other"
        with pytest.raises(TypeError):
            report.methods["ner"] = True

    def test_context_initialization(self, mock_config):
        """Test ApplicationContext can be initialized."""
        logger = Mock()
        statistics = Statistics()
        match_container = PiiMatchContainer()

        context = ApplicationContext(
            config=mock_config,
            logger=logger,
            statistics=statistics,
            match_container=match_container,
        )

        assert context.config == mock_config
        assert context.logger == logger
        assert context.statistics == statistics
        assert context.match_container == match_container
        assert context.output_format == "csv"
        assert context.output_file_path is None

    def test_from_cli_args(self, mock_config):
        """Test creating context from CLI arguments."""
        from argparse import Namespace

        args = Namespace(format="json")
        logger = Mock()
        statistics = Statistics()
        match_container = PiiMatchContainer()

        def translate_func(x):
            return x

        context = ApplicationContext.from_cli_args(
            args=args,
            config=mock_config,
            logger=logger,
            statistics=statistics,
            match_container=match_container,
            translate_func=translate_func,
        )

        assert context.config == mock_config
        assert context.logger == logger
        assert context.statistics == statistics
        assert context.match_container == match_container
        assert context.output_format == "json"
        assert context.translate_func == translate_func

    def test_translate_method(self, mock_config):
        """Test translation method."""
        logger = Mock()
        statistics = Statistics()
        match_container = PiiMatchContainer()

        def translate(text):
            return f"translated_{text}"

        context = ApplicationContext(
            config=mock_config,
            logger=logger,
            statistics=statistics,
            match_container=match_container,
            translate_func=translate,
        )

        assert context._("test") == "translated_test"

    def test_from_cli_args_with_csv_writer(self, mock_config, csv_writer):
        """Test from_cli_args with CsvWriter sets csv_writer and csv_file_handle."""
        from argparse import Namespace

        args = Namespace(format="csv")
        logger = Mock()
        statistics = Statistics()
        match_container = PiiMatchContainer()

        context = ApplicationContext.from_cli_args(
            args=args,
            config=mock_config,
            logger=logger,
            statistics=statistics,
            match_container=match_container,
            output_writer=csv_writer,
        )

        assert context.output_format == "csv"
        assert context.csv_writer is not None
        assert context.csv_file_handle is not None

    def test_from_cli_args_translate_func_default(self, mock_config):
        """Test from_cli_args uses identity when translate_func is None."""
        from argparse import Namespace

        args = Namespace(format="csv")
        context = ApplicationContext.from_cli_args(
            args=args,
            config=mock_config,
            logger=Mock(),
            statistics=Statistics(),
            match_container=PiiMatchContainer(),
            translate_func=None,
        )
        assert context._("hello") == "hello"

    def test_context_with_output_writer(self, mock_config, csv_writer):
        """Test context with output writer."""
        logger = Mock()
        statistics = Statistics()
        match_container = PiiMatchContainer()

        context = ApplicationContext(
            config=mock_config,
            logger=logger,
            statistics=statistics,
            match_container=match_container,
            output_writer=csv_writer,
        )

        assert context.output_writer == csv_writer
        assert context.csv_writer is not None
        assert context.csv_file_handle is not None
