"""Custom exception hierarchy for the pbD Toolkit.

All toolkit-specific exceptions inherit from ``PiiToolkitError`` so that callers
can catch the entire hierarchy with a single ``except PiiToolkitError`` clause while
still being able to handle individual categories more specifically.

The hierarchy is intentionally flat (one level deep) because the toolkit's error
space is small and a deep hierarchy would add complexity without benefit.
"""

from collections.abc import Callable


class PiiToolkitError(Exception):
    """Base exception for all pbD Toolkit errors."""

    pass


class InputError(ValueError, PiiToolkitError):
    """Keep validation errors in English for API clients until displayed in the CLI."""

    def __init__(self, template: str, *values: object):
        super().__init__(template.format(*values))
        self.template = template
        self.values = values

    def translated(self, translate_func: Callable[[str], str]) -> str:
        return translate_func(self.template).format(*self.values)


class ConfigurationError(PiiToolkitError):
    """Raised when configuration is invalid or missing."""

    pass


class ProcessingError(PiiToolkitError):
    """Raised when file processing fails."""

    pass


class ValidationError(PiiToolkitError):
    """Raised when validation fails."""

    pass


class OutputError(PiiToolkitError):
    """Raised when output generation fails."""

    pass


class ModelError(PiiToolkitError):
    """Raised when a model or a requested detection engine cannot be used."""

    pass


class EngineError(PiiToolkitError):
    """Raised by an engine that could not (fully) analyse a text or image.

    Engines must raise this instead of returning an empty list: an empty list
    means "analysed, nothing found".

    Attributes:
        partial_results: Findings from the part that was analysed.
    """

    def __init__(self, message: str, partial_results: list | None = None):
        super().__init__(message)
        self.partial_results = partial_results or []
