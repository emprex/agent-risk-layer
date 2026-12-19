"""Bounded, read-only public website research. No CRM, AI, or mail authority."""
import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

MAX_BYTES = 2 * 1024 * 1024
MAX_PAGES = 6
MAX_SITEMAPS = 3
MAX_SITEMAP_URLS = 24
GENERIC_ROLES = r"info|hello|contact|sales|enquiries|inquiries|business|support|api|partnerships|founders|founder"
GENERIC = re.compile(r"(?:" + GENERIC_ROLES + r")@([a-z0-9.-]+\.[a-z]{2,})", re.I)
PUBLISHED_MAILBOX = re.compile(r"(?<![\w.+-])(?:" + GENERIC_ROLES + r")@[a-z0-9.-]+\.[a-z]{2,63}(?![\w-]|\.[\w.-])", re.I)
ORG_TYPES = {"Organization", "Corporation", "LocalBusiness", "SoftwareCompany"}
PAGE_SLUGS = {
    "legal": {"legal", "legal-notice", "legal-notices", "mentions-legales", "imprint", "impressum"},
    "contact": {"contact", "contact-us", "nous-contacter"},
    "about": {"about", "about-us", "company", "a-propos"},
    "privacy": {"privacy", "privacy-policy", "politique-de-confidentialite"},
    "terms": {"terms", "terms-of-service", "terms-and-conditions", "api-terms-of-service", "customer-terms", "cgu", "cgv"},
}
COUNTRY_ALIASES = {
    "France": ("fr", "france"), "United Kingdom": ("gb", "uk", "united kingdom", "royaume-uni"),
    "United States": ("us", "usa", "united states", "united states of america", "états-unis"),
    "Germany": ("de", "germany", "allemagne", "deutschland"),
    "Spain": ("es", "spain", "espagne", "españa"), "Italy": ("it", "italy", "italie", "italia"),
    "Netherlands": ("nl", "netherlands", "the netherlands", "pays-bas"),
    "Belgium": ("be", "belgium", "belgique"), "Switzerland": ("ch", "switzerland", "suisse"),
    "Ireland": ("ie", "ireland", "irlande"), "Canada": ("ca", "canada"),
    "Australia": ("au", "australia", "australie"), "India": ("in", "india", "inde"),
    "Singapore": ("sg", "singapore", "singapour"), "Portugal": ("pt", "portugal"),
    "Sweden": ("se", "sweden", "suède"), "Denmark": ("dk", "denmark", "danemark"),
    "Norway": ("no", "norway", "norvège"), "Finland": ("fi", "finland", "finlande"),
    "Austria": ("at", "austria", "autriche"), "Poland": ("pl", "poland", "pologne"),
    "Japan": ("jp", "japan", "japon"), "South Korea": ("kr", "south korea", "corée du sud"),
    "Brazil": ("br", "brazil", "brésil"), "Israel": ("il", "israel", "israël"),
    "United Arab Emirates": ("ae", "united arab emirates", "émirats arabes unis"),
    "Georgia": ("ge", "georgia", "géorgie"),
}
COUNTRIES = {alias: country for country, aliases in COUNTRY_ALIASES.items() for alias in aliases}
VISIBLE_COUNTRIES = {alias: country for alias, country in COUNTRIES.items() if len(alias) > 3}


def page_kind(url):
    parts = urlsplit(url).path.lower().strip("/").split("/")
    if any(part in {"solutions", "industries", "use-cases", "blog", "products"} for part in parts[:-1]):
        return None
    slug = parts[-1]
    if slug == "legal" and len(parts) > 1 and parts[-2] == "ai":
        return None
    return next((kind for kind, slugs in PAGE_SLUGS.items()
                 if slug in slugs or (kind in ("terms", "privacy") and any(
                     slug.endswith("-" + suffix) for suffix in slugs))), None)


def country_name(value):
    return COUNTRIES.get(value.casefold(), value) if isinstance(value, str) else value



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


