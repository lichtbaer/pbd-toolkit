"""The worker and direct match paths must agree on every rule and offset."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
import yaml

from pbd_toolkit.core.config import Config
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.core.matches import PiiMatchContainer
from pbd_toolkit.core.regex_rules import compile_regex_rules
from pbd_toolkit.core.regex_runtime import regex_session


@regex_session()
def _assert_hits(pattern, text, expected, whitelist=()):
    engine = RegexEngine(Config(use_regex=True, regex_pattern=pattern))
    results = engine.detect(text)
    if not whitelist:
        assert [(r.entity_type, r.text, r.offset) for r in results] == expected

    worker = PiiMatchContainer(whitelist=list(whitelist))
    worker.add_detection_results(results, "sample.txt", source_text=text)
    direct = PiiMatchContainer(whitelist=list(whitelist))
    for match in pattern.finditer(text):
        direct.add_matches_regex(match, "sample.txt")

    for container in (worker, direct):
        assert [
            (m.type, m.text, m.char_offset) for m in container.pii_matches
        ] == expected


def test_inner_capture_does_not_shift_subsequent_rules():
    pattern = compile_regex_rules(
        [
            {"label": "A", "expression": "A(B)", "regex_compiled_pos": 0},
            {"label": "B", "expression": "BCD", "regex_compiled_pos": 1},
            {"label": "C", "expression": "XYZ", "regex_compiled_pos": 2},
        ]
    )
    _assert_hits(
        pattern,
        "AB BCD XYZ BCD",
        [("A", "AB", 0), ("B", "BCD", 3), ("C", "XYZ", 7), ("B", "BCD", 11)],
    )
    _assert_hits(pattern, "no hits", [])


@pytest.mark.parametrize("suffix", ["json", "yaml"])
def test_custom_rules_keep_named_backreferences_flags_and_unicode(tmp_path, suffix):
    rules = [
        {
            "label": "Prüf-Paar",
            "expression": r"(?i)(?P<tag>ü)(?:-)(?P=tag)",
            "regex_compiled_pos": 1,
        },
        {"label": "code", "expression": r"(?-i:ID)-(\d+)", "regex_compiled_pos": 0},
    ]
    content = (
        json.dumps(rules) if suffix == "json" else yaml.safe_dump({"patterns": rules})
    )
    path = tmp_path / f"patterns.{suffix}"
    path.write_text(content, encoding="utf-8")
    pattern = compile_regex_rules(RegexEngine.load_custom_patterns(str(path)))
    text = "🧾 Ü-ü id-01 ID-42"
    _assert_hits(pattern, text, [("Prüf-Paar", "Ü-ü", 2), ("code", "ID-42", 12)])
    _assert_hits(pattern, text, [("code", "ID-42", 12)], whitelist=("Ü-ü",))


def test_duplicate_labels_and_empty_lookahead_keep_all_nonempty_matches():
    pattern = compile_regex_rules(
        [{"label": "token", "expression": expr} for expr in ("(?=AB)", "AB", "CD")]
    )
    _assert_hits(pattern, "ABCD", [("token", "AB", 0), ("token", "CD", 2)])


def test_repeated_label_preserves_rule_specific_checksums():
    pattern = compile_regex_rules(
        [
            {"label": "payment", "expression": r"DE(\d{20})", "validation": "iban"},
            {"label": "payment", "expression": r"\b\d{16}\b", "validation": "luhn"},
        ]
    )
    _assert_hits(
        pattern,
        "DE09000000000000000001 DE09000000000000000002 4111111111111111 4111111111111112",
        [("payment", "DE09000000000000000001", 0), ("payment", "4111111111111111", 46)],
    )


@pytest.mark.parametrize("first,second", [("AB", "ABC"), ("ABC", "AB")])
def test_leftmost_then_first_rule_wins_without_overlapping(first, second):
    # B has highest priority, but starts later inside ABC. At the same start,
    # rule order determines whether the shorter or longer alternative wins.
    pattern = compile_regex_rules(
        [{"label": word, "expression": word} for word in ("B", first, second)]
    )
    _assert_hits(pattern, "ABC B", [(first, first, 0), ("B", "B", 4)])


def test_identical_expressions_are_isolated_across_concurrent_scans():
    ready = Barrier(2, timeout=10)

    def scan(label):
        pattern = compile_regex_rules([{"label": label, "expression": r"X(\d+)"}])
        ready.wait()  # Ensure both patterns exist before either scan starts.
        _assert_hits(pattern, "X42", [(label, "X42", 0)])

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(scan, ("red", "blue")))


def test_pattern_replacement_updates_labels_and_validation_together():
    first = compile_regex_rules([{"label": "A", "expression": "x"}])
    engine = RegexEngine(Config(use_regex=True, regex_pattern=first))
    engine.pattern = compile_regex_rules(
        [{"label": "B", "expression": r"\d{16}", "validation": "luhn"}]
    )
    results = engine.detect("4111111111111112 4111111111111111")
    assert [(r.entity_type, r.text) for r in results] == [("B", "4111111111111111")]


def test_wrapper_names_are_deterministic_across_reordering_and_inner_captures():
    repeated = {"expression": "A", "label": "id / № 2"}
    other = {"expression": "B", "label": "id"}
    original = compile_regex_rules([repeated, other, repeated])
    changed = compile_regex_rules([other, {**repeated, "expression": "(A)"}, repeated])
    assert len(original.groupindex) == len(changed.groupindex) == 3
    assert set(original.groupindex) == set(changed.groupindex)
    assert original.search("B").lastgroup == changed.search("B").lastgroup
    _assert_hits(changed, "AB", [("id / № 2", "A", 0), ("id", "B", 1)])


@pytest.mark.parametrize(
    ("expression", "error"),
    [
        ("(", "invalid regex"),
        ("A{4294967296}", "invalid regex"),
        (r"(?P<_pbd_abc>A)", "reserved"),
        (r"(y)\1", "numeric"),
        (r"(y)?(?(1)b|c)", "numeric"),
        (r"(x)?(?(+1)y|z)", "numeric"),
        (r"(x)?(?( 1)y|z)", "numeric"),
        ("(?x) # [\n" + r"(a)(b)\2[z]", "numeric"),
        (r"(?P=external)", "invalid regex"),
    ],
)
def test_problematic_rules_fail_before_scanning(expression, error):
    with pytest.raises(ValueError, match=rf"regex\[1\] 'bad'.*{error}"):
        compile_regex_rules(
            [
                {"label": "ok", "expression": "(?P<external>x)"},
                {"label": "bad", "expression": expression},
            ]
        )


def test_literal_escapes_named_conditions_and_branch_scoped_flags():
    pattern = compile_regex_rules(
        [
            {"label": "slash", "expression": r"\\1"},
            {"label": "octal", "expression": r"[\1]\141"},
            {"label": "pair", "expression": r"(?P<lead>ü)?(?(lead)A|B)"},
            {"label": "lines", "expression": "(?m)(?x)^start # inline comment"},
            {"label": "one_line", "expression": "^end"},
        ]
    )
    _assert_hits(
        pattern,
        "\\1 \x01a üA B\nstart\nend",
        [
            ("slash", "\\1", 0),
            ("octal", "\x01a", 3),
            ("pair", "üA", 6),
            ("pair", "B", 9),
            ("lines", "start", 11),
        ],
    )


def test_rule_metadata_is_part_of_incremental_cache_key():
    from pbd_toolkit.core.scan_cache import scan_fingerprint

    def fingerprint(**fields):
        pattern = compile_regex_rules([{"label": "A", "expression": r"\d+", **fields}])
        return scan_fingerprint(Config(use_regex=True, regex_pattern=pattern))

    assert fingerprint() == fingerprint(regex_compiled_pos=7)
    assert (
        len({fingerprint(), fingerprint(label="B"), fingerprint(validation="luhn")})
        == 3
    )


def test_reloading_invalid_rules_clears_pattern_and_fails_only_regex_scans(monkeypatch):
    from pbd_toolkit.core.scan_options import ScanOptions

    config = Config(use_regex=True)
    config._load_regex_pattern()
    assert config.regex_pattern is not None
    monkeypatch.setattr(
        "pbd_toolkit.core.config.load_config_types", lambda: {"regex": []}
    )
    with pytest.raises(ValueError, match="non-empty"):
        config._load_regex_pattern()
    assert config.regex_pattern is None
    assert Config.from_options(ScanOptions(regex=False)).regex_pattern is None


def test_pattern_command_cannot_report_success_for_uncompilable_rules(monkeypatch):
    from typer.testing import CliRunner

    from pbd_toolkit.core import constants
    from pbd_toolkit.core.cli import app

    monkeypatch.setattr(
        "pbd_toolkit.core.config.load_config_types",
        lambda: {"regex": [{"label": "broken", "expression": "("}]},
    )
    result = CliRunner().invoke(
        app, ["test-pattern", "--text", "ABC", "--format", "json"]
    )
    assert result.exit_code == constants.EXIT_CONFIGURATION_ERROR
    assert "regex[0] 'broken': invalid regex" in result.output


def test_pattern_command_handles_broken_json_before_engine_imports():
    from pbd_toolkit.core import constants

    # Already-imported engines would mask access to the config at import time.
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from json import JSONDecodeError
from unittest.mock import patch
with patch("pbd_toolkit.core.resources.load_config_types", side_effect=JSONDecodeError("broken", "", 0)):
    from pbd_toolkit.core.cli import app
    app(["test-pattern", "--text", "ABC", "--format", "json"])
""",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == constants.EXIT_CONFIGURATION_ERROR
    assert "Failed to load regex rules" in result.stderr
