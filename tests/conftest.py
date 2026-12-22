"""Pytest configuration and shared fixtures."""

import logging
import os
import tempfile
import uuid
from unittest.mock import Mock

import pytest

from pbd_toolkit.core import skip_counters
from pbd_toolkit.core.config import Config, NerStats, RuntimeConfig, ScanConfig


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

    Preferred over the ``mock_config`` fixture for new tests: a ``Mock(spec=Config)``
    with hand-wired attributes drifts from the real 400-line dataclass, and the
    ``__setattr__`` mirroring into ``config.scan`` / ``config.runtime`` only
    works on the real object. Any Config field can be overridden by keyword;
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
def mock_config():
    """Create a mock Config object for testing.

    Legacy fixture. Prefer ``make_config`` / ``real_config`` (a real ``Config``)
    in new tests; this Mock must be kept in sync with ``Config`` by hand.
    """
    config = Mock(spec=Config)
    config.verbose = False
    config.stop_count = None
    config.logger = Mock()
    config.logger.debug = Mock()
    config.logger.warning = Mock()
    config.logger.error = Mock()
    config.logger.info = Mock()

    # Defaults used by engines/processor
    config.use_regex = False
    config.use_ner = False
    config.use_spacy_ner = False
    config.use_ollama = False
    config.use_openai_compatible = False
    config.use_multimodal = False
    config.use_pydantic_ai = False

    config.regex_pattern = None
    config.ner_model = None
    config.ner_labels = []
    config.ner_threshold = 0.5
    config.ner_stats = NerStats()

    # Chunking defaults (used by processor._split_into_chunks)
    config.text_chunk_size = 0
    config.text_chunk_overlap = 200
    config.context_chars = 0
    config.max_processing_time_seconds = 300
    config.vector_save_index = None

    # Vector search defaults
    config.use_vector_search = False
    config.use_vector_triage = False

    # File scanning defaults
    config.use_magic_detection = False
    config.magic_detection_fallback = True
    config.max_pending_futures = 512

    # Tuning limits
    config.dedup_max_entries = 500_000
    config.max_whitelist_regex_len = 500

    # Mock validate_file_path to always return valid
    def validate_file_path(path):
        return True, None

    config.validate_file_path = validate_file_path
    config.max_file_size_mb = 500.0

    # FileScanner reads only config.scan / config.runtime (see pbd_toolkit/core/scanner.py).
    # A plain Mock(spec=Config) doesn't auto-populate these as real
    # ScanConfig/RuntimeConfig objects, so wire them explicitly to mirror the
    # flat attributes set above.
    config.scan = ScanConfig(
        use_magic_detection=config.use_magic_detection,
        magic_detection_fallback=config.magic_detection_fallback,
        max_pending_futures=config.max_pending_futures,
        max_file_size_mb=config.max_file_size_mb,
        max_processing_time_seconds=config.max_processing_time_seconds,
        exclude_patterns=[],
    )
    config.scan.validate_file_path = validate_file_path
    config.runtime = RuntimeConfig(logger=config.logger, verbose=config.verbose)

    return config
