"""Configuration and environment validation ("doctor") utilities."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pbd_toolkit.core.regex_rules import compile_regex_rules
from pbd_toolkit.core.resources import load_config_types


@dataclass
class DoctorIssue:
    level: str  # "error" | "warning" | "info"
    message: str


@dataclass
class DoctorReport:
    ok: bool
    issues: list[DoctorIssue] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


def check_api_connectivity(
    endpoints: dict[str, str],
    timeout: int = 5,
    *,
    translate_func: Callable[[str], str] = str,
) -> list[DoctorIssue]:
    """Test HTTP connectivity to the given named endpoints.

    Args:
        endpoints: Mapping of ``name -> url`` to probe (HTTP GET).
        timeout: Per-request timeout in seconds.
        translate_func: Optional translator for human-readable messages.

    Returns:
        List of DoctorIssues with level "info" (reachable) or "warning"
        (unreachable / error).
    """
    issues: list[DoctorIssue] = []
    try:
        import requests
    except ImportError:
        issues.append(
            DoctorIssue(
                "warning",
                translate_func(
                    "Cannot test API connectivity: 'requests' library not installed."
                ),
            )
        )
        return issues

    for name, url in endpoints.items():
        try:
            resp = requests.get(url, timeout=timeout)
            issues.append(
                DoctorIssue(
                    "info",
                    translate_func("API endpoint reachable: {} ({}) → HTTP {}").format(
                        name, url, resp.status_code
                    ),
                )
            )
        except Exception as exc:
            issues.append(
                DoctorIssue(
                    "warning",
                    translate_func("API endpoint NOT reachable: {} ({}) — {}").format(
                        name, url, exc
                    ),
                )
            )

    return issues


def run_benchmark(
    text: str = "Max Mustermann, IBAN DE89370400440532013000, max@example.com",
    *,
    translate_func: Callable[[str], str] = str,
) -> list[DoctorIssue]:
    """Run a quick benchmark: push *text* through all locally available engines.

    Only engines that can be initialised without network access are tested
    (regex always runs; GLiNER and spaCy run if installed).

    Returns:
        List of DoctorIssues with timing results.
    """
    issues: list[DoctorIssue] = []

    # --- Regex engine ---
    try:
        from pbd_toolkit.core.resources import load_config_types as _lct

        cfg = _lct()
        regex_entries = cfg.get("regex", [])
        if regex_entries:
            from pbd_toolkit.core.config import EngineConfig
            from pbd_toolkit.core.engines.regex_engine import RegexEngine

            engine = RegexEngine(
                EngineConfig(
                    use_regex=True,
                    regex_pattern=compile_regex_rules(
                        regex_entries, translate_func=translate_func
                    ),
                )
            )
            t0 = time.perf_counter()
            matches = engine.detect(text)
            elapsed = time.perf_counter() - t0
            issues.append(
                DoctorIssue(
                    "info",
                    translate_func("Benchmark regex: {} match(es) in {:.2f} ms").format(
                        len(matches), elapsed * 1000
                    ),
                )
            )
    except Exception as exc:
        issues.append(
            DoctorIssue(
                "warning", translate_func("Benchmark regex failed: {}").format(exc)
            )
        )

    # --- GLiNER engine (optional) ---
    try:
        import gliner  # noqa: F401

        from pbd_toolkit.core.resources import load_config_types as _lct2

        cfg2 = _lct2()
        labels = [c["term"] for c in cfg2.get("ai-ner", [])]
        if labels:
            try:
                from gliner import GLiNER

                from pbd_toolkit.core import constants

                model = GLiNER.from_pretrained(constants.NER_MODEL_NAME)
                t0 = time.perf_counter()
                entities = model.predict_entities(text, labels, threshold=0.5)
                elapsed = time.perf_counter() - t0
                issues.append(
                    DoctorIssue(
                        "info",
                        translate_func(
                            "Benchmark GLiNER: {} entity/entities in {:.2f} ms"
                        ).format(len(entities), elapsed * 1000),
                    )
                )
            except Exception as exc:
                issues.append(
                    DoctorIssue(
                        "warning",
                        translate_func("Benchmark GLiNER model run failed: {}").format(
                            exc
                        ),
                    )
                )
        else:
            issues.append(
                DoctorIssue(
                    "info",
                    translate_func("Benchmark GLiNER: skipped (no labels configured)"),
                )
            )
    except ImportError:
        issues.append(
            DoctorIssue(
                "info", translate_func("Benchmark GLiNER: skipped (not installed)")
            )
        )

    # --- spaCy engine (optional) ---
    try:
        import spacy  # noqa: F401

        try:
            from pbd_toolkit.core import constants as _const

            model_name = getattr(_const, "SPACY_MODEL_NAME", "de_core_news_lg")
            nlp = spacy.load(model_name)
            t0 = time.perf_counter()
            doc = nlp(text)
            elapsed = time.perf_counter() - t0
            entities = [ent for ent in doc.ents]
            issues.append(
                DoctorIssue(
                    "info",
                    translate_func(
                        "Benchmark spaCy ({}): {} entity/entities in {:.2f} ms"
                    ).format(model_name, len(entities), elapsed * 1000),
                )
            )
        except Exception as exc:
            issues.append(
                DoctorIssue(
                    "warning",
                    translate_func("Benchmark spaCy model run failed: {}").format(exc),
                )
            )
    except ImportError:
        issues.append(
            DoctorIssue(
                "info", translate_func("Benchmark spaCy: skipped (not installed)")
            )
        )

    return issues


def run_doctor(
    api_endpoints: dict[str, str] | None = None,
    run_bench: bool = False,
    *,
    translate_func: Callable[[str], str] = str,
) -> DoctorReport:
    """Run best-effort validation of config_types + optional feature deps.

    Args:
        api_endpoints: Optional mapping of name → URL to probe for connectivity.
            If provided, HTTP GET requests are made to each URL.
        run_bench: If True, run a quick engine benchmark with a dummy text.
        translate_func: Optional translator for issue messages. Leave at the
            English default for machine-readable reports.

    Returns:
        DoctorReport with issues and details.
    """
    issues: list[DoctorIssue] = []
    details: dict[str, Any] = {}

    # --- Python version ---
    py_ver = sys.version_info
    py_str = f"{py_ver.major}.{py_ver.minor}.{py_ver.micro}"
    if py_ver < (3, 11):
        issues.append(
            DoctorIssue(
                "error",
                translate_func(
                    "Python {} is too old. Python 3.11+ is required."
                ).format(py_str),
            )
        )
    else:
        issues.append(
            DoctorIssue("info", translate_func("Python version: {} ✓").format(py_str))
        )
    details["python_version"] = py_str

    # --- Load config_types.json ---
    try:
        cfg = load_config_types()
        if not isinstance(cfg, dict):
            raise ValueError(translate_func("Expected a configuration object"))
    except Exception as e:
        return DoctorReport(
            ok=False,
            issues=[
                DoctorIssue(
                    "error",
                    translate_func("Failed to load config_types.json: {}").format(e),
                )
            ],
        )

    # Basic schema-ish checks
    for key in ("settings", "regex", "ai-ner"):
        if key not in cfg:
            issues.append(
                DoctorIssue(
                    "error", translate_func("Missing top-level key: '{}'").format(key)
                )
            )

    if not isinstance(cfg.get("regex", None), list):
        issues.append(
            DoctorIssue("error", translate_func("config['regex'] must be a list"))
        )
    if not isinstance(cfg.get("ai-ner", None), list):
        issues.append(
            DoctorIssue("error", translate_func("config['ai-ner'] must be a list"))
        )

    # Legacy positions are diagnostic only. Compile using the actual scan path.
    regex_entries = (
        cfg.get("regex", []) if isinstance(cfg.get("regex", None), list) else []
    )
    seen_pos: set[int] = set()
    mapping_mismatch = 0
    invalid_schema = False

    for idx, entry in enumerate(regex_entries):
        if not isinstance(entry, dict):
            invalid_schema = True
            issues.append(
                DoctorIssue(
                    "error", translate_func("regex[{}] must be an object").format(idx)
                )
            )
            continue

        label = entry.get("label")
        expr = entry.get("expression")
        pos = entry.get("regex_compiled_pos")

        for field_name, value in (("label", label), ("expression", expr)):
            if not isinstance(value, str) or not value:
                invalid_schema = True
                issues.append(
                    DoctorIssue(
                        "error",
                        translate_func("regex[{}] missing/invalid '{}'").format(
                            idx, field_name
                        ),
                    )
                )
        if "regex_compiled_pos" not in entry:
            continue
        if not isinstance(pos, int):
            issues.append(
                DoctorIssue(
                    "warning",
                    translate_func(
                        "regex[{}] '{}': invalid legacy regex_compiled_pos (ignored)"
                    ).format(idx, label),
                )
            )
        else:
            if pos in seen_pos:
                issues.append(
                    DoctorIssue(
                        "warning",
                        translate_func("Duplicate regex_compiled_pos={} ('{}')").format(
                            pos, label
                        ),
                    )
                )
            seen_pos.add(pos)
            if pos != idx:
                mapping_mismatch += 1

    if mapping_mismatch:
        issues.append(
            DoctorIssue(
                "warning",
                translate_func(
                    "{} regex entries have regex_compiled_pos that does not match "
                    "their list index; these legacy positions are ignored."
                ).format(mapping_mismatch),
            )
        )

    details["regex_count"] = len(regex_entries)
    if not invalid_schema and isinstance(cfg.get("regex"), list):
        try:
            compile_regex_rules(regex_entries, translate_func=translate_func)
        except ValueError as exc:
            issues.append(DoctorIssue("error", str(exc)))
        else:
            issues.append(
                DoctorIssue(
                    "info",
                    translate_func(
                        "All {} regex pattern(s) compile successfully ✓"
                    ).format(len(regex_entries)),
                )
            )

    # --- Optional dependency checks with version info ---
    dep_results: dict[str, str] = {}

    def _check_import(mod: str, feature: str, install_hint: str = "") -> None:
        try:
            imported = __import__(mod)
            ver = getattr(imported, "__version__", None) or getattr(
                imported, "version", None
            )
            ver_str = f" v{ver}" if ver else ""
            issues.append(
                DoctorIssue(
                    "info",
                    translate_func("[OK] {}: '{}'{} installed ✓").format(
                        feature, mod, ver_str
                    ),
                )
            )
            dep_results[mod] = ver_str.strip() or "installed"
        except Exception:
            hint = (
                " " + translate_func("Install with: {}").format(install_hint)
                if install_hint
                else ""
            )
            issues.append(
                DoctorIssue(
                    "info",
                    translate_func(
                        "[--] Optional dependency not installed for {}: '{}'.{}"
                    ).format(feature, mod, hint),
                )
            )
            dep_results[mod] = "not installed"

    _check_import("gliner", "GLiNER NER (--ner)", "pip install gliner")
    _check_import("spacy", "spaCy NER (--spacy-ner)", "pip install spacy")
    _check_import(
        "pydantic_ai", "PydanticAI LLM (--pydantic-ai)", "pip install pydantic-ai"
    )
    _check_import(
        "requests",
        translate_func("multimodal/OpenAI-compatible LLM"),
        "pip install requests",
    )
    _check_import(
        "pdfminer", translate_func("PDF processing"), "pip install pdfminer.six"
    )
    _check_import("docx", translate_func("DOCX processing"), "pip install python-docx")
    _check_import("openpyxl", translate_func("XLSX processing"), "pip install openpyxl")
    _check_import(
        "bs4", translate_func("HTML processing"), "pip install beautifulsoup4"
    )
    _check_import(
        "defusedxml", translate_func("Secure XML parsing"), "pip install defusedxml"
    )
    _check_import(
        "PIL", translate_func("Image processing (multimodal)"), "pip install Pillow"
    )
    _check_import(
        "sentence_transformers",
        translate_func("Vector search (--vector-search)"),
        "pip install sentence-transformers",
    )
    _check_import(
        "magic",
        translate_func("Magic file detection (--use-magic-detection)"),
        "pip install python-magic",
    )
    _check_import("fastapi", "REST API (pbd-toolkit serve)", "pip install fastapi")
    _check_import("yaml", translate_func("YAML config files"), "pip install pyyaml")

    details["dependencies"] = dep_results

    # --- GPU / CUDA availability ---
    try:
        import torch

        if torch.cuda.is_available():
            gpu_name = torch.cuda.get_device_name(0)
            cuda_ver = torch.version.cuda
            issues.append(
                DoctorIssue(
                    "info",
                    translate_func("GPU available: {} (CUDA {}) ✓").format(
                        gpu_name, cuda_ver or translate_func("unknown")
                    ),
                )
            )
            details["gpu"] = {
                "available": True,
                "name": gpu_name,
                "cuda": cuda_ver or "unknown",
            }
        else:
            issues.append(
                DoctorIssue(
                    "info",
                    translate_func(
                        "No GPU detected. NER models will run on CPU (slower)."
                    ),
                )
            )
            details["gpu"] = {"available": False}
    except ImportError:
        issues.append(
            DoctorIssue(
                "info", translate_func("PyTorch not installed — GPU detection skipped.")
            )
        )
        details["gpu"] = {"available": False, "reason": "torch not installed"}

    # --- Output directory disk space ---
    try:
        import shutil

        output_path = Path("./output/")
        check_path = output_path if output_path.exists() else Path(".")
        disk_usage = shutil.disk_usage(check_path)
        free_gb = disk_usage.free / (1024**3)
        if free_gb < 1.0:
            issues.append(
                DoctorIssue(
                    "warning",
                    translate_func(
                        "Low disk space in output directory: {:.1f} GB free"
                    ).format(free_gb),
                )
            )
        else:
            issues.append(
                DoctorIssue(
                    "info",
                    translate_func(
                        "Disk space in output directory: {:.1f} GB free ✓"
                    ).format(free_gb),
                )
            )
        details["disk_free_gb"] = round(free_gb, 1)
    except Exception as exc:
        import logging

        logging.getLogger(__name__).debug("Disk space check failed: %s", exc)

    # Multimodal (OpenAI-compatible) local UX hint (best-effort, no network calls).
    issues.append(
        DoctorIssue(
            "info",
            translate_func(
                "For local image detection use an OpenAI-compatible server "
                "(vLLM/LocalAI) and set --multimodal-api-base like "
                "http://localhost:8000/v1 (vLLM) or http://localhost:8080/v1 (LocalAI)."
            ),
        )
    )

    # --- API connectivity tests (optional, only when endpoints provided) ---
    if api_endpoints:
        connectivity_issues = check_api_connectivity(
            api_endpoints, translate_func=translate_func
        )
        issues.extend(connectivity_issues)
        details["api_endpoints_tested"] = list(api_endpoints.keys())

    # --- Engine benchmark (optional) ---
    if run_bench:
        bench_issues = run_benchmark(translate_func=translate_func)
        issues.extend(bench_issues)
        details["benchmark_run"] = True
    else:
        details["benchmark_run"] = False

    ok = not any(i.level == "error" for i in issues)
    return DoctorReport(ok=ok, issues=issues, details=details)
