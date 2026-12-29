"""Tests for CLI internationalization (pbd_toolkit.core.i18n + LANGUAGE-driven CLI output)."""

import os

import pytest
from typer.testing import CliRunner

from pbd_toolkit.core import i18n
from pbd_toolkit.core.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _clean_language_env():
    """Ensure LANGUAGE doesn't leak between tests."""
    original = os.environ.get("LANGUAGE")
    yield
    if original is None:
        os.environ.pop("LANGUAGE", None)
    else:
        os.environ["LANGUAGE"] = original


class TestResolveLanguage:
    def test_explicit_de(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "de")
        assert i18n.resolve_language() == "de"

    def test_explicit_en(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "en")
        assert i18n.resolve_language() == "en"

    def test_unset_falls_back_to_english(self, monkeypatch):
        monkeypatch.delenv("LANGUAGE", raising=False)
        assert i18n.resolve_language() == "en"

    def test_unsupported_locale_falls_back_to_english(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "fr")
        assert i18n.resolve_language() == "en"

    def test_empty_string_falls_back_to_english(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "")
        assert i18n.resolve_language() == "en"


class TestGetTranslator:
    def test_german_translates_known_string(self):
        translate = i18n.get_translator("de")
        assert translate("Aborted.") == "Abgebrochen."

    def test_english_is_identity_for_known_string(self):
        translate = i18n.get_translator("en")
        assert translate("Aborted.") == "Aborted."

    def test_unknown_string_passes_through_untranslated(self):
        translate = i18n.get_translator("de")
        assert translate("Not in any catalog") == "Not in any catalog"


class TestCliLanguageSnapshots:
    """Snapshot a few CLI error paths under LANGUAGE=de / LANGUAGE=en."""

    def test_scan_missing_path_de(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "de")
        result = runner.invoke(app, ["scan", "/does/not/exist"])
        assert "Scan-Pfad existiert nicht: /does/not/exist" in result.output

    def test_scan_missing_path_en(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "en")
        result = runner.invoke(app, ["scan", "/does/not/exist"])
        assert "Scan path does not exist: /does/not/exist" in result.output

    def test_test_pattern_no_findings_de(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "de")
        result = runner.invoke(app, ["test-pattern", "--text", "nothing to see here"])
        assert "Keine PII im angegebenen Text erkannt." in result.output

    def test_test_pattern_no_findings_en(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "en")
        result = runner.invoke(app, ["test-pattern", "--text", "nothing to see here"])
        assert "No PII detected in the provided text." in result.output

    def test_query_missing_index_de(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "de")
        result = runner.invoke(app, ["query", "/no/such/index", "some text"])
        assert "Index-Metadatendatei nicht gefunden" in result.output

    def test_query_missing_index_en(self, monkeypatch):
        monkeypatch.setenv("LANGUAGE", "en")
        result = runner.invoke(app, ["query", "/no/such/index", "some text"])
        assert "Index metadata file not found" in result.output


def test_help_uses_invocation_language_without_mutating_the_app():
    english = runner.invoke(app, ["scan", "--help"], env={"LANGUAGE": "en"})
    german = runner.invoke(app, ["scan", "--help"], env={"LANGUAGE": "de"})
    fallback = runner.invoke(app, ["scan", "--help"], env={"LANGUAGE": "fr"})
    assert english.exit_code == german.exit_code == fallback.exit_code == 0
    assert "Use regular" in english.output
    assert fallback.output == english.output
    assert "Aufruf:" in german.output and "Argumente:" in german.output
    assert "Reguläre Ausdrücke" in german.output
    assert "Mindestens eine Erkennungsmethode" in german.output
    assert "--regex" in german.output and "--no-structured-validation" in german.output
    assert "[Standard:" in german.output
    assert "Use regular" not in german.output
    assert "[default:" not in german.output


