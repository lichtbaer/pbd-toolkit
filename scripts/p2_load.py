"""Generate reproducible P2 load profiles and benchmark the incremental scan CLI."""

import argparse
import json
import os
import platform
import random
import subprocess
import sys
import time
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

SEED = 202606
FORMATS = ("txt", "html", "csv", "json", "xml")
PHASES = ("cold", "warm", "changed")
CHANGE = "updated@example.test"
# A user's default scan config can enable analytics, webhooks or remote engines.
# Keep both revisions on the same local-only defaults, including in CLI tests.
SCAN_OVERRIDES = (
    "PBD_TOOLKIT_CONFIG",
    "PBD_OUTPUT_DIR",
    "PBD_LOG_LEVEL",
    "PBD_OCR_LANG",
    "PBD_OCR_DPI",
    "PII_TOOLKIT_PROGRESS_ESTIMATE",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
)


def render(ext: str, text: str) -> bytes:
    return {
        "txt": text,
        "html": f"<p>{text}</p>",
        "csv": f"entry\n{text}",
        "json": json.dumps({"entry": text}),
        "xml": f"<entry>{text}</entry>",
    }[ext].encode()


def generate_load(
    root: Path, count: int, seed: int = SEED, duplicates: int = 10
) -> dict:
    """Every block of 50 covers all combinations of format, length and contact slot."""
    if count < 50 or count % 50 or not 0 <= duplicates <= 50:
        raise ValueError("Expected a multiple of 50 files and 0–50% duplicate copies")
    folder = root / "load"
    folder.mkdir(parents=True)
    ids = list(range(count))
    random.Random(seed).shuffle(ids)
    copies = count * duplicates // 100
    files = {}
    for i, index in enumerate(ids):
        source = i if i < count - copies else i - (count - copies)
        ext = FORMATS[source % len(FORMATS)]
        size = "short" if source % 10 < 5 else "long"
        tag = f"item{ids[source]:04x}"
        email = f"{tag}@example.test" if source % 50 < 10 else ""
        data = render(
            ext, f"{tag} {email} " + "Test note. " * (4 if size == "short" else 128)
        )
        name = f"case-{index:05d}.{ext}"
        (folder / name).write_bytes(data)
        files[name] = {
            "bytes": len(data),
            "size": size,
            "email": email,
            "duplicate_of": f"case-{ids[source]:05d}.{ext}" if i != source else None,
            "sha256": sha256(data).hexdigest(),
        }
    target = next(
        name for name, v in files.items() if not v["email"] and name.endswith(".txt")
    )
    manifest = {
        "seed": seed,
        "files": files,
        "change": {"file": target, "email": CHANGE},
        "formats": dict(Counter(Path(k).suffix for k in files)),
        "sizes": dict(Counter(v["size"] for v in files.values())),
        "positive": sum(bool(v["email"]) for v in files.values()),
        "copies": copies,
    }
    (root / "load.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def scan(folder: Path, out: Path, cache: Path, expected: dict, skipped: int) -> float:
    args = [
        sys.executable,
        "-m",
        "pbd_toolkit.core.cli",
        "scan",
        str(folder),
        "--regex",
        "--jobs",
        "1",
        "--incremental",
        "--cache-path",
        str(cache),
        "--format",
        "json",
        "--output-dir",
        str(out),
    ]
    env = {k: v for k, v in os.environ.items() if k not in SCAN_OVERRIDES}
    start = time.perf_counter()
    result = subprocess.run(args, env=env, capture_output=True, text=True, timeout=1800)
    elapsed = time.perf_counter() - start
    if result.returncode:
        raise RuntimeError(result.stderr + result.stdout)
    (report,) = out.rglob("*_findings.json")
    data = json.loads(report.read_text(encoding="utf-8"))
    coverage = data["metadata"]["coverage"]
    counts = coverage["files"]
    actual = Counter(
        (Path(f["file"]).name, f["type"], f["text"]) for f in data["findings"]
    )
    wanted = Counter(
        (name, "REGEX_EMAIL", v["email"]) for name, v in expected.items() if v["email"]
    )
    if (
        not coverage["complete"]
        or counts["unchanged"] != skipped
        or counts["scanned_completely"] != len(expected) - skipped
    ):
        raise RuntimeError(
            f"Unexpected coverage: {counts}, expected {skipped} unchanged"
        )
    if actual != wanted:
        raise RuntimeError(
            f"Unexpected findings: {(actual - wanted).most_common(3)}, missing: {(wanted - actual).most_common(3)}"
        )
    return elapsed


def benchmark(root: Path, manifest: dict, runs: int, hardware: str) -> dict:
    folder = root / "load"
    files = manifest["files"]
    target = manifest["change"]["file"]
    new_email = manifest["change"]["email"]
    changed = {**files, target: {"email": new_email}}
    original = (folder / target).read_bytes()
    clean = len(files) - manifest["positive"]
    samples = {phase: [] for phase in PHASES}
    for run in range(runs):
        work = root / str(run)
        work.mkdir()
        cache = work / "scan.db"
        try:
            samples["cold"].append(scan(folder, work / "cold", cache, files, 0))
            samples["warm"].append(scan(folder, work / "warm", cache, files, clean))
            (folder / target).write_bytes(original + b" " + new_email.encode())
            samples["changed"].append(
                scan(folder, work / "changed", cache, changed, clean - 1)
            )
        finally:
            (folder / target).write_bytes(original)
    return {
        "profile": {
            "hardware": hardware,
            "platform": platform.platform(),
            "python": platform.python_version(),
            "files": len(files),
            "seed": manifest["seed"],
            "copies": manifest["copies"],
            "jobs": 1,
            "runs": runs,
            "manifest_sha256": sha256((root / "load.json").read_bytes()).hexdigest(),
        },
        "verified": {
            "cold": {"unchanged": 0, "emails": manifest["positive"]},
            "warm": {"unchanged": clean, "emails": manifest["positive"]},
            "changed": {"unchanged": clean - 1, "emails": manifest["positive"] + 1},
        },
        "seconds": samples,
        "median_seconds": {k: median(v) for k, v in samples.items()},
    }


def regressions(previous: dict, current: dict) -> list[str]:
    if previous["profile"] != current["profile"]:
        raise ValueError("Different hardware, environment or dataset")
    return [
        phase
        for phase in PHASES
        if current["median_seconds"][phase] > 1.30 * previous["median_seconds"][phase]
    ]


def add_load_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--count", type=int, choices=(1000, 10000), default=1000)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--duplicates", type=int, choices=range(0, 51, 5), default=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_load_arguments(parser)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument(
        "--hardware",
        required=True,
        help="Stable identifier for the same machine and resource limits",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    if args.runs < 3 or args.output.exists():
        parser.error("Use at least three runs and a new output file")
    previous = (
        json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
    )
    with TemporaryDirectory() as temp:
        root = Path(temp)
        manifest = generate_load(root, args.count, args.seed, args.duplicates)
        report = benchmark(root, manifest, args.runs, args.hardware)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(report["median_seconds"])
    if previous is not None and (slower := regressions(previous, report)):
        sys.exit(f"Runtime regression >30%: {', '.join(slower)}")
