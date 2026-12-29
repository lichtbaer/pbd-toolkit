"""Real OLE2 regression tests; never contact a server or launch wkhtmltopdf."""

import logging
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import extract_msg
import pytest
from bs4 import BeautifulSoup

from pbd_toolkit.core import skip_counters
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.file_processors import embedded
from pbd_toolkit.file_processors.msg_processor import MsgProcessor
from tests.test_file_processors_edge import _build_msg
from tests.test_mail_attachments import _msg_with_embedded_msg

IBAN = "DE89370400440532013000"  # existing public checksum test vector


@pytest.fixture(autouse=True)
def no_external_io(monkeypatch, tmp_path):
    # Native-library discovery may run ldconfig on the first magic import.
    # Complete that trusted setup before denying I/O during MSG processing,
    # instead of depending on some unrelated test having imported it first.
    try:
        __import__("magic")
    except ImportError:
        pass

    def deny(*args, **kwargs):
        pytest.fail("unexpected network or subprocess")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    # Only the isolated stdlib regex worker is part of detection. MSG
    # extraction still has no subprocess, rendering or network permission.
    popen = subprocess.Popen
    helper = Path(__file__).resolve().parents[1] / "pbd_toolkit/core/_regex_worker.py"

    def guarded_popen(args, *extra, **options):
        if (
            args != (sys.executable, "-I", "-S", str(helper))
            or extra
            or options
            != {
                "stdin": subprocess.PIPE,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.DEVNULL,
            }
        ):
            deny()
        return popen(args, **options)

    monkeypatch.setattr(subprocess, "Popen", guarded_popen)
    tmp = tmp_path / "embedded-temp"
    tmp.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(tmp))
    skip_counters.drain()
    yield tmp
    assert list(tmp.iterdir()) == []
    skip_counters.drain()


def findings(text):
    cfg = Config()
    cfg._load_regex_pattern()
    cfg.use_regex = True
    results = RegexEngine(cfg).detect(text)
    assert all(text[r.offset : r.offset + len(r.text)] == r.text for r in results)
    return {(r.entity_type, r.text) for r in results}


def test_real_headers_html_and_file_attachment_pii(tmp_path, no_external_io):
    path = _build_msg(
        tmp_path / "pii.msg",
        subject="Synthetische Daten",
        body="plain@example.invalid",
        sender_name="Fiktive Testperson",
        sender_email="sender@example.invalid",
        recipients=[
            ("Person A", "to@example.invalid", 1),
            ("Person B", "cc@example.invalid", 2),
            ("Person C", "bcc@example.invalid", 3),
        ],
        html=b'<html><body>html@example.invalid<img src="https://tracking.invalid/pixel"></body></html>',
        attachments=[
            ("name@example.invalid.csv", "test.csv", "Test", f"IBAN\n{IBAN}\n".encode())
        ],
    )
    text = MsgProcessor().extract_text(path)
    hits = findings(text)
    for address in ("plain", "sender", "to", "cc", "bcc", "html"):
        assert ("REGEX_EMAIL", f"{address}@example.invalid") in hits
    assert "name@example.invalid.csv" in text
    assert ("REGEX_IBAN", IBAN) in hits
    assert skip_counters.drain() == {}


def test_native_and_serialized_msg_pii(tmp_path):
    child = tmp_path / "native.msg"
    _msg_with_embedded_msg(child, "child@example.invalid")
    outer = _build_msg(
        tmp_path / "by-value.msg",
        subject="Outer",
        body="outer@example.invalid",
        attachments=[("nested.msg", "nested.msg", "Nested", child.read_bytes())],
    )
    text = MsgProcessor().extract_text(outer)
    assert {
        ("REGEX_EMAIL", "child@example.invalid"),
        ("REGEX_EMAIL", "outer@example.invalid"),
    } <= findings(text)
    assert skip_counters.drain() == {}


