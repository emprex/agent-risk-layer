"""Bounded, read-only public website research. No CRM, AI, or mail authority."""
import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
import unicodedata
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

MAX_BYTES = 512 * 1024
MAX_PAGES = 4
GENERIC = re.compile(r"(?:info|hello|contact|sales|enquiries|inquiries|business|support)@([a-z0-9.-]+\.[a-z]{2,})", re.I)
ORG_TYPES = {"Organization", "Corporation", "LocalBusiness", "SoftwareCompany"}


def site_key(host):
    return host.removeprefix("www.")


def public_url(raw, site=None):
    if not isinstance(raw, str) or not raw or len(raw) > 500 or any(ord(c) < 33 for c in raw):
        raise ValueError("Invalid public website URL")
    p = urlsplit(raw)
    host = p.hostname or ""
    if (p.scheme != "https" or p.username or p.password or p.port not in (None, 443)
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", host)
            or (site is not None and site_key(host) != site)):
        raise ValueError("Only HTTPS pages on the selected public website are allowed")
    return urlunsplit(("https", host, p.path or "/", "", ""))


def public_addresses(host):
    ips = {row[4][0] for row in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)}
    if not ips or any(not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast
                      or ipaddress.ip_address(ip).is_reserved for ip in ips):
        raise ValueError("Non-public destination refused")
    return sorted(ips)


class PublicHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, address):
        super().__init__(host, 443, timeout=4, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        raw = socket.create_connection((self.address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def fetch_html(url, site):
    # Resolve and pin the validated IPv4 address; never follow off-site redirects.
    for _ in range(3):
        url = public_url(url, site)
        p = urlsplit(url)
        conn = PublicHTTPS(p.hostname, public_addresses(p.hostname)[0])
        try:
            conn.request("GET", p.path, headers={"Accept": "text/html,application/xhtml+xml",
                         "User-Agent": "ENKYRON-Public-Research/1.0", "Accept-Encoding": "identity"})
            with conn.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location:
                        raise ValueError("Redirect without location")
                    url = public_url(urljoin(url, location), site)
                    continue
                if response.status != 200 or response.headers.get_content_type() not in ("text/html", "application/xhtml+xml"):
                    raise ValueError("Public HTML page unavailable")
                if response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise ValueError("Compressed response refused")
                data = response.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise ValueError("Page exceeds research size limit")
                return url, data.decode("utf-8", "replace")
        finally:
            conn.close()
    raise ValueError("Redirect limit reached")


def clean(value, limit):
    if not isinstance(value, str):
        return ""
    value = " ".join(value.split())
    return value if value and len(value) <= limit and not any(ord(c) < 32 or ord(c) == 127 or unicodedata.category(c) == "Cf" for c in value) else ""


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.emails = []
        self.descriptions = []
        self.organizations = []
        self.json_script = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            href = attrs.get("href") or ""
            if href.lower().startswith("mailto:"):
                self.emails.append(unquote(href[7:].split("?", 1)[0]))
            elif href:
                self.links.append(href)
        elif tag == "meta" and (attrs.get("name") or "").lower() == "description":
            value = clean(attrs.get("content"), 500)
            if value:
                self.descriptions.append(value)
        elif tag == "script" and (attrs.get("type") or "").lower() == "application/ld+json":
            self.json_script = []

    def handle_data(self, data):
        if self.json_script is not None:
            self.json_script.append(data)

    def handle_endtag(self, tag):
        if tag != "script" or self.json_script is None:
            return
        raw = "".join(self.json_script)
        self.json_script = None
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            return
        stack = [data]
        for _ in range(100):
            if not stack:
                break
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node[:100])
            elif isinstance(node, dict):
                kind = node.get("@type")
                kinds = kind if isinstance(kind, list) else [kind]
                if any(isinstance(k, str) and k in ORG_TYPES for k in kinds):
                    self.organizations.append(node)
                if "@graph" in node:
                    stack.append(node["@graph"])


def research(raw, fetch=fetch_html):
    first = public_url(raw)
    site = site_key(urlsplit(first).hostname)
    root = "https://" + urlsplit(first).hostname + "/"
    pending = list(dict.fromkeys([first, root]))
    seen = set()
    values = {}
    sources = []
    errors = []

    def propose(field, value, source, limit):
        value = clean(value, limit)
        if value:
            values.setdefault(field, {}).setdefault(value, source)

    while pending and len(seen) < MAX_PAGES:
        url = pending.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            final, html = fetch(url, site)
            final = public_url(final, site)
            page = Page()
            page.feed(html)
        except (OSError, ValueError, http.client.HTTPException, RecursionError):
            errors.append(url)
            continue
        if final not in sources:
            sources.append(final)
        for org in page.organizations:
            org_url = org.get("url")
            if org_url:
                try:
                    public_url(urljoin(final, org_url), site)
                except (ValueError, TypeError):
                    continue
            propose("legal_name", org.get("legalName"), final, 160)
            propose("description", org.get("description"), final, 500)
            propose("sector", org.get("industry"), final, 120)
            propose("general_phone", org.get("telephone"), final, 80)
            address = org.get("address")
            if isinstance(address, dict):
                propose("city", address.get("addressLocality"), final, 120)
                propose("country", address.get("addressCountry"), final, 90)
            if isinstance(org.get("email"), str):
                page.emails.append(org["email"].removeprefix("mailto:"))
        if final == root or len(sources) == 1:
            for description in page.descriptions:
                propose("description", description, final, 500)
        for email in page.emails:
            match = GENERIC.fullmatch(email.strip())
            if match and site_key(match.group(1).lower()) == site:
                propose("general_email", email.strip(), final, 254)
        for link in page.links:
            try:
                target = public_url(urljoin(final, link), site)
            except (ValueError, TypeError):
                continue
            if (re.search(r"/(?:about|contact|company|legal|imprint|privacy|terms)(?:[/-]|$)", urlsplit(target).path, re.I)
                    and target not in seen and target not in pending and len(pending) < 12):
                pending.append(target)
    candidates = {field: {"value": next(iter(items)), "source": next(iter(items.values())),
                           "status": "published_candidate"}
                  for field, items in values.items() if len(items) == 1}
    return {"website": first, "sources": sources, "unavailable_pages": errors,
            "candidates": candidates, "conflicts": [k for k, v in values.items() if len(v) > 1],
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "notice": "Published candidates only; not independently verified. No CRM or email action performed."}


if __name__ == "__main__":
    try:
        result = research(sys.argv[1])
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False))
    except (IndexError, ValueError, OSError):
        print(json.dumps({"ok": False, "error": "Research requires an accessible public HTTPS website."}))
        sys.exit(1)
