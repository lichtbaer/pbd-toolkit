"""Render a compact review report without copying the input text."""

from .runner import HISTORICAL


def markdown(report: dict) -> str:
    env = report["environment"]
    lines = [
        f"# Regex comparison with {report['reference']}",
        "",
        f"- Fork `{report['fork']}`",
        f"- Reference `{report['hbdi']}`",
        f"- Python {env['python']} on {env['platform']}",
        "- Shared dependencies "
        + ", ".join(f"{p} {v}" for p, v in sorted(env["dependencies"].items())),
        f"- Fork lock SHA-256 `{env['lock_sha256']}`",
        f"- Corpus v1 SHA-256 `{report['manifest_sha256']}`",
        "",
    ]
    if report["hbdi"] == HISTORICAL:
        lines.extend(
            [
                "This reference predates the openCode revision in #186. No measurement of current HBDI quality is implied. Both use the fork parser stack. The historical requirements specify beautifulsoup4 ~=4.14.2 and pdfminer.six ==20250506.",
                "",
            ]
        )
    lines.extend(
        [
            "## Extraction and resource use",
            "",
            "Exact document coverage excludes the deliberately broken file. Only inputs extracted correctly by every run enter scoring.",
            "",
            "| Run | Exact / valid | Recall | Scored | Seconds | Worker peak MiB |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for key, result in report["runs"].items():
        ext = result["extraction"]
        lines.append(
            f"| {key} | {ext['counts'].get('exact', 0)} / {ext['valid']} | {ext['recall']:.4f} | {ext['scored']} | "
            f"{result['seconds']:.3f} | {result['peak_rss_bytes'] / 2**20:.1f} |"
        )
    lines.extend(
        [
            "",
            "One observation per run including imports. Peak RSS excludes child processes such as the fork regex worker. Timing is descriptive only.",
            "",
            "## Detection",
            "",
            "| Run | Type | TP | FP | FN | Precision | Recall | F1 |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for key, result in report["runs"].items():
        for label in [*result["per_type"], "micro", "macro"]:
            metrics = (
                result["per_type"][label]
                if label in result["per_type"]
                else result[label]
            )
            lines.append(
                f"| {key} | {label} | {metrics.get('tp', '–')} | {metrics.get('fp', '–')} | {metrics.get('fn', '–')} | "
                f"{metrics['precision']:.4f} | {metrics['recall']:.4f} | {metrics['f1']:.4f} |"
            )
    lines.extend(["", "## Settings and exceptions", ""])
    for key, result in report["runs"].items():
        config = result["config"]
        failures = [
            f"{name} ({d['extraction']})"
            for name, d in sorted(result["documents"].items())
            if d["extraction"] != "exact"
        ]
        lines.extend(
            [
                f"### {key}",
                "",
                f"- Bundled regex rules SHA-256 `{config['rules_sha256']}`",
                f"- Whitelist {', '.join(config['whitelist']) or 'off'}",
                f"- Extraction exceptions and skips {', '.join(failures) or 'none'}",
                f"- Out-of-scope labels {result['ignored_labels'] or 'none'}",
                "",
            ]
        )
    lines.extend(
        [
            "Exact type and code-point spans are matched once per file. Macro scores average the types with gold occurrences. "
            "Only ten distinct synthetic texts are rendered in four formats. They do not form independent population samples.",
            "",
            f"NER — {report['ner']}",
            "",
        ]
    )
    lines.extend(
        [
            "## Installed environment",
            "",
            ", ".join(f"{p} {v}" for p, v in sorted(env["installed"].items())),
            "",
        ]
    )
    return "\n".join(lines)
