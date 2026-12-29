"""Run one explicitly selected local model or OCR profile on fresh synthetic data."""

import argparse
import json
import logging
import subprocess
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from pbd_toolkit.core import skip_counters
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.core.engines.spacy_engine import SpacyNEREngine
from pbd_toolkit.core.entity_types import canonical_for
from pbd_toolkit.core.exceptions import EngineError
from pbd_toolkit.core.regex_runtime import regex_session
from pbd_toolkit.eval.dataset import load_dataset
from pbd_toolkit.eval.metrics import Annotation, evaluate
from pbd_toolkit.eval.runner import build_config
from pbd_toolkit.file_processors import pdf_processor
from scripts.generate_p1 import cases, write_json
from scripts.generate_p2 import media


def ner_profile(root: Path, model: str) -> dict:
    path = root / "context_de.json"
    write_json(path, cases("context_de"))
    engine = SpacyNEREngine(Config(use_spacy_ner=True, spacy_model_name=model))
    if not engine.is_available():
        raise RuntimeError(f"Local spaCy model unavailable: {model}")
    # Restrict scoring to labels with a semantic counterpart in this dataset.
    types = {"PERSON", "LOCATION", "ORGANIZATION"}
    pairs = []
    for doc in load_dataset(path):
        predictions = []
        for hit in engine.detect(doc.text):
            label = canonical_for(hit.entity_type)
            if label in types:
                end = hit.offset + len(hit.text) if hit.offset is not None else None
                predictions.append(
                    Annotation(type=label, start=hit.offset, end=end, text=hit.text)
                )
        pairs.append(([a for a in doc.annotations if a.type in types], predictions))
    return {
        "model": model,
        "version": engine.model.meta["version"],
        "spacy": version("spacy"),
        "documents": len(pairs),
        **evaluate(pairs).as_dict(),
    }


@regex_session()
def ocr_profile(root: Path) -> dict:
    if not pdf_processor._ocr_available():
        raise RuntimeError(
            "Install the ocr extra and the Tesseract and Poppler binaries"
        )
    import pytesseract

    language = pdf_processor._ocr_language()
    missing = set(language.split("+")) - set(pytesseract.get_languages())
    if missing:
        raise RuntimeError(f"Missing Tesseract languages: {sorted(missing)}")
    engine = RegexEngine(build_config(["regex"]))
    processor = pdf_processor.PdfProcessor()
    results = {}
    manifest = json.loads((root / "pdf.json").read_text(encoding="utf-8"))
    for name, spec in manifest.items():
        text = "\n".join(processor.extract_text(str(root / "pdf" / name)))
        actual = [
            r.text
            for r in engine.detect(text)
            if canonical_for(r.entity_type) == "EMAIL"
        ]
        results[name] = {
            **spec,
            "actual": actual,
            "match": actual == spec["ocr"],
            "skips": skip_counters.drain(),
            "text": text,
        }
    return {
        "tesseract": str(pytesseract.get_tesseract_version()),
        "poppler": subprocess.run(
            ["pdftoppm", "-v"], capture_output=True, check=True, text=True
        ).stderr.splitlines()[0],
        "pdf2image": version("pdf2image"),
        "pytesseract": version("pytesseract"),
        "language": language,
        "dpi": pdf_processor._ocr_dpi(),
        "files": results,
        "passed": all(
            not v["skips"] and (v["match"] or v["diagnostic"]) for v in results.values()
        ),
    }


def image_profile(root: Path, model: str, port: int) -> dict:
    from pbd_toolkit.core.engines.pydantic_ai_engine import PydanticAIEngine

    config = Config(
        logger=logging.getLogger(__name__),
        use_multimodal=True,
        multimodal_model=model,
        multimodal_api_base=f"http://127.0.0.1:{port}/v1",
        multimodal_api_key="synthetic",
        llm_max_retries=0,
    )
    engine = PydanticAIEngine(config)
    results = {}
    manifest = json.loads((root / "images.json").read_text(encoding="utf-8"))
    for name, expected in manifest.items():
        try:
            hits = engine.detect(
                "", labels=["EMAIL"], image_path=str(root / "images" / name)
            )
        except EngineError as exc:
            results[name] = {"expected": expected, "error": str(exc), "match": False}
            continue
        actual = [h.text for h in hits if canonical_for(h.entity_type) == "EMAIL"]
        results[name] = {
            "expected": expected,
            "actual": actual,
            "match": actual == expected,
        }
    return {
        "model": model,
        "files": results,
        "matches": sum(v["match"] for v in results.values()),
        "errors": sum("error" in v for v in results.values()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    profiles = parser.add_subparsers(dest="profile", required=True)
    profiles.add_parser("ocr")
    ner = profiles.add_parser("spacy")
    ner.add_argument("--model", default="de_core_news_sm")
    images = profiles.add_parser("images")
    images.add_argument(
        "--model", required=True, help="Local model including version/tag"
    )
    images.add_argument(
        "--port", type=int, required=True, help="Local OpenAI-compatible server port"
    )
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        if args.profile == "spacy":
            report = ner_profile(root, args.model)
        else:
            media(root)
            if args.profile == "ocr":
                report = ocr_profile(root)
            else:
                report = image_profile(root, args.model, args.port)
    print(json.dumps(report, indent=2))
    if not report.get("passed", True) or report.get("errors"):
        raise SystemExit(1)