def fetch_document(url, site, content_types):
    # Resolve and pin the validated IPv4 address; never follow off-site redirects.
    for _ in range(3):
        url = public_url(url, site)
        p = urlsplit(url)
        conn = PublicHTTPS(p.hostname, public_addresses(p.hostname)[0])
        try:
            conn.request("GET", p.path, headers={"Accept": ", ".join(content_types),
                         "User-Agent": "ENKYRON-Public-Research/1.0", "Accept-Encoding": "identity"})
            with conn.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location:
                        raise ValueError("Redirect without location")
                    url = public_url(urljoin(url, location), site)
                    continue
                if response.status != 200:
                    raise ValueError("HTTP " + str(response.status))
                if response.headers.get_content_type() not in content_types:
                    raise ValueError("Unexpected content type")
                if response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise ValueError("Compressed response refused")
                data = response.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise ValueError("Page exceeds research size limit")
                return url, data.decode("utf-8", "replace")
        finally:
            conn.close()
    raise ValueError("Redirect limit reached")


def fetch_html(url, site):
    return fetch_document(url, site, ("text/html", "application/xhtml+xml"))


def fetch_sitemap(url, site):
    return fetch_document(url, site, ("application/xml", "text/xml"))


def sitemap_candidates(root, site, fetch=fetch_sitemap):
    """Discover same-site HTML candidates; never treat XML as evidence."""
    pending = [urljoin(root, "/sitemap.xml")]
    seen = set()
    candidates = set()
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    while pending and len(seen) < MAX_SITEMAPS:
        url = pending.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            final, xml = fetch(url, site)
            public_url(final, site)
            # Reject DTD/entity declarations before parsing untrusted XML.
            if not isinstance(xml, str) or len(xml.encode("utf-8")) > MAX_BYTES:
                continue
            if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", xml, re.I) or "\x00" in xml:
                continue
            tree = ET.fromstring(xml)
            if tree.tag in (ns + "urlset", "urlset"):
                child = ns + "url" if tree.tag.startswith(ns) else "url"
                is_index = False
            elif tree.tag in (ns + "sitemapindex", "sitemapindex"):
                child = ns + "sitemap" if tree.tag.startswith(ns) else "sitemap"
                is_index = True
            else:
                continue
            loc = ns + "loc" if tree.tag.startswith(ns) else "loc"
            for item in tree.iterfind(child):
                try:
                    target = public_url(item.findtext(loc), site)
                except (ValueError, TypeError):
                    continue
                if is_index:
                    if (urlsplit(target).path.lower().endswith(".xml")
                            and target not in seen and target not in pending
                            and len(pending) < MAX_SITEMAPS):
                        pending.append(target)
                elif page_kind(target):
                    candidates.add(target)
        except (OSError, ValueError, http.client.HTTPException, ET.ParseError, RecursionError):
            continue
    order = ("legal", "contact", "terms", "about", "privacy")
    return sorted(candidates, key=lambda url: (order.index(page_kind(url)), url))[:MAX_SITEMAP_URLS]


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



class PublishedText(HTMLParser):
    """Bounded HTML text blocks; no scripts, rendering, or interpretation."""
    BLOCKS = {"address", "article", "aside", "div", "dl", "dt", "dd", "footer", "header",
              "h1", "h2", "h3", "h4", "li", "main", "nav", "p", "section", "td", "th", "br"}
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
            "param", "source", "track", "wbr"}
    SKIP = {"head", "script", "style", "template", "noscript", "svg", "form"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.hidden = 0
        self.chunks = []
        self.blocks = []

    def flush(self):
        value = clean(" ".join(self.chunks), 1000)
        self.chunks = []
        if value and len(self.blocks) < 2000:
            self.blocks.append(value)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        hidden = (tag in self.SKIP or "hidden" in attrs
                  or (attrs.get("aria-hidden") or "").lower() == "true"
                  or bool(re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)",
                                    attrs.get("style") or "", re.I)))
        if tag in self.BLOCKS or hidden:
            self.flush()
        if tag not in self.VOID:
            if len(self.stack) >= 256:
                raise ValueError("HTML nesting limit")
            self.stack.append((tag, hidden))
            self.hidden += int(hidden)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in self.BLOCKS:
            self.flush()
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                self.hidden -= sum(int(hidden) for _, hidden in self.stack[i:])
                del self.stack[i:]
                break

    def handle_data(self, data):
        if not self.hidden and len(self.blocks) < 2000:
            self.chunks.append(data)


