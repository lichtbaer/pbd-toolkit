"""Compile one named alternative per rule, with no process-wide lookup table."""

import re
from collections import Counter
from collections.abc import Callable

# A re.Match carries its pattern, but no Config. Make the outer name reversible
# so the direct match API, scan fingerprint and isolated worker all share the
# same rule identity. Hex keeps arbitrary UTF-8 labels valid Python group names.
_PREFIX = "_pbd_"
_FLAGS = re.compile(r"^\(\?([aiLmsux]+)\)")
_GENERATED = re.compile(r"_pbd_([0-9a-f]+)_([0-9a-f]*)_[0-9]+")
# Numeric references can silently point at another alternative after wrapping.
# Skip escaped characters and three-digit octal literals. In verbose mode a
# comment can contain unmatched brackets, so conservatively check all tokens.
# Python 3.11 also accepts whitespace and a sign before a condition number.
_REFERENCES = r"\\[0-7]{3}|(?P<numeric>\\[1-9]|\(\?\(\s*[+-]?\d)|\\."
_VERBOSE = re.compile(r"\(\?[aiLmsu]*x")
_VERBOSE_TOKENS = re.compile(_REFERENCES, re.DOTALL)
_TOKENS = re.compile(
    r"\[\^?\]?(?:\\.|[^\\\]])*\]|\(\?#(?:\\.|[^\\)])*\)|" + _REFERENCES, re.DOTALL
)


def rule_for_group(name: str | None) -> dict[str, str] | None:
    """Recover the label and optional validator from a generated outer name."""
    match = _GENERATED.fullmatch(name or "")
    if not match:
        return None
    try:
        entry = {"label": bytes.fromhex(match[1]).decode()}
        if match[2]:
            entry["validation"] = bytes.fromhex(match[2]).decode()
    except ValueError:
        # A caller may also supply a standalone re.Pattern with unrelated names.
        return None
    return entry


def _scope(expression: str) -> str:
    """Limit leading global inline flags to this branch of the alternation."""
    flags = ""
    while match := _FLAGS.match(expression):
        flags += match[1]
        expression = expression[match.end() :]
    if "x" in flags:
        # A final verbose-mode comment must not swallow our closing parentheses.
        expression += "\n"
    return f"(?{flags}:{expression})" if flags else expression


def compile_regex_rules(
    entries: list[dict], *, translate_func: Callable[[str], str] = str
) -> re.Pattern[str]:
    """Compile the ordered JSON/YAML rule list into one finditer pattern.

    Each expression must work on its own. Inner names are shared across the
    alternation. Only the generated outer names identify detection rules.
    """
    if not isinstance(entries, list) or not entries:
        raise ValueError(translate_func("Expected a non-empty list of regex rules"))
    branches = []
    occurrences: Counter[str] = Counter()
    owners: dict[str, int] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(
                translate_func("regex[{}] must be an object").format(index)
            )
        label = entry.get("label")
        if not isinstance(label, str) or not label.strip():
            raise ValueError(
                translate_func("regex[{}] missing/invalid 'label'").format(index)
            )
        context = f"regex[{index}] '{label}'"
        expression = entry.get("expression")
        if not isinstance(expression, str) or not expression:
            raise ValueError(
                translate_func("{}: missing/invalid 'expression'").format(context)
            )
        validator = entry.get("validation", "")
        if not isinstance(validator, str):
            raise ValueError(translate_func("{}: invalid 'validation'").format(context))
        tokens = _VERBOSE_TOKENS if _VERBOSE.search(expression) else _TOKENS
        if any(token.lastgroup for token in tokens.finditer(expression)):
            raise ValueError(
                translate_func(
                    "{}: use named references instead of numeric backreferences or conditionals"
                ).format(context)
            )
        try:
            inner = re.compile(expression, re.IGNORECASE)
        except (re.error, OverflowError, RecursionError, ValueError) as exc:
            raise ValueError(
                translate_func("{}: invalid regex: {}").format(context, exc)
            ) from exc
        for name in inner.groupindex:
            if name.startswith(_PREFIX):
                raise ValueError(
                    translate_func(
                        "{}: group names beginning with {} are reserved"
                    ).format(context, _PREFIX)
                )
            if name in owners:
                raise ValueError(
                    translate_func(
                        "Combined regex failed to compile: group '{}' is defined in regex[{}] and {}"
                    ).format(name, owners[name], context)
                )
            owners[name] = index

        identity = f"{_PREFIX}{label.encode().hex()}_{validator.encode().hex()}"
        occurrences[identity] += 1
        name = f"{identity}_{occurrences[identity]}"
        branches.append(f"(?P<{name}>{_scope(expression)})")

    try:
        return re.compile("|".join(branches), re.IGNORECASE)
    except (re.error, OverflowError, RecursionError, ValueError) as exc:
        raise ValueError(
            translate_func("Combined regex failed to compile: {}").format(exc)
        ) from exc
