"""Smoke-test real MSG scanning in an installed package, outside the checkout.

Run with the target environment's Python, or in the built Docker image. Uses
only installed runtime dependencies and synthetic data; no pytest or models.
"""

import json
import os
import struct
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

from extract_msg import OleWriter


def build_message(path: Path) -> None:
    writer = OleWriter()

    def prop(tag: int, kind: int, value: bytes) -> bytes:
        return struct.pack("<HHI", kind, tag, 6) + value

    def string(base: str, tag: int, value: str) -> bytes:
        data = value.encode("utf-16-le")
        writer.addEntry(f"{base}__substg1.0_{tag:04X}001F", data)
        return prop(tag, 0x001F, struct.pack("<II", len(data) + 2, 0))

    def binary(base: str, tag: int, value: bytes) -> bytes:
        writer.addEntry(f"{base}__substg1.0_{tag:04X}0102", value)
        return prop(tag, 0x0102, struct.pack("<II", len(value), 0))

    properties = b"\0" * 8 + struct.pack("<IIII", 0, 1, 0, 1) + b"\0" * 8
    properties += string("", 0x0037, "private-header@example.invalid")
    properties += string("", 0x1000, "private-body@example.invalid")
    properties += binary("", 0x1013, b"<p>private-html&#64;example.invalid</p>")
    writer.addEntry("__properties_version1.0", properties)
    writer.addEntry("__nameid_version1.0", storage=True)
    for stream in ("00020102", "00030102", "00040102"):
        writer.addEntry(f"__nameid_version1.0/__substg1.0_{stream}", b"")
    base = "__attach_version1.0_#00000000"
    writer.addEntry(base, storage=True)
    properties = b"\0" * 8
    properties += string(base + "/", 0x3707, "private-attachment@example.invalid.csv")
    properties += prop(0x3705, 0x0003, struct.pack("<II", 1, 0))
    properties += binary(
        base + "/", 0x3701, b"email\nprivate-payload@example.invalid\n"
    )
    writer.addEntry(f"{base}/__properties_version1.0", properties)
    writer.write(str(path))


def main() -> None:
    assert version("extract-msg") == "0.60.1"
    with tempfile.TemporaryDirectory(prefix="pbd-msg-install-") as temp:
        work = Path(temp)
        data = work / "data"
        data.mkdir()
        source = data / "private-source@example.invalid.msg"
        build_message(source)
        out = work / "reports"
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "pbd_toolkit",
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
            cwd=work,
            env={**os.environ, "LANGUAGE": "en"},
            check=True,
            capture_output=True,
            text=True,
        )
        (report,) = out.rglob("*_findings.json")
        content = json.loads(report.read_text(encoding="utf-8"))
        assert content["metadata"]["coverage"]["complete"] is True
        hits = {m["text"] for m in content["findings"]}
        assert {
            f"private-{name}@example.invalid"
            for name in ("header", "body", "html", "payload")
        } <= hits
        assert all(m["file"] == str(source) for m in content["findings"])
        (log,) = out.rglob("*_log.txt")
        assert "private-" not in log.read_text(encoding="utf-8")
    print("OK: installed MSG scan, findings, complete coverage and private diagnostics")


if __name__ == "__main__":
    main()
