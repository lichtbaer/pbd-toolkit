"""Pytest configuration and shared fixtures."""

import logging
import os
import tempfile
import uuid
from unittest.mock import Mock

import pytest

from pbd_toolkit.core import skip_counters
from pbd_toolkit.core.config import Config


class RecordingHandler(logging.Handler):
    """Collects log records in memory.

    Used by ``make_config`` so tests can assert on what a component logged
    without depending on ``caplog``, whose visibility depends on the logging
    tree (other tests install handlers / set ``propagate=False``), which made
    such assertions order-dependent.
    """

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def messages(self, level: int | None = None) -> list[str]:
        return [
            r.getMessage() for r in self.records if level is None or r.levelno == level
        ]


def build_config(**overrides) -> Config:
    """Return a real ``Config`` with a real, recording logger.

    Any Config field can be overridden by keyword;
    ``config.logger.handlers[0]`` is a :class:`RecordingHandler`.
    """
    logger = logging.getLogger(f"pbd.test.{uuid.uuid4().hex}")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    logger.addHandler(RecordingHandler())
    config = Config(logger=logger)
    for name, value in overrides.items():
        if not hasattr(config, name):
            raise AttributeError(f"Config has no field {name!r}")
        setattr(config, name, value)
    return config


@pytest.fixture(autouse=True)
def _clean_skip_counters():
    """Isolate the thread-local skip counters between tests.

    Tests that call a file processor directly record skips but never drain them
    (only ``TextProcessor.process_file`` does), which made later tests depend on
    execution order.
    """
    skip_counters.drain()
    yield
    skip_counters.drain()


@pytest.fixture
def make_config():
    """Factory fixture: ``make_config(path=tmp, use_regex=True, ...)`` -> real Config."""
    return build_config


@pytest.fixture
def real_config(make_config, temp_dir):
    """A real Config rooted at ``temp_dir`` (so path validation passes for files in it)."""
    return make_config(path=temp_dir)


@pytest.fixture
def temp_dir():
    """Create a temporary directory for tests."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield tmpdir


@pytest.fixture
def sample_text_file(temp_dir):
    """Create a sample text file for testing."""
    file_path = os.path.join(temp_dir, "test.txt")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(
            "This is a test file with email test@example.com and IBAN DE89 3704 0044 0532 0130 00."
        )
    return file_path


@pytest.fixture
def sample_html_file(temp_dir):
    """Create a sample HTML file for testing."""
    file_path = os.path.join(temp_dir, "test.html")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(
            """
        <html>
        <body>
            <p>Contact: user@example.com</p>
            <p>IBAN: DE89 3704 0044 0532 0130 00</p>
        </body>
        </html>
        """
        )
    return file_path


@pytest.fixture
def empty_whitelist():
    """Return an empty whitelist."""
    return []


@pytest.fixture
def sample_whitelist():
    """Return a sample whitelist."""
    return ["test@example.com", "info@"]


@pytest.fixture
def mock_config(temp_dir):
    """Compatibility fixture with real scoped settings and a mock logger."""
    return Config(path=temp_dir, logger=Mock(spec=logging.Logger))
