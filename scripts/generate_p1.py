"""Build offline bilingual evaluation datasets from hand-labelled examples."""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from scripts.p1_formats import fixtures

SOURCE = Path(__file__).resolve().parents[1] / "eval/p1"
SETS = ("regex_de", "regex_en", "context_de", "context_en", "negatives", "diagnostics")
MARKER = re.compile(r"\{([A-Z_]+)\|([^{}|]+)\}")


def parse_case(case_id: str, marked: str) -> dict:
    text = ""
    pos = 0
    annotations = []
    for match in MARKER.finditer(marked):
        text += marked[pos : match.start()]
        kind, value = match.groups()
        start = len(text)
        text += value
        annotations.append(
            {"type": kind, "start": start, "end": len(text), "text": value}
        )
        pos = match.end()
    text += marked[pos:]
    if not text.strip() or "{" in text or "}" in text:
        raise ValueError(f"Malformed case: {case_id}")
    return {"id": case_id, "text": text, "annotations": annotations}


def cases(group: str) -> list[dict]:
    documents = []
    for line in (SOURCE / f"{group}.txt").read_text(encoding="utf-8").splitlines():
        key, marked = line.split(" ", 1)
        if not re.fullmatch("[a-z0-9-]+", key):
            raise ValueError(f"Invalid case ID: {key}")
        documents.append(parse_case(f"{group}-{key}", marked))
    if len({d["id"] for d in documents}) != len(documents):
        raise ValueError(f"Duplicate ID in {group}")
    return documents


def write_json(path: Path, data) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def generate(root: Path) -> None:
    scan = root / "scan"
    scan.mkdir(parents=True, exist_ok=True)
    manifest = []
    for group in SETS:
        docs = cases(group)
        write_json(root / f"{group}.json", docs)
        if group.startswith("context_") or group == "diagnostics":
            folder = root / (
                "context" if group.startswith("context_") else "diagnostics"
            )
            folder.mkdir(exist_ok=True)
            for doc in docs:
                (folder / (doc["id"] + ".txt")).write_bytes(doc["text"].encode())
            continue
        for doc in docs:
            path = scan / (doc["id"] + ".txt")
            path.write_bytes(doc["text"].encode())
            manifest.append(
                {
                    "file": path.relative_to(root).as_posix(),
                    "expected": [doc["text"]],
                    "findings": [
                        {"type": a["type"], "text": a["text"]}
                        for a in doc["annotations"]
                    ],
                }
            )

    for variant in ("positive", "negative"):
        for ext, content, expected, forbidden in fixtures(variant == "positive"):
            path = scan / f"kontakt-{variant}.{ext}"
            path.write_bytes(content)
            address = f"p1-{ext}@example.test"
            value = address if variant == "positive" else "offen"
            manifest.append(
                {
                    "file": path.relative_to(root).as_posix(),
                    "expected": [*expected, value],
                    "forbidden": forbidden,
                    "findings": [{"type": "EMAIL", "text": address}]
                    if variant == "positive"
                    else [],
                }
            )
    write_json(root / "manifest.json", {"documents": manifest})


def package(destination: Path) -> None:
    # Build in a private directory so unrelated local files never enter the ZIP.
    with TemporaryDirectory() as temp:
        root = Path(temp)
        generate(root)
        (root / "README.md").write_bytes((SOURCE / "README.md").read_bytes())
        destination.parent.mkdir(exist_ok=True, parents=True)
        checksums = []
        with ZipFile(destination, "w") as out:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    name = path.relative_to(root).as_posix()
                    content = path.read_bytes()
                    out.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
                    checksums.append(f"{sha256(content).hexdigest()}  {name}\n")
            out.writestr(ZipInfo("SHA256SUMS"), "".join(checksums))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist/p1"))
    parser.add_argument(
        "--archive", type=Path, help="Also write a standalone ZIP package"
    )
    args = parser.parse_args()
    generate(args.output)
    if args.archive:
        package(args.archive)
