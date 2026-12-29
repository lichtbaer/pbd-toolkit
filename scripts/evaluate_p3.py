"""Measure synthetic P3 images using local Tesseract + regex or a local vision model."""

import argparse
import json
import logging
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from pbd_toolkit.core.config import Config
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.core.entity_types import canonical_for
from pbd_toolkit.core.exceptions import EngineError
from pbd_toolkit.core.matches import PiiMatchContainer
from pbd_toolkit.core.regex_runtime import regex_session
from pbd_toolkit.eval.metrics import TypeMetrics
from pbd_toolkit.eval.runner import build_config
from scripts.generate_p3 import REGEX_TYPES, generate


def read_image(path: Path, language: str) -> str:
    return subprocess.run(
        ["tesseract", str(path), "stdout", "-l", language, "--psm", "6"],
        check=True,
        stdout=subprocess.PIPE,
        encoding="utf-8",
        timeout=60,
    ).stdout


def regex_findings(engine: RegexEngine, text: str) -> list[tuple[str, str]]:
    matches = PiiMatchContainer(validate_structured_findings=True)
    matches.add_detection_results(
        engine.detect(text), file_path="<p3>", source_text=text
    )
    return [(canonical_for(m.type), m.text) for m in matches.pii_matches]


def local_engine(port: int, model: str):
    from pbd_toolkit.core.engines.pydantic_ai_engine import PydanticAIEngine

    return PydanticAIEngine(
        Config(
            logger=logging.getLogger(__name__),
            use_multimodal=True,
            multimodal_model=model,
            multimodal_api_base=f"http://127.0.0.1:{port}/v1",
            multimodal_api_key="synthetic",
            llm_max_retries=0,
        )
    )


@regex_session()
def evaluate(root: Path, files: list[dict], *, language="deu", vision=None) -> dict:
    """Compare exact (type, text) pairs per image. Keep failures out of quality metrics."""
    results = {}
    totals = {}
    if vision is None:
        engine = RegexEngine(build_config(["regex"]))
    labels = sorted({f["type"] for item in files for f in item["fields"]})
    for item in files:
        name = item["file"]
        path = root / name
        fields = item["fields"]
        expected = Counter(
            (f["type"], f["text"])
            for f in fields
            if vision is not None or f["type"] in REGEX_TYPES
        )
        row = {"expected": list(expected.elements())}
        results[name] = row
        total = totals.setdefault(
            item["variant"], Counter(errors=0, evaluated=0, neutral_fp=0)
        )
        try:
            if vision is None:
                text = read_image(path, language)
                row["ocr"] = text
                actual = Counter(regex_findings(engine, text))
                # Separate transcription errors from subsequent detection misses.
                missing_text = [f["text"] for f in fields if f["text"] not in text]
                row["missing_text"] = missing_text
                total["fields"] += len(fields)
                total["transcribed"] += len(fields) - len(missing_text)
            else:
                hits = vision.detect("", labels=labels, image_path=str(path))
                actual = Counter((canonical_for(h.entity_type), h.text) for h in hits)
        except (EngineError, subprocess.SubprocessError) as exc:
            row["error"] = str(exc)
            total["errors"] += 1
            continue
        row["missing"] = sorted((expected - actual).elements())
        row["unexpected"] = sorted((actual - expected).elements())
        total["evaluated"] += 1
        total["tp"] += (expected & actual).total()
        total["fp"] += len(row["unexpected"])
        total["fn"] += len(row["missing"])
        if not item["filled"]:
            total["neutral_fp"] += len(row["unexpected"])
    summary = {}
    for variant, counts in totals.items():
        metrics = TypeMetrics(counts["tp"], counts["fp"], counts["fn"])
        summary[variant] = {**counts, **metrics.as_dict()}
    return {"summary": summary, "files": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    profiles = parser.add_subparsers(dest="profile", required=True)
    profiles.add_parser("ocr").add_argument("--language", default="deu")
    images = profiles.add_parser("images")
    images.add_argument("--model", required=True)
    images.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        files = generate(root)
        if args.profile == "ocr":
            version = subprocess.check_output(
                ["tesseract", "--version"], text=True
            ).splitlines()[0]
            report = {
                "tesseract": version,
                "language": args.language,
                **evaluate(root, files, language=args.language),
            }
        else:
            report = {
                "model": args.model,
                **evaluate(root, files, vision=local_engine(args.port, args.model)),
            }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if any(v["errors"] for v in report["summary"].values()):
        raise SystemExit(1)
