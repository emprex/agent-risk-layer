"""Bounded, inert HTML email preview for the native ENKYRON reader.

Never pass the original provider HTML to QTextBrowser.setHtml. Only generated
tags from a tiny allowlist are returned. No active CSS or arbitrary src/href attributes, active
links, scripts, fonts, embedded media or external resources. Up to 12 bounded HTTPS
image references are emitted only after explicit user consent for the Qt image loader.
The original message remains unchanged in the PostgreSQL archive.
"""
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit
import ipaddress


_KEEP = frozenset({
    "p", "div", "span", "b", "strong", "i", "em", "u", "s",
    "h1", "h2", "h3", "h4", "blockquote", "pre", "code",
    "ul", "ol", "li", "table", "thead", "tbody", "tr", "td", "th",
})
# Email layout tables lose their column widths when sanitized. Qt can then
# squeeze nested cells to a single character. Render them as flowing blocks
# instead, retaining all cell contents and the existing inert-resource policy.
_FLOW_TAGS = {tag: "div" for tag in ("table", "thead", "tbody", "tr", "td", "th")}

_VOID = frozenset({"br", "hr"})
_BLOCK_CONTENT = frozenset({
    "script", "style", "head", "title", "svg", "iframe", "object",
    "form", "template", "noscript", "canvas", "video", "audio",
    "applet", "textarea", "select",
})
_BIDI = dict.fromkeys(map(ord, "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"))


def _display_link(value):
    """Render only a bounded http(s) URL as *text*, never a clickable anchor."""
    if not isinstance(value, str) or len(value) > 240:
        return ""
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        return ""
    try:
        parts = urlsplit(value)
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return ""
    if parts.username is not None or parts.password is not None:
        return ""
    return value.translate(_BIDI)


def _mail_image_url(value):
    """Strict URL screen before Qt networking; no credentials, ports or IP literals."""
    if not isinstance(value, str) or not (8 <= len(value) <= 1500):
        return None
    if any(ord(ch) < 33 or ord(ch) == 127 for ch in value):
        return None
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").rstrip(".").lower()
        if (parsed.scheme.lower() != "https" or not host or
                parsed.username is not None or parsed.password is not None or
                parsed.port not in (None, 443) or
                host == "localhost" or host.endswith((".localhost", ".local", ".internal")) or
                "." not in host):
            return None
        try:
            ipaddress.ip_address(host)
            return None
        except ValueError:
            pass
        if not all(part and all(c.isalnum() or c == '-' for c in part)
                   and not part.startswith('-') and not part.endswith('-')
                   for part in host.split('.')):
            return None
    except ValueError:
        return None
    return value.split('#', 1)[0]


