"""Measure JSON findings from a local P5 scan of the synthetic P4 corpus."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def evaluate(root: Path, report: dict) -> dict:
    rows = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["files"]
    folder = (root / "scan").absolute()
    hits = defaultdict(list)
    for match in report["findings"]:
        name = Path(match["file"]).absolute().relative_to(folder).as_posix()
        hits[name, match["metadata"]["image_source"]].append(match)
    scores = defaultdict(Counter)

    def check(key: str, ok: bool):
        scores[key]["tested"] += 1
        scores[key]["matched"] += int(ok)

    for row in rows:
        name, channels = row["file"], row["channels"]

        def contains(source, value, page=1):
            return any(
                m["text"] == value and m["metadata"]["page"] == page
                for m in hits[name, source]
            )

        if name.startswith(("visual/", "masked/")):
            check("face_count", len(hits[name, "face"]) == len(row["face_boxes"]))
        if "thumbnail" in channels:
            check("thumbnail_face", bool(hits[name, "thumbnail.face"]))
        if target := channels.get("text"):
            matched = contains("ocr", target["value"], target.get("page", 1))
            check("visible_text", matched)
            check("visible_" + target["type"], matched)
            if name.startswith("dicom/"):
                check("dicom_visible", matched)
        for tag, value in channels.get("dicom", {}).items():
            check("dicom_fields", contains("dicom." + tag, value))
        if code := channels.get("code"):
            if code["sensitive"]:
                check("sensitive_codes", contains(code["format"], code["payload"]))
            else:
                check("neutral_codes_clear", not hits[name, code["format"]])
        if "filename" in channels:
            check("filename", contains("filename", channels["filename"]))
        if "directory" in channels:
            check(
                "directory",
                contains("directory", channels["directory"].replace("_", " ")),
            )
        tags = channels.get("metadata", {})
        if exif := tags.get("exif"):
            for key in ("artist", "time", "serial"):
                check("exif", contains("exif." + key, exif[key]))
            check(
                "exif",
                contains(
                    "exif.gps", f"{exif['latitude']:.6f}, {exif['longitude']:.6f}"
                ),
            )
        for key, source in (
            ("xmp", "xmp.creator"),
            ("iptc", "iptc.byline"),
            ("Author", "png.author"),
            ("metadata", "svg.text"),
        ):
            if key in tags:
                check(source, contains(source, tags[key]))

    coverage = report["metadata"]["coverage"]
    return {
        "files": coverage["files"],
        "unsupported": coverage["unsupported_by_extension"],
        "findings": len(report["findings"]),
        "checks": scores,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            evaluate(args.corpus, json.loads(args.report.read_text(encoding="utf-8"))),
            indent=2,
            sort_keys=True,
        )
    )
