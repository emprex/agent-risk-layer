"""Pure local validation for the Mail presentation sidecar and clipboard import.

The JavaScript send boundary independently validates the same wire format.
No Qt, filesystem, subprocess, database or network operations belong here.
"""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
import re
import struct
from urllib.parse import urlsplit

FONTS = ("Default", "Arial", "Georgia", "Verdana", "Courier New")
SIZES = (0, 10, 11, 12, 14, 16, 18, 24)
COLORS = ("", "#1565c0", "#00796b", "#873ea8", "#b32636", "#934700", "#475569")
MAX_BODY = 20000
MAX_RUNS = 300
MAX_IMAGES = 4
MAX_TABLES = 8
MAX_ROWS = 20
MAX_COLUMNS = 8
MAX_CELLS = 400
MAX_URL = 2048
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BIDI = re.compile(r"[\u202a-\u202e\u2066-\u2069]")


def utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def utf16_slice(text: str, start: int, end: int) -> str:
    """Reject offsets inside surrogate pairs instead of silently rounding them."""
    return text.encode("utf-16-le")[2 * start:2 * end].decode("utf-16-le")


def checked_text(text: str, maximum: int = MAX_BODY) -> str:
    if not isinstance(text, str) or _CONTROL.search(text):
        raise ValueError("Invalid message text")
    if utf16_length(text) > maximum:
        raise ValueError("Message text exceeds the formatting limit")
    return text


def validate_mail_link(value: str) -> str:
    if (not isinstance(value, str) or not value or utf16_length(value) > MAX_URL
            or not re.match(r"^https://", value, re.I)
            or re.search(r'[\s<>"\\\x00-\x1f\x7f]', value)
            or _BIDI.search(value)
            or re.search(r"%(?:0[0-9a-f]|1[0-9a-f]|7f)", value, re.I)):
        raise ValueError("Use an HTTPS address without credentials or control characters")
    try:
        parts = urlsplit(value)
        port = parts.port
        if (parts.scheme.lower() != "https" or not parts.hostname
                or parts.username is not None or parts.password is not None
                or port is not None and not 0 <= port <= 65535):
            raise ValueError
    except ValueError:
        raise ValueError("Invalid HTTPS address") from None
    return value


def table_plain_text(rows: list) -> str:
    if (not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS
            or not isinstance(rows[0], list) or not 1 <= len(rows[0]) <= MAX_COLUMNS):
        raise ValueError("Invalid table dimensions")
    columns = len(rows[0])
    size = 0
    for row in rows:
        if not isinstance(row, list) or len(row) != columns:
            raise ValueError("Table rows must have the same number of columns")
        for cell in row:
            if (not isinstance(cell, dict) or set(cell) != {"text", "runs"}
                    or not isinstance(cell["runs"], list)):
                raise ValueError("Invalid table cell")
            size += utf16_length(checked_text(cell["text"]))
        size += 4 + 3 * (columns - 1)
    size += len(rows) - 1
    if size > MAX_BODY:
        raise ValueError("Table text exceeds the message limit")
    return "\n".join("| " + " | ".join(cell["text"] for cell in row) + " |" for row in rows)


@dataclass
class FormatStats:
    runs: int = 0
    images: int = 0
    tables: int = 0
    cells: int = 0


def _png(content: str) -> None:
    if not isinstance(content, str) or len(content) > 350000:
        raise ValueError("Invalid inline image")
    try:
        data = base64.b64decode(content, validate=True)
        if (base64.b64encode(data).decode("ascii") != content or len(data) < 45
                or data[:16] != bytes.fromhex("89504e470d0a1a0a0000000d49484452")
                or not 1 <= struct.unpack(">I", data[16:20])[0] <= 640
                or not 1 <= struct.unpack(">I", data[20:24])[0] <= 640
                or data[-12:] != bytes.fromhex("0000000049454e44ae426082")):
            raise ValueError
    except (ValueError, binascii.Error, UnicodeError, struct.error):
        raise ValueError("Invalid inline PNG") from None


def _style(values: list) -> None:
    if (len(values) != 4 or any(type(value) is not int for value in values)
            or not 0 <= values[0] <= 7 or not 0 <= values[1] < len(FONTS)
            or not 0 <= values[2] < len(SIZES) or not 0 <= values[3] < len(COLORS)):
        raise ValueError("Invalid text formatting")


