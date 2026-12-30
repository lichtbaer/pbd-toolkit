#!/usr/bin/env python3
"""Regenerate pbd_toolkit/locales/base.pot and update the de/en catalogs from source.

Usage:
    python scripts/update_catalog.py extract   # re-extract base.pot from source
    python scripts/update_catalog.py update     # merge base.pot into de/en .po
    python scripts/update_catalog.py fill-de    # apply scripts/_i18n_de_translations.py
    python scripts/update_catalog.py fill-en    # set msgstr = msgid for the English catalog
    python scripts/update_catalog.py compile    # compile de/en .po -> .mo
    python scripts/update_catalog.py check      # fail if the catalog is stale or incomplete
"""

import ast
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from string import Formatter

ROOT = Path(__file__).resolve().parent.parent
LOCALES = ROOT / "pbd_toolkit" / "locales"
POT = LOCALES / "base.pot"
# Discover command modules and their Typer parameter declarations without importing them.
SOURCES = [
    *(
        path.relative_to(ROOT).as_posix()
        for path in sorted((ROOT / "pbd_toolkit/core/cli").glob("*.py"))
    ),
    "pbd_toolkit/core/config.py",
    "pbd_toolkit/core/config_loader.py",
    "pbd_toolkit/core/llm_endpoints.py",
    "pbd_toolkit/core/profiles.py",
    "pbd_toolkit/core/scan_options.py",
    "pbd_toolkit/eval/dataset.py",
    "pbd_toolkit/eval/extraction.py",
    "pbd_toolkit/eval/runner.py",
    "pbd_toolkit/core/doctor.py",
    "pbd_toolkit/core/engines/llm_retry.py",
    "pbd_toolkit/core/engines/pydantic_ai_engine.py",
    "pbd_toolkit/core/engines/registry.py",
    "pbd_toolkit/core/engines/spacy_engine.py",
    "pbd_toolkit/core/engines/vector_engine.py",
    "pbd_toolkit/core/i18n.py",
    "pbd_toolkit/core/processor.py",
    "pbd_toolkit/core/regex_rules.py",
    "pbd_toolkit/core/scan_reporting.py",
    "pbd_toolkit/core/scan_runner.py",
    "pbd_toolkit/core/scanner.py",
]


def _raw_text(expr: ast.expr) -> Iterator[str]:
    """Find literal prose in an output expression, ignoring data and formatting."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        yield expr.value
    elif isinstance(expr, ast.JoinedStr):
        for part in expr.values:
            yield from _raw_text(part)
    elif isinstance(expr, ast.FormattedValue):
        yield from _raw_text(expr.value)
    elif isinstance(expr, ast.BinOp):
        yield from _raw_text(expr.left)
        yield from _raw_text(expr.right)
    elif isinstance(expr, ast.IfExp):
        yield from _raw_text(expr.body)
        yield from _raw_text(expr.orelse)
    elif isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
        if expr.func.attr in {"format", "format_map", "strip"}:
            yield from _raw_text(expr.func.value)


def _messages(path: Path) -> Iterator[str]:
    """Read gettext calls and Typer help from source without importing the app."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            if any(
                isinstance(dec, ast.Call) and ast.unparse(dec.func) == "app.command"
                for dec in node.decorator_list
            ):
                if doc := ast.get_docstring(node):
                    yield doc
        if not isinstance(node, ast.Call):
            continue
        name = ast.unparse(node.func)
        if name in {"typer.Typer", "typer.Argument", "typer.Option", "app.command"}:
            for kw in node.keywords:
                if kw.arg in {"help", "short_help", "epilog"}:
                    if not isinstance(kw.value, ast.Constant) or not isinstance(
                        kw.value.value, str
                    ):
                        raise SystemExit(
                            f"{path}:{node.lineno}: expected literal Typer help"
                        )
                    yield kw.value.value
        if (
            name.rsplit(".", 1)[-1] in {"_", "N_", "translate_func", "InputError"}
            and node.args
        ):
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                yield arg.value
            elif isinstance(arg, (ast.JoinedStr, ast.BinOp)):
                raise SystemExit(
                    f"{path}:{node.lineno}: format messages after translation"
                )
        if name in {
            "exit_with_error",
            "typer.echo",
            "typer.secho",
            "typer.confirm",
            "typer.prompt",
        } or name.endswith((".info", ".warning", ".error", ".critical", ".exception")):
            message = (
                node.args[0]
                if node.args
                else next(
                    (k.value for k in node.keywords if k.arg in {"message", "text"}),
                    None,
                )
            )
            if message is not None:
                for text in _raw_text(message):
                    if any(
                        c.isalpha() for c in text.replace("%s", "")
                    ) and text not in {"pbd-toolkit ", "[vector] "}:
                        raise SystemExit(
                            f"{path}:{node.lineno}: untranslated {name} text {text!r}"
                        )


def source_ids() -> set[str]:
    return {msg for source in SOURCES for msg in _messages(ROOT / source) if msg}