def test_all_commands_have_localized_help():
    root = runner.invoke(app, ["--help"], env={"LANGUAGE": "de"})
    assert root.exit_code == 0 and "Befehle:" in root.output
    assert "Verzeichnisse nach personenbezogenen Daten durchsuchen" in root.output
    for command in app.registered_commands:
        name = command.name or command.callback.__name__.replace("_", "-")
        help_page = runner.invoke(app, [name, "--help"], env={"LANGUAGE": "de"})
        assert help_page.exit_code == 0, name
        assert "Diese Hilfe anzeigen und beenden." in help_page.output, name
        assert "Optionen:" in help_page.output, name
        assert "[bold]" not in help_page.output
        assert "Examples:" not in help_page.output
        assert "Show this message" not in help_page.output
        assert "[required]" not in help_page.output
        assert "[default:" not in help_page.output
        assert command.callback.__doc__.splitlines()[0] not in help_page.output


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["scan", "--jobs", "wrong"], "Ungültiger Wert für --jobs"),
        (["scan", "--not-an-option"], "Unbekannte Option"),
        (["query"], "Fehlender Parameter"),
        (["scan", "--profile", "unknown"], "Unbekanntes Profil"),
        (
            ["scan", "--config", "missing-config-98.json"],
            "Konfigurationsdatei nicht gefunden",
        ),
        (["scan", "--image-raw-size", "bad"], "BREITExHÖHE"),
    ],
)
def test_localized_failure_preserves_exit_code(args, message):
    german = runner.invoke(app, args, env={"LANGUAGE": "de"})
    english = runner.invoke(app, args, env={"LANGUAGE": "en"})
    assert german.exit_code == english.exit_code != 0
    assert message in german.output
    assert message not in english.output


@pytest.mark.parametrize(
    ("language", "summary", "risk", "notice"),
    [
        (
            "de",
            "Analyse-Zusammenfassung",
            "MITTEL",
            "Die Suche mit regulären Ausdrücken ist aktiviert.",
        ),
        ("en", "Analysis Summary", "MEDIUM", "Regex-based search is active."),
    ],
)
def test_scan_localizes_summary_and_log_but_not_findings(
    tmp_path, language, summary, risk, notice
):
    import json

    source = tmp_path / "input"
    source.mkdir()
    (source / "sample.txt").write_text("person@example.org\n", encoding="utf-8")
    output = tmp_path / "reports"
    result = runner.invoke(
        app,
        [
            "scan",
            str(source),
            "--regex",
            "--format",
            "json",
            "--jobs",
            "1",
            "--output-dir",
            str(output),
        ],
        env={"LANGUAGE": language},
    )
    assert result.exit_code == 0, result.output
    assert summary in result.stdout and risk in result.stdout
    assert notice in next(output.glob("*_log.txt")).read_text(encoding="utf-8")
    report = json.loads(
        next(output.glob("*_findings.json")).read_text(encoding="utf-8")
    )
    assert report["metadata"]["matches_found"] == 1
    assert report["findings"][0]["severity"] == "MEDIUM"
    assert report["findings"][0]["text"] == "person@example.org"


def test_evaluate_localizes_human_output_and_keeps_json_stable(tmp_path):
    import json

    dataset = tmp_path / "dataset.json"
    dataset.write_text('[{"text": "nothing here"}]')
    args = ["evaluate", str(dataset)]
    human = runner.invoke(app, args, env={"LANGUAGE": "de"})
    assert human.exit_code == 0
    assert "Datensatz" in human.output and "Makro-F1" in human.output
    reports = [
        runner.invoke(app, [*args, "--format", "json"], env={"LANGUAGE": language})
        for language in ("de", "en")
    ]
    assert [r.exit_code for r in reports] == [0, 0]
    assert json.loads(reports[0].stdout) == json.loads(reports[1].stdout)


def test_unavailable_engine_explains_the_failure_in_german(tmp_path, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "spacy", None)
    output = tmp_path / "out"
    result = runner.invoke(
        app,
        ["scan", str(tmp_path), "--spacy-ner", "--output-dir", str(output)],
        env={"LANGUAGE": "de"},
    )
    assert result.exit_code == 4
    assert "spaCy ist nicht installiert" in result.stderr
    assert "Angeforderte Erkennungsmethoden nicht verfügbar" in result.stderr
    assert "Der Scan wurde nicht gestartet." in result.stderr
    assert not list(output.glob("*_findings.*"))
