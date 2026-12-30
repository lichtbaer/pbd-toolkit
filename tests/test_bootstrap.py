"""Tests for logger setup, telemetry opt-out, localization and config creation."""

from __future__ import annotations

import logging
import os
import re
from argparse import Namespace

import pytest
from typer.testing import CliRunner

from pbd_toolkit.core import constants
from pbd_toolkit.core.bootstrap import (
    check_telemetry_settings,
    create_config,
    setup_lang,
    setup_logger,
)
from pbd_toolkit.core.config import Config

PACKAGE_LOGGER = logging.getLogger("pbd_toolkit.core")


@pytest.fixture(autouse=True)
def _restore_package_logger():
    """``setup_logger`` attaches handlers to the shared ``pbd_toolkit.core`` logger;
    detach (and close) whatever a test added so tests stay independent."""
    before_handlers = list(PACKAGE_LOGGER.handlers)
    before_level = PACKAGE_LOGGER.level
    yield
    for h in list(PACKAGE_LOGGER.handlers):
        if h not in before_handlers:
            PACKAGE_LOGGER.removeHandler(h)
            h.close()
    PACKAGE_LOGGER.setLevel(before_level)


def _new_handlers(before: list[logging.Handler]) -> list[logging.Handler]:
    return [h for h in PACKAGE_LOGGER.handlers if h not in before]


# ---------------------------------------------------------------------------
# setup_logger
# ---------------------------------------------------------------------------


class TestSetupLogger:
    def test_default_mode_file_and_console_at_info(self, tmp_path):
        before = list(PACKAGE_LOGGER.handlers)
        args = Namespace(verbose=False, quiet=False)

        logger = setup_logger(args, outslug="run1", output_dir=str(tmp_path))

        assert logger is PACKAGE_LOGGER
        assert logger.level == logging.INFO
        new = _new_handlers(before)
        assert len(new) == 2
        file_handlers = [h for h in new if isinstance(h, logging.FileHandler)]
        assert len(file_handlers) == 1
        assert file_handlers[0].baseFilename == str(tmp_path / "run1_log.txt")
        assert file_handlers[0].level == logging.INFO
        console = [h for h in new if not isinstance(h, logging.FileHandler)][0]
        assert console.level == logging.INFO

        logger.info("hello from test")
        logger.debug("invisible")
        for h in new:
            h.flush()
        content = (tmp_path / "run1_log.txt").read_text(encoding="utf-8")
        assert "INFO - hello from test" in content
        assert "invisible" not in content

    def test_verbose_mode_uses_debug(self, tmp_path):
        before = list(PACKAGE_LOGGER.handlers)
        args = Namespace(verbose=True, quiet=False)

        logger = setup_logger(args, outslug="v", output_dir=str(tmp_path))

        assert logger.level == logging.DEBUG
        new = _new_handlers(before)
        assert len(new) == 2
        assert all(h.level == logging.DEBUG for h in new)
        logger.debug("debug line")
        for h in new:
            h.flush()
        assert "DEBUG - debug line" in (tmp_path / "v_log.txt").read_text()

    def test_quiet_mode_only_file_handler_at_error(self, tmp_path):
        before = list(PACKAGE_LOGGER.handlers)
        args = Namespace(verbose=False, quiet=True)

        logger = setup_logger(args, outslug="q", output_dir=str(tmp_path))

        assert logger.level == logging.ERROR
        new = _new_handlers(before)
        assert len(new) == 1
        assert isinstance(new[0], logging.FileHandler)
        assert new[0].level == logging.ERROR

    def test_quiet_wins_over_verbose(self, tmp_path):
        args = Namespace(verbose=True, quiet=True)
        logger = setup_logger(args, outslug="qv", output_dir=str(tmp_path))
        assert logger.level == logging.ERROR

    def test_no_args_means_info_and_file_only(self, tmp_path):
        before = list(PACKAGE_LOGGER.handlers)

        logger = setup_logger(None, outslug="noargs", output_dir=str(tmp_path))

        assert logger.level == logging.INFO
        new = _new_handlers(before)
        assert len(new) == 1
        assert isinstance(new[0], logging.FileHandler)
        assert (tmp_path / "noargs_log.txt").exists()

    def test_output_dir_from_args_when_not_given(self, tmp_path):
        args = Namespace(verbose=False, quiet=True, output_dir=str(tmp_path))
        setup_logger(args, outslug="fromargs")
        assert (tmp_path / "fromargs_log.txt").exists()

    def test_explicit_output_dir_overrides_args(self, tmp_path):
        other = tmp_path / "other"
        other.mkdir()
        args = Namespace(verbose=False, quiet=True, output_dir=str(tmp_path))
        setup_logger(args, outslug="explicit", output_dir=str(other))
        assert (other / "explicit_log.txt").exists()
        assert not (tmp_path / "explicit_log.txt").exists()

    def test_trailing_separator_is_not_doubled(self, tmp_path):
        before = list(PACKAGE_LOGGER.handlers)
        setup_logger(None, outslug="sep", output_dir=str(tmp_path) + os.sep)
        fh = _new_handlers(before)[0]
        assert fh.baseFilename == str(tmp_path / "sep_log.txt")

    def test_falls_back_to_constants_output_dir(self, tmp_path, monkeypatch):
        monkeypatch.setattr(constants, "OUTPUT_DIR", str(tmp_path))
        args = Namespace(verbose=False, quiet=True, output_dir=None)
        setup_logger(args, outslug="const")
        assert (tmp_path / "const_log.txt").exists()

    def test_empty_slug_creates_bare_log_file(self, tmp_path):
        setup_logger(None, output_dir=str(tmp_path))
        assert (tmp_path / "_log.txt").exists()

    def test_missing_output_dir_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            setup_logger(None, outslug="x", output_dir=str(tmp_path / "missing"))


