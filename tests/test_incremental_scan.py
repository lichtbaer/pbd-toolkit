"""An incremental scan must report the same findings as a full scan."""

import logging
import os
import sqlite3
import stat
from contextlib import closing

import pytest

from pbd_toolkit.core import constants
from pbd_toolkit.core.engines import EngineRegistry
from pbd_toolkit.core.exceptions import EngineError
from pbd_toolkit.core.scan_cache import ScanCache, scan_fingerprint
from pbd_toolkit.core.scan_runner import ScanRequest, ScanRunner

IBAN = "IBAN DE89370400440532013000\n"


@pytest.fixture
def scan(make_config, tmp_path):
    """Run an incremental scan over ``tmp_path/data``; engines record what they read."""
    data = tmp_path / "data"
    data.mkdir()
    logger = logging.getLogger("test.incremental")

    def run(request=None, engine=None, **options):
        config = make_config(path=str(data), use_regex=True, logger=logger, **options)
        config._load_regex_pattern()
        with EngineRegistry.isolated():
            if engine is not None:
                EngineRegistry.register("spacy-ner", engine)
            return ScanRunner().run(
                ScanRequest(
                    config=config,
                    logger=logger,
                    incremental=True,
                    cache_path=str(tmp_path / "cache.db"),
                    **(request or {}),
                )
            )

    run.data = data
    run.cache = tmp_path / "cache.db"
    return run


def test_gate_and_report_are_the_same_on_the_second_run(scan):
    (scan.data / "iban.txt").write_text(IBAN)
    (scan.data / "clean.txt").write_text("nothing here\n")

    runs = [scan(request={"fail_on_severity": "HIGH"}) for _ in range(2)]

    assert [r.exit_code for r in runs] == [constants.EXIT_FINDINGS_ABOVE_THRESHOLD] * 2
    assert runs[0].matches_by_file == runs[1].matches_by_file
    assert [r.files_processed for r in runs] == [2, 2]
    assert [r.statistics.files_unchanged for r in runs] == [0, 1]


def test_cache_holds_no_findings_and_is_private(scan):
    (scan.data / "iban.txt").write_text(IBAN)
    (scan.data / "clean.txt").write_text("nothing here\n")
    scan()
    with closing(sqlite3.connect(scan.cache)) as conn:
        paths = [row[0] for row in conn.execute("SELECT path FROM file_cache")]
    assert paths == [str(scan.data / "clean.txt")]
    if os.name == "posix":
        assert stat.S_IMODE(scan.cache.stat().st_mode) == 0o600


def test_finding_below_the_output_filter_is_not_cached(scan):
    (scan.data / "mail.txt").write_text("a.b@example.com\n")
    scan(min_severity="CRITICAL")
    assert scan().matches_found == 1


def test_another_engine_scans_unchanged_files_again(scan):
    (scan.data / "a.txt").write_text("nothing for a regex\n")
    seen = []

    class Recorder:
        name = "spacy-ner"
        enabled = True
        thread_safe = True

        def __init__(self, config):
            pass

        def is_available(self):
            return True

        def detect(self, text, labels=None):
            seen.append(text)
            return []

    scan()
    scan(engine=Recorder, use_spacy_ner=True)
    assert len(seen) == 1
    scan(engine=Recorder, use_spacy_ner=True)
    assert len(seen) == 1


def test_failed_file_is_scanned_again(scan):
    (scan.data / "a.txt").write_text("some text\n")

    class Down:
        name = "spacy-ner"
        enabled = True
        thread_safe = True

        def __init__(self, config):
            pass

        def is_available(self):
            return True

        def detect(self, text, labels=None):
            raise EngineError("down")

    runs = [scan(engine=Down, use_spacy_ner=True) for _ in range(2)]
    assert [r.total_errors for r in runs] == [1, 1]
    assert runs[1].statistics.files_unchanged == 0


def test_removing_a_whitelist_entry_reveals_the_finding(scan, tmp_path):
    (scan.data / "mail.txt").write_text("a.b@example.com\n")
    whitelist = tmp_path / "whitelist.txt"
    whitelist.write_text("a.b@example.com\n")
    assert scan(whitelist_path=str(whitelist)).matches_found == 0
    whitelist.write_text("other@example.com\n")
    assert scan(whitelist_path=str(whitelist)).matches_found == 1


def test_lower_confidence_limit_reveals_the_finding(scan):
    (scan.data / "mail.txt").write_text("a.b@example.com\n")
    assert scan(request={"min_confidence": 0.99}).matches_found == 0
    assert scan(request={"min_confidence": 0.0}).matches_found == 1


def test_file_changed_during_the_scan_is_scanned_again(scan):
    target = scan.data / "a.txt"
    target.write_text("nothing here\n")

    class Writer:
        name = "spacy-ner"
        enabled = True
        thread_safe = True

        def __init__(self, config):
            pass

        def is_available(self):
            return True

        def detect(self, text, labels=None):
            if "nothing" in text:
                target.write_text(IBAN)
            return []

    assert scan(engine=Writer, use_spacy_ner=True).matches_found == 0
    assert scan(engine=Writer, use_spacy_ner=True).matches_found == 1


def test_saving_a_vector_index_disables_the_cache(scan, tmp_path):
    (scan.data / "a.txt").write_text("nothing here\n")
    scan()
    result = scan(vector_save_index=str(tmp_path / "index"))
    assert result.statistics.files_unchanged == 0


@pytest.mark.parametrize(
    "option",
    [
        {"use_spacy_ner": True},
        {"spacy_model_name": "de_core_news_sm"},
        {"ner_threshold": 0.1},
        {"ner_labels": ["person"]},
        {"pydantic_ai_model": "other"},
        {"text_chunk_size": 500},
        {"use_multimodal": True},
    ],
)
def test_fingerprint_depends_on_detection_options(make_config, option):
    assert scan_fingerprint(make_config()) != scan_fingerprint(make_config(**option))


def test_fingerprint_ignores_other_options(make_config):
    other = make_config(path="/other", verbose=True, fail_on_severity="HIGH")
    other.logger = logging.getLogger("x")
    assert scan_fingerprint(make_config()) == scan_fingerprint(other)


def test_fingerprint_depends_on_installed_packages(make_config, monkeypatch):
    before = scan_fingerprint(make_config())
    monkeypatch.setattr(
        "pbd_toolkit.core.scan_cache.metadata.distributions", lambda: []
    )
    assert scan_fingerprint(make_config()) != before


def test_cache_of_an_older_version_is_discarded(tmp_path):
    db, file = tmp_path / "old.db", tmp_path / "a.txt"
    file.write_text("x")
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(
            "CREATE TABLE file_cache (path TEXT PRIMARY KEY, sha256 TEXT NOT NULL, "
            "mtime REAL NOT NULL, size INTEGER NOT NULL, last_scan TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO file_cache VALUES (?, 'x', 0, 0, '')", (str(file),))
        conn.commit()
    cache = ScanCache(cache_path=str(db))
    try:
        assert cache.stats() == {"total_entries": 0}
        cache.mark_scanned(str(file))
        assert cache.is_unchanged(str(file)) is True
    finally:
        cache.close()
