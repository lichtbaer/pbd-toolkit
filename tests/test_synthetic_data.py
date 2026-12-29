"""Offline P0 contract, from generated fixtures to the CLI's actual JSON report."""

import hashlib
import json
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

import pytest
from typer.testing import CliRunner

from pbd_toolkit.core.cli import app
from pbd_toolkit.eval.extraction import extract_text, run_extraction_eval
from scripts.generate_testdata import ARCHIVE, DATA, MANIFEST, ROOT, generate

pytestmark = pytest.mark.integration


def test_rebuild_p0(tmp_path):
    generate(tmp_path)
    manifest = json.loads((ROOT / MANIFEST).read_text(encoding="utf-8"))
    assert json.loads((tmp_path / MANIFEST).read_text(encoding="utf-8")) == manifest
    paths = [Path(doc["file"]).name for doc in manifest["documents"]]
    assert len(set(paths)) == len(paths) == 25
    for root in [ROOT, tmp_path]:
        assert {p.name for p in (root / DATA).iterdir()} == set(paths)

    # Libraries such as SQLite can write version-dependent binary headers.
    for name in paths:
        assert extract_text(tmp_path / DATA / name) == extract_text(
            ROOT / DATA / name
        ), name
    original = {name: (tmp_path / DATA / name).read_bytes() for name in paths}
    generate(tmp_path)
    for name in paths:
        assert (tmp_path / DATA / name).read_bytes() == original[name], name


def test_p0_extraction():
    result = run_extraction_eval(ROOT / MANIFEST)
    assert result.total_expected == 38
    assert not [r for r in result.per_file if r.missing or r.forbidden_hits]


def test_p0_regex_report(tmp_path):
    path = ROOT / MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8"))
    docs = manifest["documents"]
    assert {(path.parent / doc["file"]).resolve() for doc in docs} == set(
        (ROOT / DATA).iterdir()
    )
    expected = Counter(
        (Path(doc["file"]).name, finding["type"], finding["text"])
        for doc in docs
        for finding in doc["findings"]
    )
    assert sum(bool(doc["findings"]) for doc in docs) == 13
    assert expected.total() == 14

    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(ROOT / DATA),
            "--regex",
            "--format",
            "json",
            "--output-dir",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.output
    (report,) = tmp_path.rglob("*_findings.json")
    data = json.loads(report.read_text(encoding="utf-8"))
    coverage = data["metadata"]["coverage"]
    assert coverage["complete"], coverage
    assert coverage["files"]["scanned_completely"] == len(docs)
    actual = Counter(
        (Path(f["file"]).name, f["metadata"]["canonical_type"], f["text"])
        for f in data["findings"]
    )
    assert actual == expected


def test_p0_archive(tmp_path):
    data = tmp_path / DATA
    data.mkdir(parents=True)
    (data / "unrelated.txt").write_text("not part of P0", encoding="utf-8")
    generate(tmp_path, archive=True)
    with ZipFile(tmp_path / ARCHIVE) as package:
        names = set(package.namelist())
        assert len(names) == 28
        assert not any(name.endswith("unrelated.txt") for name in names)
        checksums = package.read("SHA256SUMS").decode().splitlines()
        assert set(checksums) == {
            f"{hashlib.sha256(package.read(name)).hexdigest()}  {name}"
            for name in names - {"SHA256SUMS"}
        }
        package.extractall(tmp_path / "unpacked")
    assert run_extraction_eval(tmp_path / "unpacked" / MANIFEST).recall == 1
