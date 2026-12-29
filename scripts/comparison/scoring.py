"""Score exact occurrences on the same correctly extracted files for each run."""

from collections import Counter
from statistics import mean

from pbd_toolkit.eval.metrics import EvaluationResult, TypeMetrics

from .corpus import LABELS


def extraction(record: dict, result: dict) -> str:
    if result["status"] != "ok":
        return result["status"]
    if record["broken"]:
        return "unexpected_success"
    if result["text"].strip() != record["text"]:
        return "text_mismatch"
    return "exact"


def _spans(items: list[dict], text: str, offset: int = 0) -> Counter:
    spans: Counter[tuple[str, int, int]] = Counter()
    for item in items:
        start, end = item["start"], item["end"]
        if not 0 <= start < end <= len(text) or text[start:end] != item["text"]:
            raise ValueError("Invalid annotation or detector span")
        spans[(item["type"], start - offset, end - offset)] += 1
    return spans


def score(records: list[dict], runs: dict[str, dict]) -> None:
    """Replace raw results with per-file observations and aggregate metrics."""
    names = {r["id"] for r in records}
    eligible = names.copy()
    for run in runs.values():
        documents = run["documents"]
        if set(documents) != names:
            raise ValueError("Adapter must account for every input exactly once")
        for record in records:
            name = record["id"]
            doc = documents[name]
            if doc.get("reason") in {"whitelist_error", "detection_error"}:
                raise RuntimeError(f"Detector failed on {name}")
            if extraction(record, doc) != "exact":
                eligible.discard(name)
    if not eligible:
        raise ValueError("No common, correctly extracted documents")

    for run in runs.values():
        counts = EvaluationResult({label: TypeMetrics() for label in LABELS})
        status_counts: Counter[str] = Counter()
        ignored: Counter[str] = Counter()
        excluded = set(run["config"]["whitelist"])
        for record in records:
            name = record["id"]
            doc = run["documents"][name]
            status = extraction(record, doc)
            status_counts[status] += 1
            row: dict = {"extraction": status, "scored": name in eligible}
            if "reason" in doc:
                row["reason"] = doc["reason"]
            run["documents"][name] = row
            if name not in eligible:
                continue
            annotations = [
                a for a in record["annotations"] if a["text"] not in excluded
            ]
            gold = _spans(annotations, record["text"])
            text = doc["text"]
            hits = _spans(doc["hits"], text, len(text) - len(text.lstrip()))
            for span in list(hits):
                if span[0] not in LABELS:
                    ignored[span[0]] += hits.pop(span)
            # Match once per exact (type, start, end). Repeated identical
            # values at different offsets and overlapping types stay distinct.
            for field, spans in (
                ("tp", gold & hits),
                ("fp", hits - gold),
                ("fn", gold - hits),
            ):
                row[field] = sorted(spans.elements())
                for label, _, _ in row[field]:
                    metrics = counts.per_type[label]
                    setattr(metrics, field, getattr(metrics, field) + 1)
        included = [m for m in counts.per_type.values() if m.tp + m.fn]
        run["extraction"] = {
            "counts": dict(status_counts),
            "valid": sum(not r["broken"] for r in records),
            "scored": len(eligible),
        }
        run["extraction"]["recall"] = round(
            status_counts["exact"] / run["extraction"]["valid"], 4
        )
        run["ignored_labels"] = dict(ignored)
        run["per_type"] = {label: m.as_dict() for label, m in counts.per_type.items()}
        run["micro"] = counts.micro.as_dict()
        run["macro"] = {
            key: round(mean(getattr(m, key) for m in included), 4) if included else 0.0
            for key in ("precision", "recall", "f1")
        }
