"""Contract checks for the offline, two-revision regex comparison."""

import json
import os
import shutil
import subprocess
import sys
from copy import deepcopy

import pytest

from scripts.comparison import runner
from scripts.comparison.corpus import MANIFEST, WHITELIST, materialize
from scripts.comparison.scoring import score


def _run(records, whitelist=()):
    return {
        "config": {"whitelist": whitelist},
        "documents": {
            r["id"]: {
                "text": r["text"],
                "hits": deepcopy(r["annotations"]),
                "status": "ok",
            }
            for r in records
        },
    }


def _subset(tmp_path, *names):
    return [r for r in materialize(tmp_path) if r["id"] in names]


def test_distinguish_first_occurrence_whitelist_and_duplicate_offsets(tmp_path):
    records = _subset(tmp_path, "repeat.txt")
    first = _run(records)
    first["documents"]["repeat.txt"]["hits"] = records[0]["annotations"][:1]
    duplicate = _run(records)
    hits = duplicate["documents"]["repeat.txt"]["hits"]
    hits[-1] = hits[0]
    filtered = _run(records, WHITELIST)
    filtered["documents"]["repeat.txt"]["hits"] = records[0]["annotations"][1:2]
    first_filtered = _run(records, WHITELIST)
    first_filtered["documents"]["repeat.txt"]["hits"] = []
    score(
        records,
        {
            "first": first,
            "filtered": filtered,
            "first_filtered": first_filtered,
            "duplicate": duplicate,
        },
    )
    assert first["micro"] == {
        "tp": 1,
        "fp": 0,
        "fn": 2,
        "precision": 1.0,
        "recall": 0.3333,
        "f1": 0.5,
    }
    assert filtered["micro"]["tp"] == 1
    assert filtered["micro"]["f1"] == 1.0
    assert first_filtered["documents"]["repeat.txt"]["fn"] == [("EMAIL", 20, 38)]
    assert duplicate["documents"]["repeat.txt"]["fp"] == [("EMAIL", 0, 18)]
    assert duplicate["documents"]["repeat.txt"]["fn"] == [("EMAIL", 40, 58)]


def test_overlaps_whitespace_out_of_scope_and_macro(tmp_path):
    records = _subset(tmp_path, "overlap.html", "repeat.txt")
    run = _run(records)
    overlap = run["documents"]["overlap.html"]
    overlap["text"] = " \n" + overlap["text"] + "\n"
    email, ip = overlap["hits"]
    email["start"] += 2
    email["end"] += 2
    ip.update(type="OTHER", start=ip["start"] + 2, end=ip["end"] + 2)
    score(records, {"one": run})
    assert run["ignored_labels"] == {"OTHER": 1}
    assert run["per_type"]["EMAIL"]["tp"] == 4
    assert run["per_type"]["IP_ADDRESS"]["fn"] == 1
    assert run["micro"]["f1"] == 0.8889
    assert run["macro"] == {"precision": 0.5, "recall": 0.5, "f1": 0.5}


def test_scoring_requires_extraction_in_every_run(tmp_path):
    records = _subset(
        tmp_path,
        "repeat.txt",
        "banking.pdf",
        "unicode.docx",
        "invalid.html",
        "broken.docx",
    )
    a, b = _run(records), _run(records)
    a["documents"]["banking.pdf"].update(status="partial", reason="extraction_error")
    a["documents"]["unicode.docx"].update(text="incomplete")
    a["documents"]["invalid.html"].update(status="skipped", reason="unsupported")
    for result in (a, b):
        result["documents"]["broken.docx"].update(
            status="failed", reason="extraction_error"
        )
    score(records, {"a": a, "b": b})
    assert a["extraction"] == {
        "valid": 4,
        "scored": 1,
        "recall": 0.25,
        "counts": {
            "exact": 1,
            "failed": 1,
            "skipped": 1,
            "partial": 1,
            "text_mismatch": 1,
        },
    }
    assert b["extraction"]["recall"] == 1
    assert not b["documents"]["banking.pdf"]["scored"]
    assert a["micro"] == b["micro"]
    assert a["micro"]["tp"] == 3
    assert a["micro"]["fn"] == 0