def test_nested_skip_becomes_incomplete_scan(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from pbd_toolkit.core import constants
    from pbd_toolkit.core.cli import app

    data = tmp_path / "data"
    data.mkdir()
    _msg_with_embedded_msg(data / "native.msg", "child@example.invalid")
    monkeypatch.setattr(embedded, "_MAX_DEPTH", 0)
    out = tmp_path / "report"
    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(data),
            "--regex",
            "--format",
            "json",
            "--output-dir",
            str(out),
            "--fail-on-incomplete",
            "--quiet",
        ],
    )
    assert result.exit_code == constants.EXIT_SCAN_INCOMPLETE, result.output
    import json

    (report,) = out.rglob("*_findings.json")
    coverage = json.loads(report.read_text())["metadata"]["coverage"]
    assert coverage["complete"] is False
    assert coverage["files"]["partly_scanned"] == 1
    assert "msg_attachment_too_deep" in coverage["partly_scanned_files"][0]["reasons"]


@pytest.mark.parametrize(
    "markup",
    [
        '<img src="https://tracking.invalid/pixel" srcset="https://tracking.invalid/2 2x">',
        '<svg><image xlink:href="https://tracking.invalid/svg" /></svg>',
        '<style>p {background-image:url("https://tracking.invalid/css")}</style>',
        '<p style="background-image:url(https://tracking.invalid/inline)">inline</p>',
        '<img src="http:tracking.invalid/pixel">',
        '<meta http-equiv="refresh" content="0;url=https://tracking.invalid/redirect">',
        '<iframe src="https://tracking.invalid/1"></iframe><iframe src="https://tracking.invalid/2"></iframe>',
    ],
)
def test_upstream_pdf_filter_at_subprocess_boundary(tmp_path, monkeypatch, markup):
    # This API is intentionally NOT used by MsgProcessor. Probe separately.
    # Return bytes as a fake PDF; never run an executable.
    from extract_msg.msg_classes import message_base

    path = _build_msg(
        tmp_path / "safe-probe.msg",
        subject="Probe",
        body="",
        html=f"<html><body><p>visible</p>{markup}</body></html>".encode(),
    )
    observed = []

    def capture(args, *, input, **kwargs):
        observed.append((args, input))
        return SimpleNamespace(returncode=0, stdout=b"FAKE-PDF", stderr=b"")

    monkeypatch.setattr(message_base, "findWk", lambda _: "never-run")
    monkeypatch.setattr(message_base.subprocess, "run", capture)
    msg = extract_msg.Message(path)
    try:
        assert msg.getSavePdfBody(wkAllowExternalFiles=False) == b"FAKE-PDF"
    finally:
        msg.close()
    assert len(observed) == 1
    args, filtered = observed[0]
    assert "--disable-javascript" in args
    assert "--disable-local-file-access" in args
    assert b"tracking.invalid" not in filtered
    soup = BeautifulSoup(filtered, "html.parser")
    assert "visible" in soup.get_text()
    assert not soup.find_all("iframe")
    assert not soup.find_all("meta", attrs={"http-equiv": "refresh"})


def test_html_report_treats_extracted_text_as_data(tmp_path):
    from pbd_toolkit.core.matches import PiiMatch
    from pbd_toolkit.core.writers import HtmlWriter

    # Encoded literal markup can validly survive text extraction. The HTML
    # writer, not the extractor, is the rendering security boundary.
    path = _build_msg(
        tmp_path / "literal.msg",
        subject="Literal",
        body="",
        html=b"<p>&lt;img src='https://tracking.invalid/pixel'&gt;</p>",
    )
    text = MsgProcessor().extract_text(path)
    literal = "<img src='https://tracking.invalid/pixel'>"
    assert literal in text
    report = tmp_path / "out.html"
    writer = HtmlWriter(str(report))
    writer.write_match(PiiMatch(text=literal, file="literal.msg", type="REGEX_EMAIL"))
    writer.finalize()
    soup = BeautifulSoup(report.read_text(encoding="utf-8"), "html.parser")
    assert not soup.find("img", src="https://tracking.invalid/pixel")
    assert any(literal in cell.get_text() for cell in soup.select("td.match-text"))