def extract() -> None:
    from babel.messages.catalog import Catalog
    from babel.messages.pofile import write_po

    catalog = Catalog(project="pbd-toolkit")
    for msg in sorted(source_ids()):
        catalog.add(msg)
    with POT.open("wb") as target:
        write_po(target, catalog, no_location=True, sort_output=True)


def update() -> None:
    for lang in ("de", "en"):
        subprocess.run(
            [
                sys.executable,
                "-m",
                "babel.messages.frontend",
                "update",
                "--ignore-obsolete",
                "--no-fuzzy-matching",
                "-i",
                str(POT),
                "-d",
                str(LOCALES),
                "-l",
                lang,
                "-D",
                "base",
            ],
            cwd=ROOT,
            check=True,
        )


def fill_de() -> None:
    from babel.messages.pofile import read_po, write_po

    sys.path.insert(0, str(ROOT / "scripts"))
    from _i18n_de_translations import DE_TRANSLATIONS

    po_path = LOCALES / "de" / "LC_MESSAGES" / "base.po"
    with open(po_path, "rb") as f:
        catalog = read_po(f, locale="de")

    missing = []
    for message in catalog:
        if not message.id or not isinstance(message.id, str):
            continue
        translation = DE_TRANSLATIONS.get(message.id)
        if translation is None:
            missing.append(message.id)
            continue
        message.string = translation
        message.flags.discard("fuzzy")

    if missing:
        print("Missing German translations for:", file=sys.stderr)
        for m in missing:
            print(f"  {m!r}", file=sys.stderr)
        sys.exit(1)

    with open(po_path, "wb") as f:
        write_po(f, catalog, sort_output=True)


def fill_en() -> None:
    from babel.messages.pofile import read_po, write_po

    po_path = LOCALES / "en" / "LC_MESSAGES" / "base.po"
    with open(po_path, "rb") as f:
        catalog = read_po(f, locale="en")

    for message in catalog:
        if not message.id:
            continue
        message.string = message.id
        message.flags.discard("fuzzy")

    with open(po_path, "wb") as f:
        write_po(f, catalog, sort_output=True)


def compile_catalogs() -> None:
    for lang in ("de", "en"):
        subprocess.run(
            [
                sys.executable,
                "-m",
                "babel.messages.frontend",
                "compile",
                "-d",
                str(LOCALES),
                "-l",
                lang,
                "-D",
                "base",
            ],
            cwd=ROOT,
            check=True,
        )


def _placeholders(template: str) -> list[tuple[str, str | None, str | None]]:
    return [
        (field, spec, conversion)
        for _, field, spec, conversion in Formatter().parse(template)
        if field is not None
    ]


def check() -> None:
    """Check source, template, translations and the binaries shipped in the wheel."""
    from babel.messages.mofile import read_mo
    from babel.messages.pofile import read_po

    def compare(expected: set[str], actual: set[str], path: Path) -> None:
        if expected != actual:
            for label, delta in (
                ("New strings not yet extracted into", expected - actual),
                ("Stale strings in", actual - expected),
            ):
                if delta:
                    print(f"{label} {path}:", file=sys.stderr)
                    for msg in sorted(delta):
                        print(f"  {msg!r}", file=sys.stderr)
            sys.exit(1)

    ids = source_ids()
    with POT.open("rb") as f:
        compare(ids, {m.id for m in read_po(f) if m.id}, POT)
    for lang in ("de", "en"):
        po_path = LOCALES / lang / "LC_MESSAGES" / "base.po"
        with po_path.open("rb") as f:
            catalog = read_po(f, locale=lang)
        compare(ids, {m.id for m in catalog if m.id}, po_path)
        bad = [
            m.id
            for m in catalog
            if m.id
            and (
                not m.string
                or "fuzzy" in m.flags
                or (lang == "en" and m.id != m.string)
            )
        ]
        if bad:
            print(f"Untranslated/fuzzy entries in {po_path}: {bad!r}", file=sys.stderr)
            sys.exit(1)
        for msg, errors in catalog.check():
            print(
                f"Invalid translation in {po_path}: {msg.id!r}: {errors}",
                file=sys.stderr,
            )
            sys.exit(1)
        for message in catalog:
            if "python-brace-format" in message.flags:
                if _placeholders(message.id) != _placeholders(message.string):
                    raise SystemExit(
                        f"Changed placeholders in {po_path}: {message.id!r}"
                    )
        binary = po_path.with_suffix(".mo")
        if not binary.is_file():
            raise SystemExit(f"Missing compiled catalog {binary}")
        with binary.open("rb") as f:
            compiled = read_mo(f)
        if {m.id: m.string for m in compiled if m.id} != {
            m.id: m.string for m in catalog if m.id
        }:
            raise SystemExit(
                f"Outdated compiled catalog {binary}. Run update_catalog.py compile."
            )

    print("i18n catalog check passed.")


COMMANDS = {
    "extract": extract,
    "update": update,
    "fill-de": fill_de,
    "fill-en": fill_en,
    "compile": compile_catalogs,
    "check": check,
}


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(2)
    COMMANDS[sys.argv[1]]()