def validate_runs(text: str, runs: list, *, allow_empty: bool = True) -> FormatStats:
    """Validate everything before an editor changes its document or settings."""
    checked_text(text)
    stats = FormatStats()

    def visit(value: str, parts: list, in_cell: bool) -> None:
        if not isinstance(parts, list) or len(parts) > MAX_RUNS:
            raise ValueError("Invalid formatting records")
        end = 0
        length = utf16_length(value)
        for run in parts:
            stats.runs += 1
            if stats.runs > MAX_RUNS or not isinstance(run, list) or len(run) < 3:
                raise ValueError("Use at most 300 formatting records")
            a, b, kind = run[:3]
            if (type(a) is not int or type(b) is not int
                    or a < end or b <= a or b > length):
                raise ValueError("Invalid formatting range")
            gap = utf16_slice(value, end, a)
            segment = utf16_slice(value, a, b)
            if "\ufffc" in gap:
                raise ValueError("An inline image could not be restored")
            if kind == "table":
                stats.tables += 1
                if in_cell or len(run) != 4 or stats.tables > MAX_TABLES:
                    raise ValueError("Use at most eight tables; nested tables are not supported")
                rows = run[3]
                if table_plain_text(rows) != segment:
                    raise ValueError("Table content does not match the saved message")
                stats.cells += len(rows) * len(rows[0])
                if stats.cells > MAX_CELLS:
                    raise ValueError("Use at most 400 table cells per message")
                for row in rows:
                    for cell in row:
                        visit(cell["text"], cell["runs"], True)
            elif kind == "png":
                stats.images += 1
                if len(run) != 4 or b != a + 1 or segment != "\ufffc" or stats.images > MAX_IMAGES:
                    raise ValueError("Use at most four valid inline images")
                _png(run[3])
            else:
                if kind == "link":
                    if len(run) != 8:
                        raise ValueError("Invalid link formatting")
                    validate_mail_link(run[3])
                    if not segment.strip() or re.search(r"[\r\n\u2028\u2029]", segment):
                        raise ValueError("A link label must be on a single line")
                    _style(run[4:])
                else:
                    if len(run) != 6:
                        raise ValueError("Invalid formatting record")
                    _style(run[2:])
                    if run[2] & 4 and re.fullmatch(r'https://[^\s<>"\\]+', segment):
                        validate_mail_link(segment)
                if "\ufffc" in segment:
                    raise ValueError("An inline image could not be restored")
            end = b
        if "\ufffc" in utf16_slice(value, end, length):
            raise ValueError("An inline image could not be restored")

    if not allow_empty and not runs:
        raise ValueError("Formatting records are empty")
    visit(text, runs, False)
    return stats


def iter_image_runs(runs: list):
    for run in runs:
        if run[2] == "png":
            yield run
        elif run[2] == "table":
            for row in run[3]:
                for cell in row:
                    yield from iter_image_runs(cell["runs"])


def _safe_css(raw: str) -> str:
    """Map clipboard CSS to the same finite palette as the send protocol."""
    result = {}
    for item in raw[:4096].split(";"):
        key, _, value = item.partition(":")
        key, value = key.strip().lower(), value.strip().lower()
        if key == "font-weight" and value in {"bold", "bolder", "600", "700", "800", "900"}:
            result[key] = "bold"
        elif key == "font-style" and value == "italic":
            result[key] = value
        elif key == "text-decoration" and "underline" in value.split():
            result[key] = "underline"
        elif key == "font-family":
            family = value.split(",")[0].strip(" \"'")
            for allowed in FONTS[1:]:
                if family == allowed.lower():
                    result[key] = allowed
        elif key == "font-size" and re.fullmatch(r"(?:10|11|12|14|16|18|24)(?:\.0)?pt", value):
            result[key] = value.replace(".0pt", "pt")
        elif key == "color":
            rgb = re.fullmatch(r"rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)", value)
            if rgb and all(int(part) <= 255 for part in rgb.groups()):
                value = "#" + "".join(f"{int(part):02x}" for part in rgb.groups())
            if value in COLORS[1:]:
                result[key] = value
    return ";".join(f"{key}:{value}" for key, value in result.items())


