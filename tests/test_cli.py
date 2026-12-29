"""Tests for CLI commands using Typer CliRunner."""

import json
import os
import stat
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pbd_toolkit.core import constants
from pbd_toolkit.core.cli import app

runner = CliRunner()


class TestCliVersion:
    """Tests for --version option."""

    def test_version_option(self):
        """Test --version prints version and exits."""
        result = runner.invoke(app, ["--version"])
        assert result.exit_code == 0
        assert "pbd-toolkit" in result.output

    def test_version_short_flag(self):
        """Test -V prints version."""
        result = runner.invoke(app, ["-V"])
        assert result.exit_code == 0
        assert "pbd-toolkit" in result.output


class TestCliScan:
    """Tests for scan command."""

    def test_scan_help(self):
        """Test scan --help shows usage."""
        result = runner.invoke(app, ["scan", "--help"])
        assert result.exit_code == 0
        assert "scan" in result.output.lower()
        assert "path" in result.output.lower() or "directory" in result.output.lower()

    def test_scan_with_path_and_regex(self, temp_dir):
        """Test scan command with path and regex."""
        (Path(temp_dir) / "test.txt").write_text("Contact: user@example.com")
        result = runner.invoke(
            app,
            ["scan", temp_dir, "--regex", "--quiet"],
            catch_exceptions=False,
        )
        assert result.exit_code == 0

    def test_scan_invalid_path(self):
        """Test scan with invalid path fails."""
        result = runner.invoke(
            app,
            ["scan", "/nonexistent/path/12345", "--regex", "--quiet"],
            catch_exceptions=False,
        )
        assert result.exit_code != 0

    def test_scan_no_detection_method_enabled(self, temp_dir):
        """Test scan without any engine flag fails with EXIT_INVALID_ARGUMENTS."""
        out_dir = Path(temp_dir) / "reports"
        result = runner.invoke(
            app,
            ["scan", temp_dir, "--quiet", "--output-dir", str(out_dir)],
            catch_exceptions=False,
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert "detection method" in result.output.lower()
        assert not list(out_dir.glob("*_findings*"))

    def test_scan_json_format_writes_output_file(self, temp_dir):
        """Test scan --format json produces a findings file with the expected shape."""
        (Path(temp_dir) / "test.txt").write_text("Contact: user@example.com")
        out_dir = Path(temp_dir) / "out"
        result = runner.invoke(
            app,
            [
                "scan",
                temp_dir,
                "--regex",
                "--quiet",
                "--format",
                "json",
                "--output-dir",
                str(out_dir),
                "--outname",
                "results",
            ],
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        out_files = list(out_dir.glob("*results_findings.json"))
        assert len(out_files) == 1
        data = json.loads(out_files[0].read_text())
        assert "metadata" in data
        assert "findings" in data

    def test_scan_with_exclude_pattern(self, temp_dir):
        """Test scan --exclude skips matching files."""
        (Path(temp_dir) / "keep.txt").write_text("user@example.com")
        (Path(temp_dir) / "skip.txt").write_text("skip@example.com")
        out_dir = Path(temp_dir) / "out"
        result = runner.invoke(
            app,
            [
                "scan",
                temp_dir,
                "--regex",
                "--quiet",
                "--exclude",
                "skip.txt",
                "--format",
                "json",
                "--output-dir",
                str(out_dir),
                "--outname",
                "results",
            ],
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        out_files = list(out_dir.glob("*results_findings.json"))
        assert len(out_files) == 1
        data = json.loads(out_files[0].read_text())
        files_hit = {f["file"] for f in data["findings"]}
        assert not any("skip.txt" in f for f in files_hit)

    def test_scan_profile_ci_applies_severity_gate(self, temp_dir):
        """Regression: the 'ci' profile's fail_on_severity used to be dropped.

        An IBAN is a HIGH-severity finding, so ``--profile ci`` (which sets
        ``fail_on_severity: HIGH``) must exit with EXIT_FINDINGS_ABOVE_THRESHOLD.
        """
        (Path(temp_dir) / "bank.txt").write_text("IBAN DE89 3704 0044 0532 0130 00")
        out_dir = Path(temp_dir) / "out"
        result = runner.invoke(
            app,
            [
                "scan",
                temp_dir,
                "--profile",
                "ci",
                "--quiet",
                "--output-dir",
                str(out_dir),
            ],
            catch_exceptions=False,
        )
        assert result.exit_code == constants.EXIT_FINDINGS_ABOVE_THRESHOLD, (
            result.output
        )

    def test_scan_explicit_flag_overrides_profile(self, temp_dir):
        """An explicit --fail-on-severity beats the profile's value."""
        (Path(temp_dir) / "bank.txt").write_text("IBAN DE89 3704 0044 0532 0130 00")
        out_dir = Path(temp_dir) / "out"
        result = runner.invoke(
            app,
            [
                "scan",
                temp_dir,
                "--profile",
                "ci",
                "--fail-on-severity",
                "CRITICAL",
                "--quiet",
                "--output-dir",
                str(out_dir),
            ],
            catch_exceptions=False,
        )
        assert result.exit_code == constants.EXIT_SUCCESS, result.output


class TestCliQuery:
    """Tests for query command."""

    def test_query_help(self):
        result = runner.invoke(app, ["query", "--help"])
        assert result.exit_code == 0
        assert "query" in result.output.lower()

    def test_query_no_text_provided(self, temp_dir):
        """Neither positional query text nor --query given."""
        index_path = os.path.join(temp_dir, "myindex")
        result = runner.invoke(app, ["query", index_path], catch_exceptions=False)
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert "provide query text" in result.output.lower()

    def test_query_missing_index_metadata(self, temp_dir):
        """Index metadata file does not exist."""
        index_path = os.path.join(temp_dir, "nonexistent_index")
        result = runner.invoke(
            app, ["query", index_path, "some text"], catch_exceptions=False
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert "metadata file not found" in result.output.lower()

    def test_query_indexer_unavailable(self, temp_dir):
        """sentence-transformers is not installed in the test env: configuration error."""
        index_path = os.path.join(temp_dir, "myindex")
        Path(index_path + ".meta").write_text("{}")
        result = runner.invoke(
            app, ["query", index_path, "--query", "test"], catch_exceptions=False
        )
        assert result.exit_code == constants.EXIT_CONFIGURATION_ERROR


class TestCliEvaluate:
    """Tests for evaluate command."""

    DATASET = "eval/datasets/synthetic_de.json"

    def test_evaluate_help(self):
        result = runner.invoke(app, ["evaluate", "--help"])
        assert result.exit_code == 0

    def test_evaluate_dataset_not_found(self):
        result = runner.invoke(
            app, ["evaluate", "/nonexistent/dataset.json"], catch_exceptions=False
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS

    def test_evaluate_human_output(self):
        result = runner.invoke(
            app,
            ["evaluate", self.DATASET, "--engines", "regex"],
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        assert "micro" in result.output.lower()

    def test_evaluate_json_output(self):
        result = runner.invoke(
            app,
            ["evaluate", self.DATASET, "--engines", "regex", "--format", "json"],
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        payload = json.loads(result.output)
        assert "micro" in payload

    def test_evaluate_fail_under_triggers_gate(self):
        result = runner.invoke(
            app,
            [
                "evaluate",
                self.DATASET,
                "--engines",
                "regex",
                "--fail-under",
                "0.999",
            ],
            catch_exceptions=False,
        )
        assert result.exit_code == constants.EXIT_GENERAL_ERROR
        assert "quality gate failed" in result.output.lower()


class TestCliEvalExtraction:
    """Tests for eval-extraction command."""

    MANIFEST = "eval/datasets/extraction/manifest.json"

    def test_eval_extraction_help(self):
        result = runner.invoke(app, ["eval-extraction", "--help"])
        assert result.exit_code == 0

    def test_eval_extraction_manifest_not_found(self):
        result = runner.invoke(
            app,
            ["eval-extraction", "/nonexistent/manifest.json"],
            catch_exceptions=False,
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS

    def test_eval_extraction_human_output(self):
        result = runner.invoke(
            app, ["eval-extraction", self.MANIFEST], catch_exceptions=False
        )
        assert result.exit_code == 0
        assert "extraction recall" in result.output.lower()

    def test_eval_extraction_json_output(self):
        result = runner.invoke(
            app,
            ["eval-extraction", self.MANIFEST, "--format", "json"],
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        payload = json.loads(result.output)
        assert "recall" in payload


class TestCliDiff:
    """Tests for diff command."""

    def _write(self, path, findings):
        Path(path).write_text(json.dumps({"findings": findings}))

    def test_diff_help(self):
        result = runner.invoke(app, ["diff", "--help"])
        assert result.exit_code == 0

    def test_diff_old_file_missing(self, temp_dir):
        new_file = os.path.join(temp_dir, "new.json")
        self._write(new_file, [])
        result = runner.invoke(
            app,
            ["diff", os.path.join(temp_dir, "missing.json"), new_file],
            catch_exceptions=False,
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert "old file" in result.output.lower()

    def test_diff_new_file_invalid_json(self, temp_dir):
        old_file = os.path.join(temp_dir, "old.json")
        new_file = os.path.join(temp_dir, "new.json")
        self._write(old_file, [])
        Path(new_file).write_text("{not valid json")
        result = runner.invoke(
            app, ["diff", old_file, new_file], catch_exceptions=False
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert "new file" in result.output.lower()

    def test_diff_human_output_shows_added_and_removed(self, temp_dir):
        old_file = os.path.join(temp_dir, "old.json")
        new_file = os.path.join(temp_dir, "new.json")
        self._write(
            old_file,
            [{"file": "a.txt", "type": "EMAIL", "text": "a@x.com", "severity": "LOW"}],
        )
        self._write(
            new_file,
            [
                {
                    "file": "b.txt",
                    "type": "IBAN",
                    "text": "DE00",
                    "severity": "CRITICAL",
                }
            ],
        )
        result = runner.invoke(
            app, ["diff", old_file, new_file], catch_exceptions=False
        )
        assert result.exit_code == 0
        assert "+1" in result.output
        assert "-1" in result.output

    def test_diff_json_output(self, temp_dir):
        old_file = os.path.join(temp_dir, "old.json")
        new_file = os.path.join(temp_dir, "new.json")
        self._write(old_file, [])
        self._write(new_file, [])
        result = runner.invoke(
            app,
            ["diff", old_file, new_file, "--format", "json"],
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        payload = json.loads(result.output)
        assert payload["summary"]["added"] == 0


class TestCliReport:
    """Tests for report command."""

    def test_report_help(self):
        result = runner.invoke(app, ["report", "--help"])
        assert result.exit_code == 0

    def test_report_db_not_found(self, temp_dir):
        db_path = os.path.join(temp_dir, "missing.db")
        result = runner.invoke(app, ["report", "--db", db_path], catch_exceptions=False)
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert "not found" in result.output.lower()

    def test_report_human_output_with_seeded_db(self, temp_dir):
        from pbd_toolkit.analytics.store import AnalyticsStore
        from tests.test_analytics_queries import finding

        db_path = os.path.join(temp_dir, "analytics.db")
        store = AnalyticsStore(db_path=db_path)
        sid = store.create_session(scan_path=temp_dir)
        store.complete_session(
            sid,
            total_files=5,
            files_processed=5,
            duration_sec=1.2,
            findings=[
                finding(os.path.join(temp_dir, "f.txt"), "REGEX_EMAIL"),
                finding(os.path.join(temp_dir, "f.txt"), "REGEX_IBAN", "HIGH"),
            ],
        )
        store.close()

        result = runner.invoke(app, ["report", "--db", db_path], catch_exceptions=False)
        assert result.exit_code == 0
        assert "analytics report" in result.output.lower()
        assert "2 findings (0 CRITICAL, 1 HIGH)" in result.output
        assert "1.2s" in result.output

    def test_report_json_output_with_seeded_db(self, temp_dir):
        from pbd_toolkit.analytics.store import AnalyticsStore

        db_path = os.path.join(temp_dir, "analytics.db")
        store = AnalyticsStore(db_path=db_path)
        store.create_session(scan_path=temp_dir)
        store.close()

        result = runner.invoke(
            app,
            ["report", "--db", db_path, "--format", "json"],
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        payload = json.loads(result.output)
        assert payload["database"] == db_path


class TestCliDoctor:
    """Tests for doctor command."""

    def test_doctor_help(self):
        """Test doctor --help shows usage."""
        result = runner.invoke(app, ["doctor", "--help"])
        assert result.exit_code == 0
        assert "doctor" in result.output.lower()

    def test_doctor_run(self):
        """Test doctor command runs."""
        result = runner.invoke(app, ["doctor"], catch_exceptions=False)
        assert result.exit_code in (0, 1)

    def test_doctor_json_output(self):
        result = runner.invoke(app, ["doctor", "--json"], catch_exceptions=False)
        assert result.exit_code in (
            constants.EXIT_SUCCESS,
            constants.EXIT_CONFIGURATION_ERROR,
        )
        payload = json.loads(result.output)
        assert "ok" in payload
        assert "issues" in payload


class TestCliServe:
    """Tests for serve command."""

    def test_serve_help(self):
        result = runner.invoke(app, ["serve", "--help"])
        assert result.exit_code == 0
        assert "api" in result.output.lower()

    def test_serve_missing_api_extra(self, monkeypatch):
        """Without fastapi/uvicorn installed, serve exits gracefully (not a raw traceback).

        The import failure is simulated so the test behaves the same whether or
        not the ``api`` extra happens to be installed in the test environment.
        """
        import builtins
        import sys

        real_import = builtins.__import__

        def fail_api_import(name, *args, **kwargs):
            if name == "pbd_toolkit.api.server" or name.startswith(
                "pbd_toolkit.api.server."
            ):
                raise ImportError("No module named 'fastapi'")
            return real_import(name, *args, **kwargs)

        monkeypatch.delitem(sys.modules, "pbd_toolkit.api.server", raising=False)
        monkeypatch.setattr(builtins, "__import__", fail_api_import)

        result = runner.invoke(app, ["serve"], catch_exceptions=False)
        assert result.exit_code == constants.EXIT_CONFIGURATION_ERROR
        assert "pip install 'pbd-toolkit[api]'" in result.output

    def test_serve_refuses_to_start_unauthenticated(self, monkeypatch):
        """With the api extra installed, serve without a key must fail closed."""
        pytest.importorskip("fastapi")
        monkeypatch.delenv("PBD_API_KEY", raising=False)
        monkeypatch.delenv("PBD_ALLOW_UNAUTHENTICATED", raising=False)
        result = runner.invoke(app, ["serve"], catch_exceptions=False)
        assert result.exit_code != 0
        assert "authentication" in result.output.lower()


class TestCliInstallHook:
    """Tests for install-hook command."""

    def test_install_hook_help(self):
        result = runner.invoke(app, ["install-hook", "--help"])
        assert result.exit_code == 0

    def test_install_hook_not_a_git_repo(self, temp_dir):
        result = runner.invoke(
            app, ["install-hook", "--git-dir", temp_dir], catch_exceptions=False
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert "git repository" in result.output.lower()

    def test_install_hook_creates_executable_hook(self, temp_dir):
        hooks_dir = Path(temp_dir) / ".git" / "hooks"
        hooks_dir.mkdir(parents=True)
        result = runner.invoke(
            app, ["install-hook", "--git-dir", temp_dir], catch_exceptions=False
        )
        assert result.exit_code == 0
        hook_path = hooks_dir / "pre-commit"
        assert hook_path.exists()
        mode = os.stat(hook_path).st_mode
        assert mode & stat.S_IXUSR
        assert "installed at" in result.output.lower()

    def test_install_hook_existing_without_force_aborts(self, temp_dir):
        hooks_dir = Path(temp_dir) / ".git" / "hooks"
        hooks_dir.mkdir(parents=True)
        (hooks_dir / "pre-commit").write_text("#!/bin/sh\necho existing\n")
        result = runner.invoke(
            app,
            ["install-hook", "--git-dir", temp_dir],
            input="n\n",
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        assert "aborted" in result.output.lower()
        assert (hooks_dir / "pre-commit").read_text().startswith("#!/bin/sh\necho")


class TestCliTestPattern:
    """Tests for test-pattern command."""

    def test_test_pattern_help(self):
        result = runner.invoke(app, ["test-pattern", "--help"])
        assert result.exit_code == 0

    def test_test_pattern_detects_email(self):
        result = runner.invoke(
            app,
            ["test-pattern", "--text", "Contact me at test@example.com"],
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        assert "test@example.com" in result.output

    def test_test_pattern_json_output(self):
        result = runner.invoke(
            app,
            [
                "test-pattern",
                "--text",
                "Contact me at test@example.com",
                "--format",
                "json",
            ],
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        payload = json.loads(result.output)
        assert isinstance(payload, list)
        assert any(m["type"] for m in payload)

    def test_test_pattern_no_input_text(self):
        result = runner.invoke(
            app, ["test-pattern", "--text", "   "], catch_exceptions=False
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert "no input text" in result.output.lower()

    def test_test_pattern_no_engine_enabled(self):
        result = runner.invoke(
            app,
            ["test-pattern", "--text", "hello", "--no-regex"],
            catch_exceptions=False,
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert "at least one engine" in result.output.lower()


class TestCliExportConfig:
    """Tests for export-config command."""

    def test_export_config_help(self):
        result = runner.invoke(app, ["export-config", "--help"])
        assert result.exit_code == 0

    def test_export_config_stdout_yaml(self):
        result = runner.invoke(app, ["export-config"], catch_exceptions=False)
        assert result.exit_code == 0
        assert "scan" in result.output.lower()

    def test_export_config_json_format(self):
        result = runner.invoke(
            app, ["export-config", "--format", "json"], catch_exceptions=False
        )
        assert result.exit_code == 0
        payload = json.loads(result.output)
        assert set(payload) == {"scan", "engine", "output"}
        assert payload["scan"]["exclude_patterns"] == []
        assert payload["engine"]["engine_concurrency_limits"] == {}
        assert "max_whitelist_regex_len" not in payload["scan"]
        assert (
            not {"ner_model", "regex_pattern", "logger", "verbose"}
            & payload["engine"].keys()
        )
        assert "dedup_max_entries" not in payload["output"]

    def test_export_config_yaml_uses_public_fields_and_plain_collections(
        self, tmp_path
    ):
        yaml = pytest.importorskip("yaml")
        base = tmp_path / "overrides.json"
        base.write_text(
            json.dumps(
                {
                    "exclude_patterns": ["*.bak"],
                    "engine_concurrency_limits": {"pydantic-ai": 3},
                    "ner_model": "local-model",
                    "ner_labels": ["sensitive-label"],
                    "logger": "internal",
                }
            )
        )
        result = runner.invoke(
            app, ["export-config", "--config", str(base)], catch_exceptions=False
        )
        assert result.exit_code == 0
        payload = yaml.safe_load(result.output)
        assert payload["scan"]["exclude_patterns"] == ["*.bak"]
        assert payload["engine"]["engine_concurrency_limits"] == {"pydantic-ai": 3}
        assert not {"ner_model", "ner_labels", "logger"} & payload["engine"].keys()

    def test_export_config_writes_to_file(self, temp_dir):
        out_path = os.path.join(temp_dir, "exported.yaml")
        result = runner.invoke(app, ["export-config", out_path], catch_exceptions=False)
        assert result.exit_code == 0
        assert os.path.isfile(out_path)
        assert "exported to" in result.output.lower()

    def test_export_config_write_error(self):
        """Writing to a path inside a nonexistent directory triggers EXIT_GENERAL_ERROR."""
        result = runner.invoke(
            app,
            ["export-config", "/nonexistent_dir_xyz123/exported.yaml"],
            catch_exceptions=False,
        )
        assert result.exit_code == constants.EXIT_GENERAL_ERROR

    def test_export_config_never_writes_api_keys(self, temp_dir):
        """Secret fields loaded from a base config must not end up in the export."""
        base = Path(temp_dir) / "base.json"
        base.write_text(
            json.dumps(
                {
                    "openai_api_key": "sk-super-secret",
                    "pydantic_ai_api_key": "pai-super-secret",
                    "openai_model": "gpt-4o-mini",
                }
            )
        )
        result = runner.invoke(
            app,
            ["export-config", "--format", "json", "--config", str(base)],
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        assert "sk-super-secret" not in result.output
        assert "pai-super-secret" not in result.output
        # The JSON document is the stdout part; the note goes to stderr but the
        # CliRunner merges both, so isolate the JSON object first.
        json_text = result.output[result.output.index("{") :]
        json_text = json_text[: json_text.rindex("}") + 1]
        payload = json.loads(json_text)
        for section in payload.values():
            assert not any("api_key" in k for k in section), section.keys()
        assert payload["engine"]["openai_model"] == "gpt-4o-mini"
        assert "not exported" in result.output


class TestCliInstallHookInputValidation:
    """Values interpolated into the generated hook script are validated."""

    def _git_repo(self, temp_dir):
        (Path(temp_dir) / ".git" / "hooks").mkdir(parents=True)
        return temp_dir

    def test_shell_metacharacters_in_engines_are_rejected(self, temp_dir):
        repo = self._git_repo(temp_dir)
        result = runner.invoke(
            app,
            ["install-hook", "--git-dir", repo, "--engines", "--regex; rm -rf /"],
            catch_exceptions=False,
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert not (Path(repo) / ".git" / "hooks" / "pre-commit").exists()

    def test_hook_type_with_path_separator_is_rejected(self, temp_dir):
        repo = self._git_repo(temp_dir)
        result = runner.invoke(
            app,
            ["install-hook", "--git-dir", repo, "--hook-type", "../evil"],
            catch_exceptions=False,
        )
        assert result.exit_code == constants.EXIT_INVALID_ARGUMENTS
        assert not (Path(repo) / "evil").exists()

    def test_valid_engines_are_quoted_per_token(self, temp_dir):
        repo = self._git_repo(temp_dir)
        result = runner.invoke(
            app,
            [
                "install-hook",
                "--git-dir",
                repo,
                "--force",
                "--engines",
                "--regex --spacy-model de_core_news_sm",
            ],
            catch_exceptions=False,
        )
        assert result.exit_code == 0, result.output
        script = (Path(repo) / ".git" / "hooks" / "pre-commit").read_text()
        assert "--regex --spacy-model de_core_news_sm" in script


class TestCliStatisticsPrivacy:
    def _scan(self, temp_dir, *extra):
        (Path(temp_dir) / "doc.txt").write_text("Mail: user@example.com")
        out_dir = Path(temp_dir) / "out"
        result = runner.invoke(
            app,
            [
                "scan",
                temp_dir,
                "--regex",
                "--quiet",
                "--statistics-mode",
                "--output-dir",
                str(out_dir),
                "--outname",
                "stats",
                *extra,
            ],
            catch_exceptions=False,
        )
        assert result.exit_code == 0, result.output
        stats_files = list(out_dir.glob("*stats_statistics.json"))
        assert len(stats_files) == 1
        return json.loads(stats_files[0].read_text())

    def test_strict_statistics_do_not_record_the_scan_path(self, temp_dir):
        payload = self._scan(temp_dir, "--statistics-strict")
        assert payload["metadata"]["statistics_strict"] is True
        assert payload["metadata"]["scan_path"] is None
        assert temp_dir not in json.dumps(payload)

    def test_non_strict_statistics_keep_the_scan_path(self, temp_dir):
        payload = self._scan(temp_dir)
        assert payload["metadata"]["scan_path"] == temp_dir


class TestCliServeOptions:
    def test_api_key_flag_warns_and_proxy_flag_is_forwarded(self, monkeypatch):
        from pbd_toolkit.api import server

        captured: dict[str, list[str]] = {}
        monkeypatch.setattr(
            server, "main", lambda argv: captured.setdefault("argv", argv)
        )
        result = runner.invoke(
            app,
            ["serve", "--api-key", "k", "--trust-proxy-headers"],
            catch_exceptions=False,
        )
        assert result.exit_code == 0, result.output
        assert "deprecated" in result.output.lower()
        assert "--trust-proxy-headers" in captured["argv"]
        assert "--api-key" in captured["argv"]