def test_invalid_adapter_results_cannot_hide_misses(tmp_path):
    records = _subset(tmp_path, "repeat.txt")
    run = _run(records)
    run["documents"]["repeat.txt"]["hits"][0]["end"] -= 1
    with pytest.raises(ValueError, match="span"):
        score(records, {"invalid": run})
    run = _run(records)
    run["documents"]["repeat.txt"].update(status="partial", reason="detection_error")
    with pytest.raises(RuntimeError, match="Detector failed"):
        score(records, {"partial": run})
    run["documents"].clear()
    with pytest.raises(ValueError, match="every input"):
        score(records, {"missing": run})


def test_snapshot_does_not_substitute_unpinned_sources(tmp_path):
    with pytest.raises(ValueError, match="full lowercase"):
        runner.snapshot(runner.ROOT, "HEAD", tmp_path, ["uv.lock"])
    with pytest.raises(ValueError, match=runner.OPENCODE):
        runner.snapshot(tmp_path, runner.OPENCODE, tmp_path / "copy", ["main.py"])


def test_wrong_parser_versions_rejected(tmp_path):
    lock = tmp_path / "uv.lock"
    lock.write_text("package = []")
    with pytest.raises(ValueError, match="Parser versions"):
        runner.environment(lock)


@pytest.mark.integration
def test_historical_cli_from_local_snapshots(tmp_path, monkeypatch):
    # The full offline replay needs the two Git objects. Source exports and
    # shallow clones still run the corpus, adapter and metric contract tests.
    if sys.platform not in {"linux", "darwin"}:
        pytest.skip("RSS measurement requires Linux or macOS")
    if not shutil.which("git"):
        pytest.skip("Full historical comparison needs git")
    if subprocess.run(
        ["git", "--no-replace-objects", "cat-file", "-e", runner.HISTORICAL],
        capture_output=True,
        env={**os.environ, "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1"},
    ).returncode:
        if os.getenv("GITHUB_ACTIONS"):
            pytest.fail("Missing historical commit in the CI checkout")
        pytest.skip("Run from a full clone for the pinned historical comparison")
    # Use the tested commit and its own dependency lock, including after
    # dependency updates. The published baseline remains independently pinned.
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    out = tmp_path / "benchmark"
    monkeypatch.setenv("PBD_TOOLKIT_CONFIG", str(tmp_path / "unavailable.json"))
    cmd = [
        sys.executable,
        "-m",
        "scripts.comparison",
        "--historical",
        "--fork",
        revision,
        "--output",
        str(out),
    ]
    subprocess.run(cmd, check=True, timeout=90)
    report = json.loads((out / "report.json").read_text())
    md = (out / "report.md").read_text()
    observations = (out / "observations.jsonl").read_text().splitlines()
    assert len(observations) == 4 * len(report["files"])
    for line in observations:
        observation = json.loads(line)
        mode, name = observation.pop("run"), observation.pop("file")
        assert observation == report["runs"][mode]["documents"][name]
    assert report["hbdi"] == runner.HISTORICAL in md
    assert report["fork"] == revision in md
    assert (
        report["environment"]["installed"]["python-docx"]
        == report["environment"]["dependencies"]["python-docx"]
    )
    assert "predates" in md
    assert str(tmp_path) not in json.dumps(report)
    assert len(report["files"]) == 41
    assert (
        report["files"]["repeat.txt"]
        == json.loads(MANIFEST.read_text())["cases"][0]["sha256"]["txt"]
    )
    runs = report["runs"]
    assert set(runs) == {"hbdi-plain", "hbdi-whitelist", "fork-plain", "fork-whitelist"}
    for key, run in runs.items():
        assert key in md and run["config"]["rules_sha256"] in md
        assert run["seconds"] > 0 and run["peak_rss_bytes"] > 0
        assert set(run["documents"]) == set(report["files"])
        assert run["documents"]["broken.docx"]["extraction"] == "failed"
        assert not run["documents"]["broken.docx"]["scored"]
        assert run["extraction"]["scored"] == 40
        assert run["micro"]["tp"] + run["micro"]["fn"] == (
            44 if "whitelist" in key else 52
        )
    assert len(runs["hbdi-plain"]["documents"]["repeat.txt"]["tp"]) == 1
    assert len(runs["fork-plain"]["documents"]["repeat.txt"]["tp"]) == 3
    assert runs["hbdi-whitelist"]["documents"]["repeat.txt"]["fn"] == [
        ["EMAIL", 20, 38]
    ]
    assert runs["fork-whitelist"]["documents"]["repeat.txt"]["tp"] == [
        ["EMAIL", 20, 38]
    ]
    assert subprocess.run(cmd, capture_output=True).returncode != 0