class _ComposerHTML(HTMLParser):
    blocked_tags = frozenset({"script", "style", "head", "title", "svg", "iframe", "object",
                              "form", "template", "noscript", "canvas", "video", "audio",
                              "applet", "textarea", "select"})
    tags = frozenset({"p", "div", "span", "b", "strong", "i", "em", "u", "pre", "code",
                      "table", "thead", "tbody", "tr", "td", "th", "a"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.stack = []
        self.blocked = None
        self.blocked_depth = 0
        self.table_depth = 0
        self.nodes = 0
        self.lists = []

    def handle_starttag(self, tag, attrs):
        self.nodes += 1
        if self.nodes > 4000:
            raise ValueError("Clipboard markup is too complex")
        if self.blocked:
            if tag == self.blocked:
                self.blocked_depth += 1
            return
        if tag in self.blocked_tags:
            self.blocked, self.blocked_depth = tag, 1
            return
        attrs = {key.lower(): value or "" for key, value in attrs}
        if tag == "img":
            self.parts.append(escape(_BIDI.sub("", attrs.get("alt", "")[:240])))
            return
        if tag in {"br", "hr"}:
            self.parts.append("<br>")
            return
        original = tag
        if tag in {"ul", "ol"}:
            self.lists.append([tag, 0])
            tag = "div"
        elif tag == "li":
            tag = "div"
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "section", "article"}:
            tag = "div"
        elif tag == "font":
            tag = "span"
            attrs["style"] = "font-family:" + attrs.get("face", "") + ";color:" + attrs.get("color", "")
        if tag not in self.tags or len(self.stack) >= 64:
            if len(self.stack) >= 64:
                raise ValueError("Clipboard markup is too deep")
            return
        if tag == "table":
            self.table_depth += 1
            if self.table_depth > 1:
                raise ValueError("Nested clipboard tables need a plain-text paste")
        if tag in {"td", "th"} and any(attrs.get(key, "1").strip() != "1" for key in ("colspan", "rowspan")):
            raise ValueError("Merged clipboard cells need a plain-text paste")
        attributes = ""
        css = _safe_css(attrs.get("style", ""))
        if css:
            attributes += ' style="' + escape(css, quote=True) + '"'
        if tag == "a":
            try:
                href = validate_mail_link(attrs.get("href", ""))
                attributes += ' href="' + escape(href, quote=True) + '"'
            except ValueError:
                tag = "span"
        if tag == "table":
            attributes = ' border="1" cellpadding="6" cellspacing="0" width="100%"'
        self.parts.append("<" + tag + attributes + ">")
        self.stack.append((original, tag))
        if original == "li":
            if self.lists and self.lists[-1][0] == "ol":
                self.lists[-1][1] += 1
                self.parts.append(str(self.lists[-1][1]) + ". ")
            else:
                self.parts.append("\u2022 ")

    def handle_endtag(self, tag):
        if self.blocked:
            if tag == self.blocked:
                self.blocked_depth -= 1
                if not self.blocked_depth:
                    self.blocked = None
            return
        if not any(original == tag for original, _ in self.stack):
            return
        while self.stack:
            original, output = self.stack.pop()
            self.parts.append("</" + output + ">")
            if original == "table":
                self.table_depth -= 1
            if original in {"ul", "ol"} and self.lists:
                self.lists.pop()
            if original == tag:
                break

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if not self.blocked:
            self.parts.append(escape(_CONTROL.sub("", _BIDI.sub("", data))))


def safe_compose_html(value: str) -> str | None:
    """Return inert clipboard markup or None for a full, explicit text fallback.

    Unlike the read-only mail sanitizer, this retains bounded table structure
    and a finite style palette. It never permits images or resource references.
    Neither input nor output is truncated inside a document.
    """
    if not isinstance(value, str) or not value or len(value) > 200000:
        return None
    parser = _ComposerHTML()
    try:
        parser.feed(value)
        parser.close()
        while parser.stack:
            _, output = parser.stack.pop()
            parser.parts.append("</" + output + ">")
        result = "".join(parser.parts)
        return result if len(result) <= 120000 else None
    except (ValueError, AssertionError, UnicodeError):
        return None