# ---------------------------------------------------------------------------
# check_telemetry_settings
# ---------------------------------------------------------------------------


class TestCheckTelemetrySettings:
    def test_sets_opt_out_variables(self, monkeypatch):
        monkeypatch.delenv("HF_HUB_DISABLE_TELEMETRY", raising=False)
        monkeypatch.delenv("TORCH_DISABLE_TELEMETRY", raising=False)

        check_telemetry_settings()

        assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
        assert os.environ["TORCH_DISABLE_TELEMETRY"] == "1"

    def test_does_not_override_existing_values(self, monkeypatch):
        monkeypatch.setenv("HF_HUB_DISABLE_TELEMETRY", "0")
        monkeypatch.setenv("TORCH_DISABLE_TELEMETRY", "custom")

        check_telemetry_settings()

        assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "0"
        assert os.environ["TORCH_DISABLE_TELEMETRY"] == "custom"


# ---------------------------------------------------------------------------
# setup_lang
# ---------------------------------------------------------------------------


class TestSetupLang:
    def test_returns_callable_translator(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "en")
        translate = setup_lang()
        assert callable(translate)
        assert translate("Statistics") == "Statistics"


# ---------------------------------------------------------------------------
# create_config
# ---------------------------------------------------------------------------


def _base_args(tmp_path, **overrides) -> Namespace:
    ns = Namespace(
        path=str(tmp_path),
        regex=True,
        ner=False,
        verbose=False,
        outname=None,
        whitelist=None,
        stop_count=None,
    )
    for k, v in overrides.items():
        setattr(ns, k, v)
    return ns


