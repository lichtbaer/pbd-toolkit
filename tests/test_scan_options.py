"""Contract tests at the CLI, API and runtime scan boundaries."""

import inspect
import json
from dataclasses import fields

import pytest
from typer.testing import CliRunner

from pbd_toolkit.api.scan_options import API_ENGINES, API_SETTINGS, resolve_api_options
from pbd_toolkit.api.scanner_service import ScannerService
from pbd_toolkit.core.cli import app, scan
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.engines import EngineRegistry
from pbd_toolkit.core.profiles import PROFILES
from pbd_toolkit.core.scan_options import EngineName, ScanOptions
from pbd_toolkit.core.scan_runner import ScanRunner

# Every new setting needs a deliberate REST exposure decision. Even options
# supplied by trusted server profiles are not necessarily client inputs.
_NOT_REST_INPUTS = {
    "analytics",
    "analytics_db",
    "cache_path",
    "confidence_fusion",
    "exclude",
    "fail_on_incomplete",
    "fail_on_severity",
    "format",
    "jobs",
    "magic_fallback",
    "min_severity",
    "mode",
    "multimodal",
    "multimodal_api_base",
    "multimodal_api_key",
    "multimodal_model",
    "multimodal_timeout",
    "no_header",
    "ollama_model",
    "ollama_url",
    "openai_api_base",
    "openai_api_key",
    "openai_model",
    "outname",
    "output_dir",
    "pseudonymize",
    "pseudonymize_dir",
    "pseudonymize_key_file",
    "pydantic_ai_api_key",
    "pydantic_ai_base_url",
    "pydantic_ai_model",
    "pydantic_ai_provider",
    "quiet",
    "redact",
    "redact_dir",
    "spacy_model",
    "statistics_mode",
    "statistics_output",
    "statistics_strict",
    "stop_count",
    "structured_validation",
    "summary_format",
    "text_chunk_overlap",
    "use_magic_detection",
    "vector_custom_exemplars",
    "vector_index_no_text",
    "vector_load_index",
    "vector_model",
    "vector_save_index",
    "vector_threshold",
    "vector_triage",
    "verbose",
    "webhook_url",
    "whitelist",
}


def test_every_option_has_a_cli_and_explicit_api_policy():
    canonical = {f.name for f in fields(ScanOptions)}
    params = inspect.signature(scan).parameters
    assert params.keys() - {"ctx", "config", "path_opt"} == canonical
    defaults = ScanOptions()
    for name in canonical:
        assert params[name].default.default == getattr(defaults, name), name
    public = API_SETTINGS | {"path", "profile"} | {e.option for e in API_ENGINES}
    assert not public & _NOT_REST_INPUTS
    assert public | _NOT_REST_INPUTS == canonical


def test_api_schema_matches_adapter_and_defaults():
    pytest.importorskip("pydantic", minversion="2")
    from pbd_toolkit.api.models import ScanRequest

    schema = ScanRequest.model_fields
    assert "argparse" not in inspect.getsource(ScannerService)
    assert set(schema) == API_SETTINGS | {"path", "engines", "profile"}
    assert inspect.signature(ScannerService.start_scan).parameters.keys() - {
        "self"
    } == set(schema)
    for name in API_SETTINGS | {"profile"}:
        assert schema[name].default == getattr(ScanOptions(), name)
    assert ScanRequest(path=".").service_arguments() == {"path": "."}
    # Existing clients may carry unrelated metadata. Never forward it.
    assert ScanRequest.model_validate(
        {"path": ".", "client_trace": "opaque"}
    ).service_arguments() == {"path": "."}
    for name in (
        _NOT_REST_INPUTS | {e.option for e in API_ENGINES} | {"config", "path_opt"}
    ):
        with pytest.raises(ValueError, match="CLI-only"):
            ScanRequest.model_validate({"path": ".", name: "unavailable"})
    request = ScanRequest(
        path=".",
        engines=["regex"],
        profile="CI",
        deduplicate=False,
        incremental=True,
        text_chunk_size=0,
        context_chars=12,
        min_confidence=0.25,
    )
    options = resolve_api_options(**request.service_arguments())
    for name in API_SETTINGS:
        assert getattr(options, name) == getattr(request, name)
    assert options.profile == "ci" and options.fail_on_severity == "HIGH"


