"""Compare two pinned Git snapshots against one immutable synthetic dataset."""

import json
import os
import platform
import re
import subprocess
import sys
import tomllib
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .corpus import MANIFEST, WHITELIST, materialize
from .scoring import score

ROOT = Path(__file__).resolve().parents[2]
FORK = "268f61e147515278cabe578424f6c13699a1cc11"
HISTORICAL = "42360c40cd8f805f8ef7e11ec8858ab6e01a035b"
OPENCODE = "2ba99fee38af244575df91262ef79912efe0452c"
PARSERS = (
    "beautifulsoup4",
    "soupsieve",
    "lxml",
    "pdfminer-six",
    "python-docx",
    "charset-normalizer",
    "cryptography",
)


def snapshot(repo: Path, revision: str, dest: Path, paths: list[str]) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Expected a full lowercase Git commit SHA")
    # Ignore edits, untracked files and replace refs. Never auto-fetch a missing
    # object in a partial clone. Only trusted, pinned source is executed.
    proc = subprocess.run(
        [
            "git",
            "--no-replace-objects",
            "-C",
            str(repo),
            "archive",
            "--format=zip",
            revision,
            "--",
            *paths,
        ],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""},
        capture_output=True,
        timeout=30,
    )
    if proc.returncode:
        raise ValueError(
            f"Missing local Git snapshot {revision} or unsupported source layout. See eval/comparison/README.md"
        )
    with ZipFile(BytesIO(proc.stdout)) as source:
        source.extractall(dest)


def environment(lock: Path) -> dict:
    packages = tomllib.loads(lock.read_text(encoding="utf-8"))["package"]
    pinned = {(p["name"], p["version"]) for p in packages}
    versions = {name: version(name) for name in PARSERS}
    if not versions.items() <= pinned:
        raise ValueError(
            "Parser versions differ from the pinned fork lock. Sync the frozen environment first."
        )
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "dependencies": versions,
        "lock_sha256": sha256(lock.read_bytes()).hexdigest(),
    }


def measure(
    adapter: str,
    source: Path,
    directory: Path,
    records: list[dict],
    whitelist: tuple[str, ...],
) -> dict:
    request = {
        "adapter": adapter,
        "directory": str(directory),
        "names": [record["id"] for record in records],
        "whitelist": whitelist,
    }
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            str(Path(__file__).with_name("worker.py")),
        ],
        cwd=source,
        input=json.dumps(request),
        capture_output=True,
        text=True,
        timeout=120,
        env={
            "HOME": str(source),
            "LANGUAGE": "en",
            "LC_ALL": "C.UTF-8",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
        },
    )
    if proc.returncode:
        raise RuntimeError(
            f"{adapter} adapter failed. Check the source layout and dependencies.\n{proc.stderr[-1500:]}"
        )
    if {p.name for p in directory.iterdir()} != set(request["names"]) or any(
        sha256((directory / r["id"]).read_bytes()).hexdigest() != r["sha256"]
        for r in records
    ):
        raise RuntimeError("Adapter changed the comparison fixtures")
    return json.loads(proc.stdout)


def compare(opencode: Path | None, fork: str = FORK) -> dict:
    reference = OPENCODE if opencode is not None else HISTORICAL
    with TemporaryDirectory() as temp:
        root = Path(temp)
        snapshot(ROOT, fork, root / "fork", ["pbd_toolkit", "uv.lock"])
        snapshot(
            opencode or ROOT,
            reference,
            root / "hbdi",
            [
                "main.py",
                "matches.py",
                "setup.py",
                "globals.py",
                "config_types.json",
                "locales",
            ],
        )
        directory = root / "corpus"
        records = materialize(directory)
        report: dict = {
            "schema": 1,
            "fork": fork,
            "reference": "openCode" if opencode is not None else "HBDI historical",
            "hbdi": reference,
            "environment": environment(root / "fork/uv.lock"),
            "manifest_sha256": sha256(MANIFEST.read_bytes()).hexdigest(),
            "files": {r["id"]: r["sha256"] for r in records},
            "ner": "Not evaluated. Equivalent offline GLiNER weights and settings were not established.",
            "runs": {},
        }
        for adapter in ("hbdi", "fork"):
            for name, whitelist in (("plain", ()), ("whitelist", WHITELIST)):
                result = measure(adapter, root / adapter, directory, records, whitelist)
                installed = result.pop("installed")
                if (
                    report["environment"].setdefault("installed", installed)
                    != installed
                ):
                    raise RuntimeError("Different worker environments")
                report["runs"][f"{adapter}-{name}"] = result
        score(records, report["runs"])
        return report