LABELS = (
    ("legal_name", r"(?:legal name|registered company name|raison sociale|dénomination sociale)", 160),
    ("registration_number", r"(?:company registration number|registration number|company number|siren|siret|numéro d'immatriculation)", 40),
    ("sector", r"(?:industry|sector|secteur d'activité)", 120),
    ("city", r"(?:city|ville)", 120),
    ("country", r"(?:country|pays)", 90),
    ("general_phone", r"(?:telephone|phone|téléphone)", 80),
)


def text_candidates(html, kind, site=None):
    # Only extract explicit identity/location statements on appropriate pages.
    if kind not in ("legal", "contact", "about", "terms", "privacy"):
        return []
    parser = PublishedText()
    parser.feed(html)
    parser.close()
    parser.flush()
    results = []
    for index, block in enumerate(parser.blocks):
        if kind in ("legal", "terms", "privacy"):
            # Contract introductions identify the provider even without a label.
            # Require both a contractual predicate and an explicit corporate suffix
            # followed by a definition or jurisdiction; never scan arbitrary mentions.
            contract = re.search(
                r"^(?:these\s+(?:customer\s+)?terms(?:\s+and\s+conditions|\s+of\s+(?:use|service))?|this\s+agreement)\b.{0,400}?\bbetween\s+(?:you|customer(?:\s*\([^)]{1,120}\))?)\s+and\s+"
                r"([A-Za-zÀ-ž0-9][A-Za-zÀ-ž0-9 &,'’-]{1,140}?\s+(?:Inc\.?|LLC|Ltd\.?|Limited|Corporation|Corp\.?|GmbH|SAS|PLC))"
                r"(?=\s*(?:,\s+(?:a|an)\s+|\(\s*[“\"']))",
                block, re.I)
            if contract:
                value = clean(contract.group(1), 160)
                if value:
                    results.append(("legal_name", value, 160))
            # Explicit legal operator statements, not arbitrary company mentions.
            identity = re.match(r"^(?:this (?:website|service|platform) is operated by|(?:website|service|platform) operator\s*:|legal entity\s*:|contracting entity\s*:)\s+([A-Za-zÀ-ž0-9][A-Za-zÀ-ž0-9 &,'().-]{1,155}?)(?=\s+(?:with|registered|located|having|whose|and having)\b|[.;]\s|$)", block, re.I)
            if identity:
                value = clean(identity.group(1).rstrip(" ."), 160)
                if value:
                    results.append(("legal_name", value, 160))
        if kind in ("legal", "terms", "privacy") or (kind == "contact" and re.match(r"^contact\s+", block, re.I)):
            # Legal prose or explicit contact instructions only; preserve strict contact-card rules.
            for match in PUBLISHED_MAILBOX.finditer(block):
                email = match.group(0)
                mailbox = GENERIC.fullmatch(email)
                if mailbox and (site is None or site_key(mailbox.group(1).lower()) == site):
                    results.append(("general_email", email, 254))
        for field, label, limit in LABELS:
            match = re.fullmatch(label + r"\s*[:：]\s*(.+)", block, re.I)
            if match:
                value = match.group(1)
            elif re.fullmatch(label + r"\s*[:：]?", block, re.I) and index + 1 < len(parser.blocks):
                value = parser.blocks[index + 1]
            else:
                continue
            if field == "registration_number" and not re.fullmatch(r"(?=.*\d)[A-Za-z0-9 .-]{3,40}", value):
                continue
            if field == "general_phone" and not re.fullmatch(r"\+?[\d ()-]{7,30}", value):
                continue
            if field == "country":
                value = VISIBLE_COUNTRIES.get(value.casefold(), "")
            value = clean(value, limit)
            if value:
                results.append((field, value, limit))
        if kind == "contact":
            # Contact cards can combine a generic mailbox and a location in
            # one HTML text block. Only split an explicit mailbox prefix;
            # never infer a location from arbitrary surrounding prose.
            location_block = block
            combined = re.fullmatch(r"(?:e-?mail\s*[:：]\s*)?(\S+@\S+)\s+(.+)", block, re.I)
            mailbox = GENERIC.fullmatch(combined.group(1)) if combined else None
            if mailbox and (site is None or site_key(mailbox.group(1).lower()) == site):
                location_block = combined.group(2)
            # A published contact location is not proof of a registered office.
            location = re.fullmatch(r"([\wÀ-ÖØ-öø-ÿ .'-]{2,80}),\s*([^,]{4,60})", location_block)
            if location:
                city, country = location.groups()
                normalized = VISIBLE_COUNTRIES.get(country.strip().casefold())
                if normalized and not any(c.isdigit() for c in city):
                    results.extend([("city", city.strip(), 120), ("country", normalized, 90)])
                    if location_block != block:
                        results.append(("general_email", combined.group(1), 254))
            email = re.fullmatch(r"(?:e-?mail\s*[:：]\s*)?(\S+@\S+)", block, re.I)
            if email and GENERIC.fullmatch(email.group(1)):
                results.append(("general_email", email.group(1), 254))
    return results