@pytest.mark.parametrize("engine", sorted(API_ENGINES))
def test_public_engine_mappings(engine, monkeypatch):
    # No model loading or remote requests.
    monkeypatch.setattr(Config, "_load_ner_model", lambda self: None)
    options = resolve_api_options(".", [engine.value])
    config = Config.from_options(options)
    assert options.engines == [engine]
    assert getattr(config, "use_" + engine.option)
    assert engine.registry_name in EngineRegistry.list_engines()
    assert EngineRegistry.is_registered(engine)
    assert EngineRegistry.snapshot().is_registered(engine)
    assert options.summary()["engines"] == [engine.value]


def test_profile_preserves_explicit_false_zero_and_local_engines(monkeypatch):
    monkeypatch.setitem(
        PROFILES,
        "deep",
        {
            **PROFILES["deep"],
            "incremental": True,
            "min_confidence": 0.9,
            "context_chars": 40,
            "cache_path": "ignored",
            "openai_api_key": "ignored",
            "webhook_url": "ignored",
            "vector_save_index": "ignored",
        },
    )
    monkeypatch.setenv("OPENAI_API_KEY", "server-key")
    options = resolve_api_options(
        ".",
        ["regex"],
        "deep",
        deduplicate=False,
        text_chunk_size=0,
        incremental=False,
        min_confidence=0.0,
        context_chars=0,
    )
    assert options.engines == [EngineName.REGEX]
    assert not options.deduplicate and not options.incremental
    assert (
        options.min_confidence == options.context_chars == options.text_chunk_size == 0
    )
    assert (
        options.cache_path is options.webhook_url is options.vector_save_index is None
    )
    assert options.openai_api_key == "server-key"
    assert "server-key" not in repr(options) + json.dumps(options.summary())
    inherited = resolve_api_options(".", profile="deep")
    assert inherited.deduplicate and inherited.text_chunk_size == 2000
    assert EngineName.PYDANTIC_AI in inherited.engines
    assert inherited.summary()["deduplicate"]
    assert resolve_api_options(".", []).engines == [EngineName.REGEX]


@pytest.mark.parametrize("extension", ["json", "yaml"])
def test_typer_precedence_and_request_wiring(tmp_path, monkeypatch, extension):
    data = tmp_path / "input"
    data.mkdir()
    (data / "file.txt").write_text("nothing here")
    config = tmp_path / f"config.{extension}"
    dest = tmp_path / "from-config"
    settings = {
        "output_dir": str(dest),
        "text_chunk_size": 1000,
        "min_confidence": 0.75,
        "magic_fallback": False,
        "fail_on_severity": "critical",
        "openai_api_key": "file-key",
        "structured_validation": True,
        "exclude": ["*.bak"],
    }
    if extension == "yaml":
        yaml = pytest.importorskip("yaml")
        config.write_text(yaml.safe_dump(settings))
    else:
        config.write_text(json.dumps(settings))
    monkeypatch.setenv("PBD_OUTPUT_DIR", str(tmp_path / "from-env"))
    monkeypatch.setenv("OPENAI_API_KEY", "env-key")
    captured = []
    run = ScanRunner.run

    def observe(self, request):
        captured.append(request)
        return run(self, request)

    monkeypatch.setattr(ScanRunner, "run", observe)
    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(data),
            "--profile",
            "ci",
            "--config",
            str(config),
            "--text-chunk-size",
            "0",
            "--min-confidence",
            "0",
            "--magic-fallback",
            "--no-structured-validation",
            "--incremental",
            "--cache-path",
            str(tmp_path / "cache.db"),
            "--jobs",
            "1",
        ],
    )
    assert result.exit_code == 0, result.output
    (request,) = captured
    cfg = request.config
    assert cfg.scan.path == str(data)
    assert cfg.scan.exclude_patterns == ("*.bak",)
    assert cfg.engine.use_regex and cfg.scan.magic_detection_fallback
    assert cfg.engine.regex_pattern is not None
    assert cfg.runtime.logger is request.logger
    assert cfg.text_chunk_size == cfg.output.text_chunk_size == 0
    assert request.min_confidence == cfg.output.min_confidence == 0
    assert request.incremental and cfg.use_incremental and cfg.scan.use_incremental
    assert cfg.cache_path == request.cache_path == str(tmp_path / "cache.db")
    assert cfg.engine.openai_api_key == "file-key"
    assert (
        request.fail_on_severity == cfg.output.fail_on_severity == "CRITICAL"
        and not request.validate_structured_findings
    )
    assert list(dest.glob("*_findings.json"))
    assert not (tmp_path / "from-env").exists()
