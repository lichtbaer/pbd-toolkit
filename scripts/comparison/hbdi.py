"""Observe the HBDI regex CLI in a disposable, single-run interpreter."""

import json
import runpy
import sys
from hashlib import sha256
from pathlib import Path
from types import ModuleType

LABEL_MAP = {"REGEX_EMAIL": "EMAIL", "REGEX_IBAN": "IBAN", "REGEX_IPV4": "IP_ADDRESS"}


def run(directory: Path, names: list[str], whitelist: tuple[str, ...]) -> dict:
    """Run the actual entry point, including its parsers, search and whitelist.

    The CSV does not include spans, missed searches, or parse failures. Observe
    the existing container boundary to recover those without redoing the search.
    Each valid v1 fixture contains a single paragraph or PDF text container.
    """
    import matches  # from the pinned source directory in the worker

    if Path(matches.__file__).resolve() != Path.cwd() / "matches.py":
        raise RuntimeError("Unexpected HBDI module location")
    rules = Path("config_types.json").read_bytes()
    labels = {item["label"] for item in json.loads(rules)["regex"]}
    if not LABEL_MAP.keys() <= labels:
        raise RuntimeError("HBDI labels need a reviewed mapping")
    original = matches.PiiMatchContainer.add_matches_regex
    documents = {}
    observation_errors = []

    def observe(container, match, path):
        name = Path(path).name
        # The CLI passes None on a miss. In that case the input is available
        # only in the calling scan loop. Never infer it from the gold text.
        text = (
            match.string if match is not None else sys._getframe(1).f_locals.get("text")
        )
        if not isinstance(text, str) or name in documents:
            observation_errors.append(name)
            return
        before = len(container.pii_matches)
        original(container, match, path)
        hits = []
        for finding in container.pii_matches[before:]:
            if match is None or finding.text != match.group():
                observation_errors.append(name)
                return
            hits.append(
                {
                    "type": LABEL_MAP.get(finding.type, f"unmapped:{finding.type}"),
                    "text": finding.text,
                    "start": match.start(),
                    "end": match.end(),
                }
            )
        documents[name] = {"status": "ok", "text": text, "hits": hits}

    matches.PiiMatchContainer.add_matches_regex = observe
    # The historical CLI imports GLiNER even with --regex alone. Do not load
    # a model or allow an implicit download. Any attempt to use NER must fail.
    gliner = ModuleType("gliner")
    setattr(gliner, "GLiNER", None)
    sys.modules["gliner"] = gliner
    Path("output").mkdir(exist_ok=True)
    sys.argv = ["main.py", "--path", str(directory), "--regex"]
    if whitelist:
        path = Path("comparison-whitelist.txt")
        path.write_text("\n".join(whitelist) + "\n", encoding="utf-8")
        sys.argv.extend(["--whitelist", str(path)])
    state = runpy.run_path("main.py", run_name="__main__")
    if observation_errors or not documents or state["num_files_all"] != len(names):
        raise RuntimeError(
            "HBDI adapter does not match the scan loop or fixture layout"
        )
    if sum(len(d["hits"]) for d in documents.values()) != len(state["pmc"].pii_matches):
        raise RuntimeError("Incomplete observation of HBDI results")
    errors = {Path(p).name for paths in state["errors"].values() for p in paths}
    for name in names:
        if name in errors:
            documents[name] = {
                "status": "failed",
                "reason": "scan_error",
                "text": "",
                "hits": [],
            }
        elif name not in documents:
            documents[name] = {
                "status": "skipped",
                "reason": "no_search",
                "text": "",
                "hits": [],
            }
    return {
        "config": {
            "engine": "regex",
            "rules_sha256": sha256(rules).hexdigest(),
            "label_map": LABEL_MAP,
            "whitelist": list(whitelist),
        },
        "documents": documents,
    }
