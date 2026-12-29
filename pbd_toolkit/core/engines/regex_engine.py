"""Regex-based PII detection engine – the fastest and most deterministic engine.

Regex is the primary engine and should be enabled in virtually all scan scenarios:

- Zero ML overhead: no model loading, no GPU, no network.
- Near-perfect recall for structured PII with fixed formats (IBANs, credit cards,
  email addresses, phone numbers, German tax IDs, social security numbers, etc.).
- Deterministic: the same text always produces the same result.

The engine compiles all configured patterns into a single alternation to run one
``finditer`` pass per text chunk rather than one pass per pattern.  This is critical
for performance when scanning thousands of files.

Post-match validation (Luhn, IBAN checksum, BIC structure, …) is applied to every
structural match before it is recorded.  Raw regex matching without checksum validation
produces an unacceptably high false-positive rate for financial identifiers – e.g. any
16-digit number would look like a credit card without a Luhn check.

Patterns are loaded from ``config_types.json`` by default. Additional patterns can be
loaded with ``RegexEngine.load_custom_patterns(path)`` and compiled with
``pbd_toolkit.core.regex_rules.compile_regex_rules(entries)``.
"""

import logging
import re

from pbd_toolkit.core.config import EngineConfig
from pbd_toolkit.core.engines.base import (
    DetectionResult,
    EngineContext,
    engine_settings,
)
from pbd_toolkit.core.exceptions import EngineError
from pbd_toolkit.core.regex_rules import rule_for_group
from pbd_toolkit.core.regex_runtime import (
    RegexWorkerError,
    evaluate_regex,
    regex_session,
)

_logger = logging.getLogger(__name__)

# ReDoS protection constants
_REGEX_CHUNK_SIZE = 1_048_576  # characters per chunk
_REGEX_TIMEOUT_SECONDS = 10  # seconds per chunk

try:
    from pbd_toolkit.validators.credit_card_validator import CreditCardValidator
except ImportError:
    CreditCardValidator = None  # type: ignore[assignment, misc]
except Exception as _exc:  # pragma: no cover
    _logger.warning("Failed to load CreditCardValidator: %s", _exc)
    CreditCardValidator = None  # type: ignore[assignment, misc]

try:
    from pbd_toolkit.validators.iban_validator import IbanValidator
except ImportError:
    IbanValidator = None  # type: ignore[assignment, misc]
except Exception as _exc:  # pragma: no cover
    _logger.warning("Failed to load IbanValidator: %s", _exc)
    IbanValidator = None  # type: ignore[assignment, misc]

try:
    from pbd_toolkit.validators.tax_id_validator import TaxIdValidator
except ImportError:
    TaxIdValidator = None  # type: ignore[assignment, misc]
except Exception as _exc:  # pragma: no cover
    _logger.warning("Failed to load TaxIdValidator: %s", _exc)
    TaxIdValidator = None  # type: ignore[assignment, misc]

try:
    from pbd_toolkit.validators.bic_validator import BicValidator
except ImportError:
    BicValidator = None  # type: ignore[assignment, misc]
except Exception as _exc:  # pragma: no cover
    _logger.warning("Failed to load BicValidator: %s", _exc)
    BicValidator = None  # type: ignore[assignment, misc]