class TestCreateConfig:
    def test_minimal_namespace(self, tmp_path):
        logger = logging.getLogger("tests.bootstrap.create_config")
        args = _base_args(tmp_path, stop_count=5, outname="run")

        def translate(s):
            return f"t:{s}"

        config = create_config(args, logger, None, None, translate)

        assert isinstance(config, Config)
        assert config.path == str(tmp_path)
        assert config.scan.path == str(tmp_path)  # sub-config mirrored
        assert config.use_regex is True
        assert config.use_ner is False
        assert config.verbose is False
        assert config.stop_count == 5
        assert config.outname == "run"
        assert config.logger is logger
        assert config.csv_writer is None
        assert config.csv_file_handle is None
        assert config._("x") == "t:x"
        # Regex pattern compiled from config_types.json
        assert config.regex_pattern is not None
        assert config.regex_pattern.search("mail: user@example.com") is not None
        # No NER model is loaded when ner is off
        assert config.ner_model is None
        # Optional engine flags default to False when absent from args
        assert config.use_spacy_ner is False
        assert config.use_pydantic_ai is False
        assert config.magic_detection_fallback is True

    def test_engine_and_csv_arguments_are_forwarded(self, tmp_path):
        logger = logging.getLogger("tests.bootstrap.create_config")
        args = _base_args(
            tmp_path,
            regex=False,
            verbose=True,
            spacy_ner=True,
            spacy_model="de_core_news_sm",
            ollama=True,
            ollama_url="http://ollama.local:1",
            ollama_model="mymodel",
            openai_api_base="https://api.example/v1",
            openai_api_key="key",
            openai_model="gpt-x",
            multimodal=True,
            multimodal_model="vision-1",
            multimodal_timeout=12,
            pydantic_ai=True,
            pydantic_ai_provider="ollama",
            pydantic_ai_model="pm",
            pydantic_ai_api_key="pk",
            pydantic_ai_base_url="http://p",
            vector_search=True,
            vector_model="vm",
            vector_threshold=0.5,
            vector_save_index=str(tmp_path / "idx"),
            vector_load_index="",
            vector_index_no_text=True,
            use_magic_detection=True,
            magic_fallback=False,
        )
        csv_writer = object()
        csv_handle = object()

        config = create_config(args, logger, csv_writer, csv_handle, lambda s: s)

        assert config.use_regex is False
        assert config.verbose is True
        assert config.runtime.verbose is True
        assert config.use_spacy_ner is True
        assert config.spacy_model_name == "de_core_news_sm"
        assert config.use_ollama is True
        assert config.ollama_base_url == "http://ollama.local:1"
        assert config.ollama_model == "mymodel"
        assert config.openai_api_base == "https://api.example/v1"
        assert config.openai_api_key == "key"
        assert config.openai_model == "gpt-x"
        assert config.use_multimodal is True
        # multimodal_api_base / key not in args -> fall back to openai values
        assert config.multimodal_api_base == "https://api.example/v1"
        assert config.multimodal_api_key == "key"
        assert config.multimodal_model == "vision-1"
        assert config.multimodal_timeout == 12
        assert config.use_pydantic_ai is True
        assert config.pydantic_ai_provider == "ollama"
        assert config.pydantic_ai_model == "pm"
        assert config.pydantic_ai_api_key == "pk"
        assert config.pydantic_ai_base_url == "http://p"
        assert config.use_vector_search is True
        assert config.vector_model == "vm"
        assert config.vector_threshold == 0.5
        assert config.vector_save_index == str(tmp_path / "idx")
        assert config.vector_load_index is None  # empty string is falsy
        assert config.vector_index_store_text is False
        assert config.use_magic_detection is True
        assert config.magic_detection_fallback is False
        assert config.csv_writer is csv_writer
        assert config.csv_file_handle is csv_handle

    def test_runtime_settings_from_config_types(self, tmp_path):
        """Best-effort runtime limits are read from config_types.json."""
        logger = logging.getLogger("tests.bootstrap.create_config")
        config = create_config(_base_args(tmp_path), logger, None, None, lambda s: s)
        assert config.max_file_size_mb > 0
        assert config.max_processing_time_seconds > 0
        assert config.max_pending_futures > 0


def test_scan_disables_telemetry_and_sanitizes_output_names(tmp_path, monkeypatch):
    """The Typer scan must apply privacy defaults before creating its reports."""
    from pbd_toolkit.core.cli import app

    monkeypatch.delenv("HF_HUB_DISABLE_TELEMETRY", raising=False)
    monkeypatch.delenv("TORCH_DISABLE_TELEMETRY", raising=False)
    data = tmp_path / "input"
    data.mkdir()
    (data / "mail.txt").write_text("user@example.com", encoding="utf-8")
    out = tmp_path / "reports"
    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(data),
            "--regex",
            "--quiet",
            "--output-dir",
            str(out),
            "--outname",
            r'a/b\c:d"e',
            "--format",
            "json",
        ],
    )

    assert result.exit_code == 0, result.output
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
    assert os.environ["TORCH_DISABLE_TELEMETRY"] == "1"
    (report,) = out.glob("* a_b_c_d_e_findings.json")
    slug = report.name.removesuffix("_findings.json")
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2} a_b_c_d_e", slug)
    assert (out / f"{slug}_log.txt").is_file()