class _SafeEmailHTML(HTMLParser):
    def __init__(self, allow_remote_images=False):
        super().__init__(convert_charrefs=True)
        self.allow_remote_images = allow_remote_images is True
        self.result = []
        self.open_tags = []
        self.blocked_tag = None
        self.blocked_nesting = 0
        self.links = []
        self.image_count = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self.blocked_tag:
            if tag == self.blocked_tag:
                self.blocked_nesting += 1
            return
        if tag in _BLOCK_CONTENT:
            self.blocked_tag = tag
            self.blocked_nesting = 1
            return
        if tag == "img":
            alt = next((v for k, v in attrs if k.lower() == "alt"), None)
            alt = (alt or "").strip().translate(_BIDI)[:100]
            src = next((v for k, v in attrs if k.lower() == "src"), None)
            # ENKYRON_INLINE_MAIL_IMAGES_V1: HTTPS only, no raw HTML or local URLs.
            url = _mail_image_url(src)
            if self.allow_remote_images and url and self.image_count < 12:
                self.image_count += 1
                self.result.append('<img src="' + escape(url, quote=True)
                                   + '" alt="' + escape(alt, quote=True) + '">')
            else:
                if alt:
                    self.result.append("<em>" + escape(alt, quote=True) + "</em> ")
            return
        if tag == "a":
            href = next((v for k, v in attrs if k.lower() == "href"), None)
            self.links.append(_display_link(href))
            return
        if tag in _VOID:
            self.result.append("<" + tag + ">")
            return
        if tag in _KEEP and len(self.open_tags) < 64:
            self.open_tags.append(tag)
            self.result.append("<" + _FLOW_TAGS.get(tag, tag) + ">")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.blocked_tag:
            if tag == self.blocked_tag:
                self.blocked_nesting -= 1
                if not self.blocked_nesting:
                    self.blocked_tag = None
            return
        if tag == "a":
            if self.links:
                url = self.links.pop()
                if url:
                    self.result.append(" <small>[Link: " +
                                       escape(url, quote=True) + "]</small>")
            return
        if tag in self.open_tags:
            while self.open_tags:
                last = self.open_tags.pop()
                self.result.append("</" + _FLOW_TAGS.get(last, last) + ">")
                if last == tag:
                    break

    def handle_data(self, data):
        if not self.blocked_tag:
            self.result.append(escape(data.translate(_BIDI), quote=True))

    def handle_entityref(self, name):
        if not self.blocked_tag:
            self.result.append(escape("&" + name + ";", quote=True))

    def handle_charref(self, name):
        if not self.blocked_tag:
            self.result.append(escape("&#" + name + ";", quote=True))


def safe_mail_html(value, allow_remote_images=False, *, limit=20000):
    """Bound untrusted HTML before generating allowlisted Qt markup."""
    if not isinstance(value, str) or not value.strip():
        return ""
    parser = _SafeEmailHTML(allow_remote_images=allow_remote_images)
    try:
        parser.feed(value[:limit])
        parser.close()
    except (ValueError, AssertionError):
        return ""
    while parser.open_tags:
        tag = parser.open_tags.pop()
        parser.result.append("</" + _FLOW_TAGS.get(tag, tag) + ">")
    return "".join(parser.result)[:120000]


class _ArchiveReader(HTMLParser):
    """Extract inert text without collecting URLs, attributes or markup."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.blocked = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if self.blocked:
            if tag == self.blocked:
                self.depth += 1
        elif tag in _BLOCK_CONTENT:
            self.blocked, self.depth = tag, 1
        elif tag == "img":
            alt = next((value for name, value in attrs if name == "alt"), None)
            if alt:
                self.parts.append(" " + alt[:240].translate(_BIDI) + " ")
        elif tag in _VOID or tag in _FLOW_TAGS or tag in {
                "div", "p", "section", "article", "li", "blockquote", "pre",
                "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == self.blocked:
            self.depth -= 1
            if not self.depth:
                self.blocked = None
        elif not self.blocked and tag in {"p", "div", "li", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.blocked:
            self.parts.append(data.translate(_BIDI))


def archive_text(html):
    parser = _ArchiveReader()
    parser.feed(html)
    parser.close()
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines()
                     if line.strip())


if __name__ == "__main__":
    # Isolated, on-demand conversion in the local bridge. No Qt or I/O
    # beyond the bounded document on stdin and plain UTF-8 on stdout.
    import sys
    raw = sys.stdin.buffer.read(2097153)
    if len(raw) > 2097152:
        raise SystemExit(1)
    source = raw.decode("utf-8")
    text = archive_text(source)
    if sys.argv[1:] in (["--reader"], ["--images"]):
        import json
        # Inert formatting only. Avoid clipping inside markup or falling back
        # to a shorter body when a newsletter has excessive layout overhead.
        with_images = sys.argv[1] == "--images"
        markup = safe_mail_html(source, allow_remote_images=with_images, limit=2097152)
        has_images = "<img" in source.lower()
        if len(markup) >= 120000 or markup.count("<") > 3500:
            markup = ""
        text = json.dumps({"text": text, "markup": markup, "images": has_images}, ensure_ascii=False)
    sys.stdout.buffer.write(text.encode("utf-8"))