class RegexEngine:
    """Regex-based detection engine.

    Runs a single compiled alternation of all configured patterns against each text
    chunk with ReDoS protection (chunking + per-chunk timeout).  Post-validation
    via checksum validators (Luhn, IBAN, BIC, tax ID) eliminates false positives
    before results reach the match container.
    """

    name = "regex"
    # Regex detection is thread-safe (pure computation on inputs + shared compiled pattern).
    thread_safe = True

    def __init__(self, config: EngineConfig | EngineContext):
        """Initialize regex engine.

        Args:
            config: Configuration object with regex pattern
        """
        config = engine_settings(config)
        self.config = config
        self.enabled = config.use_regex
        self.pattern = config.regex_pattern

    @property
    def pattern(self) -> re.Pattern[str] | None:
        return self._compiled[0]

    @pattern.setter
    def pattern(self, pattern: re.Pattern[str] | None) -> None:
        # The worker transmits lastindex. Resolve it through this pattern's
        # named wrappers only, never through an ordinal in the JSON file.
        rules: dict[int, dict[str, str]] = {}
        if isinstance(pattern, re.Pattern):
            for name, group in pattern.groupindex.items():
                if rule := rule_for_group(name):
                    rules[group] = rule
        # Publish both together so an in-flight worker keeps its own mapping.
        self._compiled = pattern, rules

    @regex_session()
    def detect(
        self,
        text: str,
        labels: list[str] | None = None,
        *,
        deadline: float | None = None,
    ) -> list[DetectionResult]:
        """Detect PII using regex patterns.

        Args:
            text: Text content to analyze
            labels: Ignored for regex (uses all configured patterns)
            deadline: Optional absolute monotonic file deadline.

        Returns:
            List of detection results
        """
        if not self.enabled or not self.pattern:
            return []

        results: list[DetectionResult] = []
        failure: EngineError | None = None
        # Process in chunks to limit regex execution time
        chunks = (
            self._split_text(text) if len(text) > _REGEX_CHUNK_SIZE else [(text, 0)]
        )

        for chunk, base_offset in chunks:
            try:
                results.extend(self._run_finditer(chunk, base_offset, deadline))
            except EngineError as exc:
                results.extend(exc.partial_results)
                failure = exc
                if isinstance(exc.__cause__, TimeoutError):
                    break

        if failure is not None:
            raise EngineError(
                str(failure), partial_results=results
            ) from failure.__cause__
        return results

    def _split_text(self, text: str) -> list[tuple[str, int]]:
        """Split text into overlapping chunks for safe regex processing."""
        overlap = 200  # overlap to avoid missing matches at boundaries
        chunks: list[tuple[str, int]] = []
        start = 0
        while start < len(text):
            end = min(start + _REGEX_CHUNK_SIZE, len(text))
            chunks.append((text[start:end], start))
            start = end - overlap if end < len(text) else end
        return chunks

    def _run_finditer(
        self, text: str, base_offset: int, deadline: float | None = None
    ) -> list[DetectionResult]:
        """Validate completed spans even if the worker failed later in the chunk."""
        pattern, rules = self._compiled
        if pattern is None:
            return []
        hits: list[tuple[int, ...]] = []
        failure: TimeoutError | RegexWorkerError | None = None
        try:
            evaluate_regex(
                pattern,
                text,
                hits,
                search=False,
                timeout=_REGEX_TIMEOUT_SECONDS,
                deadline=deadline,
            )
        except (TimeoutError, RegexWorkerError) as exc:
            failure = exc

        results = []
        for start, end, *groups in hits:
            value = text[start:end]
            config_entry = rules.get(groups[0]) if groups else None
            entity_type = config_entry["label"] if config_entry else "REGEX_MATCH"

            # Validate if required
            if config_entry and not self._validate_match(value, config_entry):
                continue

            # Validated patterns (Luhn, IBAN checksum, …) get confidence 1.0 because
            # a checksum-passing match is almost certainly a real PII value.
            # Unvalidated patterns get 0.8 to signal slightly lower certainty and to
            # allow confidence-threshold filtering to distinguish them from validated ones.
            _confidence = (
                1.0 if (config_entry and "validation" in config_entry) else 0.8
            )
            results.append(
                DetectionResult(
                    text=value,
                    entity_type=entity_type,
                    confidence=_confidence,
                    engine_name="regex",
                    offset=start + base_offset,
                )
            )
        if failure is not None:
            message = (
                "Regex detection timed out"
                if isinstance(failure, TimeoutError)
                else "Regex detection failed"
            )
            raise EngineError(message, partial_results=results) from failure
        return results

    def _validate_match(self, value: str, config_entry: dict) -> bool:
        """Check the matched text against the configured validator."""
        if "validation" not in config_entry:
            return True

        validation_type = config_entry["validation"]

        if validation_type == "luhn":
            if CreditCardValidator is None:
                return True
            is_valid, _card_type = CreditCardValidator.validate(value)
            return is_valid

        if validation_type == "iban":
            if IbanValidator is None:
                return True
            return IbanValidator.validate(value)

        if validation_type == "tax_id":
            if TaxIdValidator is None:
                return True
            return TaxIdValidator.validate(value)

        if validation_type == "bic":
            if BicValidator is None:
                return True
            return BicValidator.validate(value)

        return True

    def is_available(self) -> bool:
        """Check if regex engine is available.

        Returns:
            True if enabled and pattern is loaded
        """
        return self.enabled and self.pattern is not None

    @staticmethod
    def load_custom_patterns(path: str) -> list[dict]:
        """Load additional regex patterns from an external YAML or JSON file.

        The file should contain a list of pattern entries, each with at least:
        - ``expression``: the regex pattern string
        - ``label``: the PII type label (e.g. ``REGEX_CUSTOM_ID``)

        Optional fields:
        - ``validation``: validator name (``luhn``, ``iban``, ``tax_id``, ``bic``)
        - ``description``: human-readable description

        Example YAML::

            patterns:
              - label: REGEX_CUSTOM_ID
                expression: "CUST-\\\\d{8}"
                description: "Custom customer ID"
              - label: REGEX_EMPLOYEE_ID
                expression: "EMP[A-Z]\\\\d{6}"

        Args:
            path: Path to the YAML or JSON file.

        Returns:
            List of pattern dicts suitable for extending config_types regex entries.
        """
        import json as _json

        try:
            if path.lower().endswith((".yaml", ".yml")):
                try:
                    import yaml

                    with open(path, encoding="utf-8") as fh:
                        data = yaml.safe_load(fh)
                except ImportError:
                    _logger.warning(
                        "PyYAML not installed; cannot load YAML regex patterns."
                    )
                    return []
            else:
                with open(path, encoding="utf-8") as fh:
                    data = _json.load(fh)

            if isinstance(data, dict):
                data = data.get("patterns", data.get("regex", []))

            if not isinstance(data, list):
                _logger.warning(
                    "Custom regex patterns file must contain a list; got %s",
                    type(data).__name__,
                )
                return []

            valid_entries: list[dict] = []
            for entry in data:
                if not isinstance(entry, dict):
                    continue
                if "expression" not in entry or "label" not in entry:
                    _logger.warning(
                        "Skipping custom regex entry without 'expression' and 'label': %s",
                        entry,
                    )
                    continue
                valid_entries.append(entry)

            _logger.debug(
                "Loaded %d custom regex patterns from %s", len(valid_entries), path
            )
            return valid_entries

        except FileNotFoundError:
            _logger.warning("Custom regex patterns file not found: %s", path)
            return []
        except Exception as exc:
            _logger.warning(
                "Failed to load custom regex patterns from %s: %s", path, exc
            )
            return []
