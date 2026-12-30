"""Internationalization (i18n) helpers for the pbd-toolkit CLI.

The active locale is selected via the ``LANGUAGE`` environment variable at
the time :func:`get_translator` is called (not cached at import time), so
each CLI invocation picks up the current environment. Only ``de`` selects
the German catalog; any other value (including unset or an unsupported
locale such as ``fr``) falls back to English.
"""

import gettext
import os
from collections.abc import Callable
from pathlib import Path

from pbd_toolkit.core.exceptions import InputError
from pbd_toolkit.core.scan_options import EngineName

SUPPORTED_LANGUAGES = ("de", "en")
DEFAULT_LANGUAGE = "en"
_LOCALE_DIR = str(Path(__file__).resolve().parent.parent / "locales")


def resolve_language() -> str:
    """Resolve the active language code from the ``LANGUAGE`` env var.

    Returns:
        ``"de"`` if ``LANGUAGE=de`` is set; ``"en"`` in every other case
        (unset, empty, or an unsupported value).
    """
    lstr = os.environ.get("LANGUAGE")
    return lstr if lstr in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE


def get_translator(language: str | None = None) -> Callable[[str], str]:
    """Build a gettext translation function for the given (or active) language.

    Args:
        language: Explicit language code (``"de"`` or ``"en"``). Defaults to
            :func:`resolve_language` when omitted.

    Returns:
        A callable that translates a message id into the target language,
        falling back to the original string if no catalog is found.
    """
    lang_code = language if language in SUPPORTED_LANGUAGES else resolve_language()
    try:
        translation = gettext.translation(
            "base", localedir=_LOCALE_DIR, languages=[lang_code]
        )
    except OSError:
        return lambda message: message
    return translation.gettext


def N_(message: str) -> str:
    """Mark a literal for extraction when its translation is deferred until display."""
    return message


_RISK_LEVELS = (N_("CRITICAL"), N_("HIGH"), N_("MEDIUM"), N_("LOW"), N_("NONE"))


def risk_label(level: str, translate_func: Callable[[str], str]) -> str:
    """Localize the displayed risk level without changing its stored value."""
    return translate_func(level) if level in _RISK_LEVELS else level


# These headings are also stored in results. Translate only the display copy.
_SCAN_ERROR_HEADINGS = frozenset(
    {
        N_("Directory not readable"),
        N_("Path traversal attempt detected"),
        N_("File too large"),
        N_("Path validation error"),
        N_("Callback error"),
        N_("Callback async error"),
        N_("Unicode Decode Error"),
        N_("DOCX Empty Or Protected"),
        N_("Permission denied"),
        N_("File not found"),
        N_("Unexpected error"),
        N_("Processing time limit reached"),
        N_("Whitelist timed out"),
        N_("Whitelist evaluation failed"),
        N_("Requested detection engine(s) not available"),
    }
)
_ENGINE_ERRORS = {
    f"{engine.registry_name} error": engine.registry_name for engine in EngineName
}


def scan_error_label(message: str, translate_func: Callable[[str], str]) -> str:
    """Keep unknown diagnostics, file names and exception details verbatim."""
    title, separator, detail = message.partition(": ")
    if title in _SCAN_ERROR_HEADINGS:
        title = translate_func(title)
    elif title in _ENGINE_ERRORS:
        title = translate_func("{} error").format(_ENGINE_ERRORS[title])
    return title + separator + detail


def error_message(error: Exception, translate_func: Callable[[str], str]) -> str:
    """Translate known validation errors and preserve external exception details."""
    if isinstance(error, InputError):
        return error.translated(translate_func)
    return scan_error_label(str(error), translate_func)
