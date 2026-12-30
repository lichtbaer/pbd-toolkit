"""Tests for scripts/update_catalog.py, the i18n drift gate that CI runs.

The script's globals (ROOT, LOCALES, POT, SOURCES) are redirected to a tiny
throw-away project under ``tmp_path`` so the tests do not depend on the
repository's real catalog and cannot modify it.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

pytest.importorskip("babel")

uc = importlib.import_module("scripts.update_catalog")

_POT_HEADER = """\
msgid ""
msgstr ""
"Project-Id-Version: pbd-toolkit VERSION\\n"
"Content-Type: text/plain; charset=utf-8\\n"
"Content-Transfer-Encoding: 8bit\\n"

"""


def _write_po(path: Path, entries: dict[str, str], fuzzy: set[str] = frozenset()):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = _POT_HEADER
    for msgid, msgstr in entries.items():
        if msgid in fuzzy:
            body += "#, fuzzy\n"
        body += f'msgid "{msgid}"\nmsgstr "{msgstr}"\n\n'
    path.write_text(body, encoding="utf-8")


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A minimal project with one source file and matching de/en catalogs."""
    root = tmp_path / "proj"
    (root / "app").mkdir(parents=True)
    source = root / "app" / "main.py"
    source.write_text('_("Hello")\ntranslate_func("Bye")\n')

    locales = root / "locales"
    _write_po(locales / "base.pot", {"Bye": "", "Hello": ""})
    _write_po(
        locales / "de" / "LC_MESSAGES" / "base.po", {"Bye": "Tschüss", "Hello": "Hallo"}
    )
    _write_po(
        locales / "en" / "LC_MESSAGES" / "base.po", {"Bye": "Bye", "Hello": "Hello"}
    )

    monkeypatch.setattr(uc, "ROOT", root)
    monkeypatch.setattr(uc, "LOCALES", locales)
    monkeypatch.setattr(uc, "POT", locales / "base.pot")
    monkeypatch.setattr(uc, "SOURCES", ["app/main.py"])
    from babel.messages.mofile import write_mo
    from babel.messages.pofile import read_po

    for po in locales.glob("*/LC_MESSAGES/base.po"):
        with po.open("rb") as source, po.with_suffix(".mo").open("wb") as target:
            write_mo(target, read_po(source))
    return root


class TestCheck:
    def test_passes_when_catalog_matches_source(self, project, capsys):
        uc.check()
        assert "i18n catalog check passed" in capsys.readouterr().out

    def test_fails_on_new_string_in_source(self, project, capsys):
        (project / "app" / "main.py").write_text('_("Hello")\n_("Bye")\n_("New one")\n')
        with pytest.raises(SystemExit) as excinfo:
            uc.check()
        assert excinfo.value.code == 1
        err = capsys.readouterr().err
        assert "New strings not yet extracted" in err
        assert "'New one'" in err

    def test_fails_on_stale_string_in_catalog(self, project, capsys):
        (project / "app" / "main.py").write_text('_("Hello")\n')  # 'Bye' removed
        with pytest.raises(SystemExit):
            uc.check()
        err = capsys.readouterr().err
        assert "Stale strings" in err
        assert "'Bye'" in err

    def test_fails_on_untranslated_entry(self, project, capsys):
        _write_po(
            project / "locales" / "de" / "LC_MESSAGES" / "base.po",
            {"Bye": "", "Hello": "Hallo"},
        )
        with pytest.raises(SystemExit):
            uc.check()
        err = capsys.readouterr().err
        assert "Untranslated/fuzzy entries" in err
        assert "de" in err

    def test_fails_on_fuzzy_entry(self, project, capsys):
        _write_po(
            project / "locales" / "en" / "LC_MESSAGES" / "base.po",
            {"Bye": "Bye", "Hello": "Hello"},
            fuzzy={"Hello"},
        )
        with pytest.raises(SystemExit):
            uc.check()
        assert "Untranslated/fuzzy" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "line",
        [
            'typer.echo("New English text")',
            'typer.echo(f"Result: {count}")',
            'typer.echo(message="Hello {}".format(name))',
            'typer.confirm("Really?")',
            'exit_with_error("Invalid scan path", 2)',
            'logger.warning("New warning: %s", reason)',
            'typer.secho("Warning" + detail)',
            'translate_func(f"Error: {error}")',
        ],
    )
    def test_rejects_output_bypassing_extraction(self, project, line):
        (project / "app/main.py").write_text(line)
        with pytest.raises(SystemExit, match="untranslated|after translation"):
            uc.check()

    def test_implicit_help_and_deferred_messages(self, project):
        (project / "app/main.py").write_text(
            '@app.command()\ndef scan(x=typer.Option(help="Description")):\n'
            '    """Summary.\n\n    Example."""\n'
            """    typer.echo(f"{context._('Label')} {x}")\n"""
            '    return N_("Deferred")\n'
        )
        assert uc.source_ids() == {
            "Summary.\n\nExample.",
            "Label",
            "Description",
            "Deferred",
        }

    def test_checks_missing_po_entries(self, project):
        _write_po(project / "locales/de/LC_MESSAGES/base.po", {"Bye": "Tschüss"})
        with pytest.raises(SystemExit):
            uc.check()

    def test_checks_compiled_translations(self, project):
        _write_po(
            project / "locales/de/LC_MESSAGES/base.po",
            {"Bye": "Tschüss", "Hello": "Servus"},
        )
        with pytest.raises(SystemExit, match="Outdated compiled catalog"):
            uc.check()

    def test_rejects_missing_format_placeholders(self, project):
        (project / "app/main.py").write_text('_("Welcome {}")')
        _write_po(project / "locales/base.pot", {"Welcome {}": ""})
        _write_po(
            project / "locales/de/LC_MESSAGES/base.po", {"Welcome {}": "Willkommen"}
        )
        with pytest.raises(SystemExit, match="Changed placeholders"):
            uc.check()