ACTIVITY_WORDS = re.compile(
    r"\b(?:ai|artificial intelligence|mcp|agents?|agentic|platform|software|"
    r"customer success|account management|automation|automatisation|saas|api|"
    r"intelligence artificielle|solutions?|services?)\b", re.I
)


def activity_snippets(html, descriptions):
    """Select short published business-text excerpts, not instructions."""
    parser = PublishedText()
    try:
        parser.feed(html)
        parser.close()
        parser.flush()
    except (ValueError, RecursionError):
        return []
    ranked = sorted(
        (b for b in parser.blocks if 45 <= len(b) <= 500 and ACTIVITY_WORDS.search(b)),
        key=lambda b: -len(set(m.group(0).lower() for m in ACTIVITY_WORDS.finditer(b)))
    )
    return list(dict.fromkeys(b for b in [*descriptions, *ranked]
                              if 20 <= len(b) <= 500 and "@" not in b))[:3]


def recommend_outreach_contact(options):
    """Prefer published business mailboxes; ties require human choice."""
    priority = {"partnerships": 0, "business": 0, "sales": 1,
                "hello": 2, "contact": 2, "enquiries": 2, "inquiries": 2,
                "info": 3, "founders": 4, "founder": 4}
    ranked = [(priority[item["role_hint"]], item) for item in options
              if item["role_hint"] in priority]
    if not ranked:
        return options[0] if len(options) == 1 else None
    best = min(rank for rank, _ in ranked)
    choices = [item for rank, item in ranked if rank == best]
    return choices[0] if len(choices) == 1 else None


