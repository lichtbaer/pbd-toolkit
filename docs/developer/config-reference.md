# Detection rules

The package reads `pbd_toolkit/core/config_types.json`. Its `regex` array contains ordered rules.
The file also contains global `settings` and labels for engines such as `ai-ner`.

## Authoring regex rules

Each rule requires a nonempty `label` and `expression`. The label is the entity ID in the
raw result. Multiple rules can use the same label. The optional `validation` field selects
a checksum or structure check (`luhn`, `iban`, `tax_id` or `bic`) for that rule alone.
Optional descriptions and existing `value` fields can stay in the file.

Existing JSON and YAML entries keep their field names. Older configurations may contain
`regex_compiled_pos`. The compiler ignores this field. `doctor` warns about inconsistent
values in the bundled list. If a configuration previously relied on a different rule's
position, put the intended label and validator on the expression itself.

### Using a separate rule file from Python

The Python loader accepts a list or an object containing `patterns` or `regex`.
If both are present, `patterns` takes precedence. The CLI's `scan --config` option
reads scan settings. Its `regex` key is an engine switch.

Save this example as `rules.yaml`. Single-quoted YAML strings preserve regex backslashes.
In JSON, double each backslash.

```yaml
patterns:
  - label: REGEX_CUSTOM_ID
    expression: '(?-i:CUST)-(\d{4})'
  - label: REGEX_CUSTOM_ID
    expression: 'ref-(?P<part>[A-Z]{2})-(?P=part)'
```

```python
from pbd_toolkit.core.config import EngineConfig
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.core.regex_rules import compile_regex_rules

rules = RegexEngine.load_custom_patterns("rules.yaml")
pattern = compile_regex_rules(rules)
engine = RegexEngine(EngineConfig(use_regex=True, regex_pattern=pattern))
hits = engine.detect("CUST-1234 ref-AA-AA")
assert [(hit.text, hit.offset) for hit in hits] == [("CUST-1234", 0), ("ref-AA-AA", 10)]
```

The example scans with only these two rules. To extend the bundled set, import
`load_config_types` from `pbd_toolkit.core.resources` and compile a new list with
`compile_regex_rules([*rules, *load_config_types()["regex"]])`. This gives the
custom rules priority for ties. Keep the cached resource unchanged and create a
new engine for each distinct rule set.

### Matching and migration

- A single `finditer` pass yields non-overlapping matches within each chunk.
  The earliest start wins. At the same start the first matching rule wins, even
  if another rule would match a longer string. Validation and whitelist checks
  apply afterwards. A rejected match consumes its span. Empty matches produce no finding.
- Plain capturing groups, non-capturing groups and nested named groups are
  supported. Each inner name must be unique across the full list. The prefix
  `_pbd_` is reserved for generated outer groups.
- The default is case-insensitive. Use `(?-i:ID)` to require uppercase.
  Leading flags such as `(?m)` apply only to that rule. Scoped flags also work.
- Use named backreferences and conditions within a rule. Wrapping a rule
  changes group numbers, so the compiler rejects numeric references. Replace
  `(AB)\1` with `(?P<code>AB)(?P=code)` and `(x)?(?(1)y|z)` with
  `(?P<flag>x)?(?(flag)y|z)`. In verbose mode the numeric reference check
  also covers comments and character classes. Write octal literals with three digits.
- The file loader logs unreadable files and skips entries missing required fields.
  The compiler raises `ValueError` on an empty list, invalid expressions or
  conflicting names. Run `pbd-toolkit doctor` and `pbd-toolkit test-pattern --text
  "probe@example.test"` after changing the bundled rules. For separate files,
  compile and test the loaded entries directly as above.
- Callers supplying an ordinary `re.compile(...)` pattern without generated rule
  names get `REGEX_MATCH`. To preserve typed findings and validation, replace
  manually joined alternatives and positional lookup tables with `compile_regex_rules`.

## Bundled rule examples

The default regex match types supported are as follows:

```python
""" Regular expression for German Rentenversicherungsnummern (public pension insurance identity number).
    It consists of:
      * Word boundary
      * Two digits identifying the insurance provider, zero-padded (value range of [02, 89])
      * Day of birth of the insured person, zero-padded (value range of [01, 31])
      * Month of birth of the insured person, zero-padded (value range of [01, 12])
      * Year of birth of the insured person, last two digits (value range of [00, 99])
      * First letter of the insured person's first name (value range of [A, Z])
      * Two digits identifying the insured person's gender, zero-padded (value range of [00, 99])
      * One digit for integrity checking (value range of [0, 9])
      * Word boundary
    Example: 15070649C103 """
rxstr_rvnr: str = r"\b[0-8][0-9][0-3][0-9][0-1][0-9]{3}[A-Z][0-9]{3}\b"
""" Regular expression for IBAN banking account numbers. This is somewhat specific (but not absolutely exclusive)
    for German banking accounts.
    Consists of:
      * Word boundary
      * Two letters identifying the country
      * Two digits for integrity checking
      * Four sets of four digits which may optionally be separated by spaces from each other
        and other elements
      * One or two digits
      * Word boundary
    Example: DE11 2003 8978 4565 1232 00"""
rxstr_iban: str = r"\b[A-Z]{2}[0-9]{2}(?:[ ]?[0-9]{4}){4}(?:[ ]?[0-9]{1,2})?\b"
""" Regular expression for email addresses. Doesn't conform to the RFC and thus doesn't cover every single
    possible valid address but is intended as a "good enough" solution.
    Consists of:
      * Word boundary
      * A non-zero amount of word characters or dashes (-) or dots (.)
      * An at character (@)
      * A non-zero amount of word characters or dashes or dots which ends with one dot
      * Two to ten word characters
      * Word boundary
    Example: test@example.com """
rxstr_mail: str = r"\b[\w\-\.]+@(?:[\w+\-]+\.)+\w{2,10}\b"
""" Regular expression for IPv4 addresses
    Consists of:
      * Word boundary
      * Four groups of one to three digits in the range of [0, 255] which may optionally
        be zero-padded to three digits
      * Word boundary
    Example: 123.123.123.123 """
rxstr_ipv4: str = r"\b(?:(?:25[0-5]|(?:2[0-4]|1\d|[1-9]|)\d)\.?\b){4}\b"
""" Regular expression for special words that frequently appear in the context of
    personally-identifiable information """
rxstr_words: str = r"\b(?:Abmahnung|Bewerbung|Zeugnis|Entwicklungsbericht|Gutachten|Krankmeldung)\b"
rxstr_pgpprv: str = r"(?:BEGIN PGP PRIVATE KEY)"
```

The key "ai-ner" holds a list of objects with the following keys supported:
* "label": an internal descriptor for the type of finding
* "value": a descriptive value for the type of finding, e. g. rendered in the csv output
* "term": the term used for matching by the AI NER model used

Example:
```json
{
    "label": "NER_PERSON",
    "value": "AI-NER: Person",
    "term": "Person's Name"
}
```

## Settings (selected)

These settings are under the top-level `"settings"` key in `config_types.json`:

- `ner_threshold`: Minimum confidence for GLiNER NER detections.
- `max_file_size_mb`: Skip files larger than this limit.
- `max_processing_time_seconds`: Max processing time per file (best-effort).
- `max_pending_futures`: Bounds memory usage during parallel scans (limits queued async tasks).
- `engine_concurrency_limits`: Per-engine concurrency caps (e.g. keep `pydantic-ai` low for local vLLM/LocalAI).