class TestFillAndCompile:
    def test_fill_en_copies_msgid_and_clears_fuzzy(self, project):
        po = project / "locales" / "en" / "LC_MESSAGES" / "base.po"
        _write_po(po, {"Bye": "", "Hello": "old"}, fuzzy={"Hello"})
        uc.fill_en()
        from babel.messages.pofile import read_po

        with open(po, "rb") as f:
            catalog = read_po(f, locale="en")
        entries = {m.id: (m.string, "fuzzy" in m.flags) for m in catalog if m.id}
        assert entries == {"Bye": ("Bye", False), "Hello": ("Hello", False)}

    def test_fill_de_applies_table_and_reports_missing(
        self, project, monkeypatch, capsys
    ):
        scripts_dir = project / "scripts"
        scripts_dir.mkdir()
        (scripts_dir / "_i18n_de_translations.py").write_text(
            'DE_TRANSLATIONS = {"Hello": "Hallo!"}\n'
        )
        # fill_de imports the table from ROOT/scripts by inserting it on sys.path;
        # make sure the repository's own table is not picked up instead, and
        # restore sys.path afterwards so the temp dir does not leak into later tests.
        monkeypatch.setattr(sys, "path", list(sys.path))
        monkeypatch.delitem(sys.modules, "_i18n_de_translations", raising=False)
        with pytest.raises(SystemExit):
            uc.fill_de()  # 'Bye' has no translation in the table
        assert "'Bye'" in capsys.readouterr().err

        (scripts_dir / "_i18n_de_translations.py").write_text(
            'DE_TRANSLATIONS = {"Hello": "Hallo!", "Bye": "Ciao"}\n'
        )
        monkeypatch.delitem(sys.modules, "_i18n_de_translations", raising=False)
        uc.fill_de()
        text = (project / "locales" / "de" / "LC_MESSAGES" / "base.po").read_text()
        assert 'msgstr "Hallo!"' in text
        assert 'msgstr "Ciao"' in text

    def test_extract_update_compile_roundtrip(self, project):
        uc.extract()
        pot = (project / "locales" / "base.pot").read_text()
        assert 'msgid "Hello"' in pot and 'msgid "Bye"' in pot
        uc.update()
        uc.compile_catalogs()
        for lang in ("de", "en"):
            assert (project / "locales" / lang / "LC_MESSAGES" / "base.mo").exists()
        uc.check()