def research(raw, fetch=fetch_html, discover=None):
    first = public_url(raw)
    site = site_key(urlsplit(first).hostname)
    root = "https://" + urlsplit(first).hostname + "/"
    # Custom fixture fetchers stay network-free unless discovery is injected.
    if discover is None:
        discover = sitemap_candidates if fetch is fetch_html else lambda root, site: []
    pending = list(dict.fromkeys([root, first, *discover(root, site)]))
    seen = set()
    values = {}
    home_descriptions = {}
    fallback_descriptions = {}
    activity_evidence = []
    sources = []
    errors = []
    failure_reasons = {}

    def rank(url):
        if url == root:
            return -2
        if url == first:
            return -1
        kind = page_kind(url)
        return ("legal", "contact", "terms", "about", "privacy").index(kind) if kind else 9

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
        except (OSError, ValueError, http.client.HTTPException, RecursionError) as exc:
            errors.append(url)
            # Do not expose arbitrary remote response text or exception arguments.
            reason = str(exc) if type(exc) is ValueError else ""
            safe_reasons = {"Unexpected content type", "Compressed response refused",
                            "Page exceeds research size limit", "Non-public destination refused",
                            "Only HTTPS pages on the selected public website are allowed",
                            "Redirect limit reached", "Redirect without location"}
            failure_reasons[url] = reason if reason in safe_reasons or re.fullmatch(r"HTTP [1-5][0-9]{2}", reason) else type(exc).__name__
            if url == root and not pending:
                pending.extend(urljoin(root, path) for path in ("/contact", "/about", "/legal", "/terms-of-service", "/privacy-policy"))
            continue
        if final not in sources:
            sources.append(final)
        if url in (root, first) or page_kind(final) == "about":
            for snippet in activity_snippets(html, page.descriptions):
                if len(activity_evidence) < 8 and not any(
                        item["text"] == snippet for item in activity_evidence):
                    activity_evidence.append({"source": final, "text": snippet})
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
                propose("country", country_name(address.get("addressCountry")), final, 90)
            if isinstance(org.get("email"), str):
                page.emails.append(org["email"].removeprefix("mailto:"))
        if url == root:
            for description in page.descriptions:
                home_descriptions.setdefault(description, final)
        elif url == first:
            for description in page.descriptions:
                fallback_descriptions.setdefault(description, final)
        try:
            for field, value, limit in text_candidates(html, page_kind(final) or page_kind(url), site):
                if field == "general_email":
                    page.emails.append(value)
                else:
                    propose(field, value, final, limit)
        except (ValueError, RecursionError):
            # Keep previously extracted structured data if text parsing fails.
            pass
        for email in page.emails:
            match = GENERIC.fullmatch(email.strip())
            if match and site_key(match.group(1).lower()) == site:
                propose("general_email", email.strip(), final, 254)
        for link in page.links:
            try:
                target = public_url(urljoin(final, link), site)
            except (ValueError, TypeError):
                continue
            if page_kind(target) and target not in seen and target not in pending:
                pending.append(target)
        pending = sorted(set(pending), key=lambda target: (rank(target), target))[:24]
    # Preserve the imported product context, except for documentation and
    # identity pages whose metadata does not describe the actual offering.
    path_parts = urlsplit(first).path.lower().strip("/").split("/")
    is_product_page = (first != root and not page_kind(first)
                       and not any(part in {"docs", "documentation", "api", "reference",
                                            "help", "support", "blog"} for part in path_parts))
    if is_product_page and fallback_descriptions:
        values["description"] = fallback_descriptions
    elif home_descriptions:
        values["description"] = home_descriptions
    elif "description" not in values and fallback_descriptions:
        values["description"] = fallback_descriptions
    contact_options = [{"value": email, "source": source,
                        "role_hint": email.split("@", 1)[0].lower()}
                       for email, source in values.get("general_email", {}).items()]
    # Case and terminal punctuation alone do not constitute different entities.
    # Retain the original published spelling, preferring mixed case when available.
    if "legal_name" in values:
        normalized = {}
        for value, source in values["legal_name"].items():
            key = value.casefold().rstrip(". ")
            previous = normalized.get(key)
            if previous is None or (previous[0].isupper() and not value.isupper()):
                normalized[key] = (value, source)
        values["legal_name"] = dict(normalized.values())
    candidates = {field: {"value": next(iter(items)), "source": next(iter(items.values())),
                           "status": "published_candidate"}
                  for field, items in values.items() if len(items) == 1}
    return {"website": first, "sources": sources, "unavailable_pages": errors,
            "candidates": candidates, "conflicts": [k for k, v in values.items() if len(v) > 1],
            "activity_evidence": activity_evidence,
            "failure_reasons": failure_reasons,
            "contact_options": contact_options,
            "recommended_contact": recommend_outreach_contact(contact_options),
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "notice": "Published candidates only; not independently verified. No CRM or email action performed."}


if __name__ == "__main__":
    try:
        result = research(sys.argv[1])
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False))
    except (IndexError, ValueError, OSError):
        print(json.dumps({"ok": False, "error": "Research requires an accessible public HTTPS website."}))
        sys.exit(1)
