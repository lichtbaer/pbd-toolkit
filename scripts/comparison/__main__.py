"""Measure synthetic regex detection using two local, pinned Git snapshots."""

import argparse
import json
from pathlib import Path

from .report import markdown
from .runner import FORK, compare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--historical",
        action="store_true",
        help="Use the historical HBDI commit in fork history",
    )
    source.add_argument(
        "--opencode",
        type=Path,
        help="Local trusted HBDI repository with the openCode pin (experimental)",
    )
    parser.add_argument(
        "--fork",
        default=FORK,
        help="Full SHA of a trusted local fork commit (default: %(default)s)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="New directory for report.json, report.md and observations.jsonl",
    )
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    try:
        report = compare(args.opencode, args.fork)
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
    args.output.mkdir(parents=True)
    (args.output / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (args.output / "report.md").write_text(markdown(report), encoding="utf-8")
    # Keep one stable line per document and mode for diffs across revisions.
    with (args.output / "observations.jsonl").open("x", encoding="utf-8") as out:
        for mode, run in sorted(report["runs"].items()):
            for name, row in sorted(run["documents"].items()):
                print(json.dumps({"run": mode, "file": name, **row}), file=out)
    print(args.output / "report.md")


if __name__ == "__main__":
    main()
