"""Static HTML extraction for PII scanning, never HTML rendering.

Include visible text (joining inline elements), hidden text, comments and
script/style text as static evidence, plus selected URL/contact/accessibility
attributes in a separate text channel. No CSS evaluation or resource loading.
"""

import codecs
import re
from html.parser import HTMLParser

from pbd_toolkit.file_processors.base_processor import decode_with_fallback

_BLOCKS = frozenset(
    "address article aside blockquote br caption dd div dl dt fieldset figcaption "
    "figure footer form h1 h2 h3 h4 h5 h6 header hr li main nav ol p pre section "
    "table tbody td th thead tr ul script style head title".split()
)
_ATTRIBUTES = frozenset(
    (
        "href",
        "xlink:href",
        "src",
        "srcset",
        "poster",
        "alt",
        "title",
        "aria-label",
        "data",
    )
)
_CHARSET = re.compile(rb"\bcharset\s*=\s*['\"]?([a-zA-Z0-9._-]{1,40})", re.I)


def _decode(data: bytes) -> str:
    for bom, encoding in (
        (codecs.BOM_UTF32_LE, "utf-32"),
        (codecs.BOM_UTF32_BE, "utf-32"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
        (codecs.BOM_UTF8, "utf-8-sig"),
    ):
        if data.startswith(bom):
            return data.decode(encoding, errors="replace")
    # Read a bounded charset declaration before trying UTF-8/legacy Office
    # encodings. Never interpret CSS or follow links.
    for meta in re.finditer(rb"<meta\b[^>]{0,1024}>", data[:8192], re.I):
        match = _CHARSET.search(meta.group())
        if match:
            try:
                return data.decode(match[1].decode("ascii"))
            except (LookupError, UnicodeError):
                continue
    return decode_with_fallback(data)


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.attributes: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _BLOCKS:
            self.text.append(" ")
        self.attributes.extend(
            value for name, value in attrs if name in _ATTRIBUTES and value
        )

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCKS:
            self.text.append(" ")

    def handle_data(self, data: str) -> None:
        self.text.append(data)

    def handle_comment(self, data: str) -> None:
        self.attributes.append(data)


def extract_html_text(content: str | bytes) -> str:
    parser = _TextParser()
    parser.feed(_decode(content) if isinstance(content, bytes) else content)
    parser.close()
    return " ".join(("".join(parser.text) + " " + " ".join(parser.attributes)).split())