def test_root_msg_diagnostics_do_not_repeat_exception_or_path(
    tmp_path, mock_config, monkeypatch, caplog
):
    from pbd_toolkit.core.matches import PiiMatchContainer
    from pbd_toolkit.core.processor import TextProcessor
    from pbd_toolkit.core.scanner import FileInfo

    path = tmp_path / "private-path@example.invalid.msg"
    path.write_bytes(b"synthetic invalid file")

    def fail(*args, **kwargs):
        raise ValueError("private-error@example.invalid")

    monkeypatch.setattr(MsgProcessor, "extract_text", fail)
    mock_config.verbose = True
    mock_config.logger = logging.getLogger("test.msg.diagnostics")
    processor = TextProcessor(mock_config, PiiMatchContainer())
    errors = []
    info = FileInfo(path=str(path), extension=".msg", size_mb=0.001)
    with caplog.at_level("DEBUG"):
        outcome = processor.analyse_file(
            info, error_callback=lambda message, file: errors.append((message, file))
        )
    assert outcome.status.value == "failed"
    assert errors and "private-error@example.invalid" not in errors[0][0]
    assert "private-error@example.invalid" not in caplog.text
    assert "private-path@example.invalid" not in caplog.text


def test_msg_with_no_readable_text_is_partial(tmp_path, mock_config, monkeypatch):
    from pbd_toolkit.core.coverage import FileStatus
    from pbd_toolkit.core.matches import PiiMatchContainer
    from pbd_toolkit.core.processor import TextProcessor
    from pbd_toolkit.core.scanner import FileInfo

    path = tmp_path / "empty.msg"
    path.touch()

    def unreadable(*args, **kwargs):
        skip_counters.record_skip("msg_body_unreadable")
        return ""

    monkeypatch.setattr(MsgProcessor, "extract_text", unreadable)
    processor = TextProcessor(mock_config, PiiMatchContainer())
    outcome = processor.analyse_file(
        FileInfo(path=str(path), extension=".msg", size_mb=0)
    )
    assert outcome.status is FileStatus.PARTIAL
    assert "msg_body_unreadable" in outcome.reasons


def _private_message(tmp_path, extension=".msg"):
    data = tmp_path / "data"
    data.mkdir()
    path = data / f"private-source@example.invalid{extension}"
    _build_msg(
        path,
        subject="private-header@example.invalid",
        body="private-body@example.invalid",
        attachments=[
            (
                "private-attachment@example.invalid.csv",
                "test.csv",
                "Fixture",
                b"email\nprivate-payload@example.invalid\n",
            )
        ],
    )
    return data, path


def _assert_private_logs(config):
    records = config.logger.handlers[0].records
    messages = "\n".join(record.getMessage() for record in records)
    assert "private-" not in messages
    assert any("<MSG>" in record.getMessage() for record in records)
    assert not any(record.exc_info for record in records)


@pytest.mark.parametrize("extension", [".msg", ".opaque"])
def test_successful_verbose_scan_keeps_pii_in_findings_only(
    tmp_path, make_config, extension
):
    from pbd_toolkit.core.scan_runner import ScanRequest, ScanRunner

    data, path = _private_message(tmp_path, extension)
    config = make_config(path=str(data), use_regex=True, verbose=True)
    config._load_regex_pattern()
    # Simulate type-based dispatch for an unusual extension, using the real
    # MSG reader. Neither scanner nor text diagnostics may rely on the suffix.
    registry = SimpleNamespace(get_processor=lambda *args: MsgProcessor())
    result = ScanRunner().run(
        ScanRequest(
            config=config,
            logger=config.logger,
            file_processor_registry=registry,
        )
    )
    assert result.coverage.is_complete
    hits = {m.text for m in result.matches_by_file[str(path)]}
    assert {
        "private-header@example.invalid",
        "private-body@example.invalid",
        "private-payload@example.invalid",
    } <= hits
    _assert_private_logs(config)


@pytest.mark.parametrize("verbose", [False, True])
def test_msg_engine_error_logs_omit_exception_chain_and_keep_other_findings(
    tmp_path, make_config, verbose
):
    from pbd_toolkit.core.engines import EngineRegistry
    from pbd_toolkit.core.exceptions import EngineError
    from pbd_toolkit.core.scan_runner import ScanRequest, ScanRunner

    class BrokenEngine:
        name = "spacy-ner"
        thread_safe = True

        def __init__(self, config):
            pass

        def is_available(self):
            return True

        def detect(self, text, labels=None):
            raise EngineError("private-error@example.invalid") from ValueError(
                "private-cause@example.invalid"
            )

    data, path = _private_message(tmp_path)
    config = make_config(
        path=str(data), use_regex=True, use_spacy_ner=True, verbose=verbose
    )
    config._load_regex_pattern()
    with EngineRegistry.isolated():
        EngineRegistry.register("spacy-ner", BrokenEngine)
        result = ScanRunner().run(ScanRequest(config=config, logger=config.logger))
    assert result.errors == {"spacy-ner error: ValueError": [str(path)]}
    assert result.matches_by_file[str(path)]
    assert not result.coverage.is_complete
    _assert_private_logs(config)


def test_msg_timeout_log_keeps_path_out_of_diagnostics(
    tmp_path, make_config, monkeypatch
):
    import time

    from pbd_toolkit.core import processor as processor_module
    from pbd_toolkit.core.processor import _TIMEOUT_ERROR
    from pbd_toolkit.core.scan_runner import ScanRequest, ScanRunner

    data, path = _private_message(tmp_path)
    config = make_config(
        path=str(data), use_regex=True, verbose=True, max_processing_time_seconds=1
    )
    config._load_regex_pattern()
    clock = iter(range(0, 100000, 100))
    # Keep asyncio/AnyIO clocks in other tests untouched by this simulation.
    monkeypatch.setattr(
        processor_module,
        "time",
        SimpleNamespace(
            monotonic=lambda: next(clock),
            time=time.time,
            perf_counter=time.perf_counter,
        ),
    )
    result = ScanRunner().run(ScanRequest(config=config, logger=config.logger))
    assert result.errors == {_TIMEOUT_ERROR: [str(path)]}
    assert not result.coverage.is_complete
    _assert_private_logs(config)


def test_verbose_cli_logs_are_private_but_json_keeps_findings(tmp_path):
    import json

    from typer.testing import CliRunner

    from pbd_toolkit.core.cli import app

    data, path = _private_message(tmp_path)
    out = tmp_path / "reports"
    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(data),
            "--regex",
            "--verbose",
            "--format",
            "json",
            "--output-dir",
            str(out),
            "--fail-on-incomplete",
        ],
    )
    assert result.exit_code == 0, result.output
    (log,) = out.rglob("*_log.txt")
    assert "private-" not in log.read_text()
    (report,) = out.rglob("*_findings.json")
    content = json.loads(report.read_text())
    assert content["metadata"]["coverage"]["complete"] is True
    assert str(path) in report.read_text()
    assert "private-payload@example.invalid" in report.read_text()


@pytest.mark.parametrize("budget", ["count", "bytes"])
def test_real_mixed_msg_tree_shares_root_budget_and_keeps_good_sibling(
    tmp_path, monkeypatch, budget
):
    from pbd_toolkit.file_processors.msg_layout import MsgLayout

    native = tmp_path / "native.msg"
    _msg_with_embedded_msg(native, "native@example.invalid")
    outer = _build_msg(
        tmp_path / "mixed.msg",
        subject="Fixture",
        body="outer@example.invalid",
        attachments=[
            ("child.msg", "child.msg", "Nested", native.read_bytes()),
            ("good.csv", "good.csv", "Good", b"email\nsibling@example.invalid\n"),
            ("last.csv", "last.csv", "Last", b"email\nomitted@example.invalid\n"),
        ],
    )
    if budget == "count":
        monkeypatch.setattr(embedded, "_MAX_ROOT_ATTACHMENTS", 3)
        reason = "msg_attachment_root_limit_reached"
    else:
        layout = MsgLayout.from_file(outer)
        nested_layout = MsgLayout.from_file(str(native))
        first = "__attach_version1.0_#00000000"
        second = "__attach_version1.0_#00000001"
        # Declared native subtrees are charged conservatively, as documented.
        allowed = (
            layout.attachment_size((), first)
            + nested_layout.attachment_size((), first)
            + layout.attachment_size((), second)
        )
        monkeypatch.setattr(embedded, "_MAX_ROOT_ATTACHMENT_BYTES", allowed)
        reason = "msg_attachment_root_bytes_exceeded"
    text = MsgProcessor().extract_text(outer)
    assert findings(text) == {
        ("REGEX_EMAIL", f"{name}@example.invalid")
        for name in ("outer", "native", "sibling")
    }
    assert skip_counters.drain() == {reason: 1}
