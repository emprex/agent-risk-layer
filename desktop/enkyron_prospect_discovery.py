"""Discover website candidates from official MCP registry metadata only."""
import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
import unicodedata
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit, urlunsplit

HOST = "registry.modelcontextprotocol.io"
BASE = "https://" + HOST
OFFICIAL = "io.modelcontextprotocol.registry/official"
SERVER = r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}/[A-Za-z0-9][A-Za-z0-9._-]{0,199}"
MAX_BYTES = 1024 * 1024


def safe_text(value, limit=500):
    if not isinstance(value, str) or len(value) > limit:
        return ""
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in value):
        return ""
    return value.strip()


def public_candidate(raw, origin_only=False):
    raw = safe_text(raw)
    if not raw or any(c.isspace() for c in raw):
        return None
    try:
        p = urlsplit(raw)
        host = p.hostname or ""
        if (p.scheme != "https" or p.username or p.password or p.port not in (None, 443)
                or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", host)
                or host.endswith((".local", ".localhost", ".internal", ".test", ".invalid"))
                or host == HOST):
            return None
        return urlunsplit(("https", host, "/" if origin_only else p.path or "/", "", ""))
    except ValueError:
        return None


def registry_get(path):
    # Fixed destination, pinned public IPv4, verified TLS, no redirects or auth.
    if not path.startswith("/v0.1/servers") or len(path) > 1000:
        raise ValueError("Invalid registry request")
    ips = sorted({r[4][0] for r in socket.getaddrinfo(HOST, 443, socket.AF_INET, socket.SOCK_STREAM)})
    if not ips or any(not ipaddress.ip_address(i).is_global or ipaddress.ip_address(i).is_multicast
                      or ipaddress.ip_address(i).is_reserved for i in ips):
        raise ValueError("Non-public registry address")

    class PinnedHTTPS(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection((ips[0], 443), self.timeout)
            try:
                self.sock = self._context.wrap_socket(raw, server_hostname=HOST)
            except BaseException:
                raw.close()
                raise

    conn = PinnedHTTPS(HOST, 443, timeout=4, context=ssl.create_default_context())
    try:
        conn.request("GET", path, headers={"Accept": "application/json", "Accept-Encoding": "identity",
                     "User-Agent": "ENKYRON-Registry-Discovery/1.0"})
        with conn.getresponse() as response:
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise ValueError("Registry response unavailable")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("Compressed registry response refused")
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("Registry response too large")
            return json.loads(data)
    finally:
        conn.close()


def unpack(entry):
    if not isinstance(entry, dict) or not isinstance(entry.get("server"), dict):
        return None, None
    server = entry["server"]
    if not re.fullmatch(SERVER, safe_text(server.get("name"))):
        return None, None
    meta = entry.get("_meta")
    meta = meta.get(OFFICIAL) if isinstance(meta, dict) else None
    if not isinstance(meta, dict) or meta.get("isLatest") is not True or meta.get("status") not in ("active", "deprecated"):
        return None, None
    return server, meta


def imported_server_ids(evidence):
    """Extract only exact identifiers from historical official registry links."""
    ids = []
    if not isinstance(evidence, (list, tuple)):
        return ids
    for raw in evidence[:20]:
        raw = safe_text(raw)
        try:
            p = urlsplit(raw)
            if (p.scheme != "https" or p.hostname not in
                    (HOST, "prod.registry.modelcontextprotocol.io")
                    or p.username or p.password or p.port not in (None, 443)):
                continue
            values = []
            if p.path in ("", "/", "/v0/servers", "/v0.1/servers"):
                for key, items in parse_qs(p.query, max_num_fields=12).items():
                    if key in ("q", "search", "name"):
                        values.extend(items)
            else:
                match = re.fullmatch(r"/v0(?:\.1)?/servers/([^/]+)(?:/versions(?:/[^/]+)?)?/?", p.path)
                if match:
                    values.append(unquote(match.group(1)))
            for value in values:
                if re.fullmatch(SERVER, value) and value not in ids:
                    ids.append(value)
                    if len(ids) == 2:
                        return ids
        except ValueError:
            continue
    return ids


def publisher_domain(ident):
    """Reverse a domain-based namespace, not a GitHub account namespace."""
    namespace = ident.split("/", 1)[0].lower()
    if namespace.startswith(("io.github.", "com.github.", "com.gitlab.", "io.gitlab.")):
        return None
    parts = namespace.split(".")
    return public_candidate("https://" + ".".join(reversed(parts)) + "/") if len(parts) >= 2 else None


def search_names(name):
    short = re.sub(r"(?:\s+(?:api|platform|mcp|server|integration|software))+$",
                   "", name, flags=re.I).strip()
    return list(dict.fromkeys([name] + ([short] if len(short) >= 3 else [])))


def publisher_matches(ident, query):
    namespace = ident.casefold().split("/", 1)[0]
    if query == namespace:
        return True
    parts = namespace.split(".")
    if parts[:2] in (["io", "github"], ["com", "github"], ["com", "gitlab"], ["io", "gitlab"]):
        return len(parts) == 3 and parts[2] == query
    # A namespace component can be a subdomain or jurisdiction, so it is
    # only a matching clue. Never match just a third-party product suffix.
    return len(parts) >= 2 and parts[1] == query


def registry_description(server):
    """Public publisher-supplied activity text, not a verified company fact."""
    description = safe_text(server.get("description"), 450)
    if len(description) < 12 or "@" in description:
        return ""
    return "MCP Registry publisher description: " + description


def qualification_evidence(website, site_evidence, selected=None):
    """Prefer website excerpts, supplement with the explicitly selected server."""
    result = []
    if isinstance(site_evidence, list):
        for item in site_evidence[:8]:
            if not isinstance(item, dict):
                continue
            source = safe_text(item.get("source"))
            excerpt = safe_text(item.get("text"))
            if not public_candidate(source) or not excerpt or "@" in excerpt:
                continue
            row = {"source": source, "text": excerpt}
            if row not in result:
                result.append(row)
    if (isinstance(selected, dict) and selected.get("url") == website
            and selected.get("status") == "active"):
        ident = safe_text(selected.get("server"))
        excerpt = safe_text(selected.get("activity_description"))
        source = BASE + "/v0.1/servers/" + quote(ident, safe="") + "/versions/latest"
        if (re.fullmatch(SERVER, ident) and selected.get("source") == source
                and excerpt.startswith("MCP Registry publisher description: ")
                and "@" not in excerpt and len(result) < 8):
            row = {"source": source, "text": excerpt}
            if row not in result:
                result.append(row)
    return result


def discover(name, get=registry_get, evidence=()):
    name = safe_text(name, 160)
    if len(name) < 3 or not any(c.isalnum() for c in name):
        return {"candidates": [], "notices": ["A searchable public name is required."]}
    candidates, notices = [], []
    seen = set()
    replacement_budget = 2
    paths = []
    processed = set()
    lookup_ok = False

    def add(server, meta, source, previous=""):
        website = public_candidate(server.get("websiteUrl"))
        urls = [(website, "publisher_website")] if website else []
        if not website:
            # A publisher namespace is a better website hint than a tool endpoint.
            # Neither is proof of company identity; retain explicit human selection.
            domain = publisher_domain(server["name"])
            if domain:
                urls.append((domain, "publisher_namespace_hint"))
            elif isinstance(server.get("remotes"), list):
                for remote in server["remotes"][:5]:
                    if isinstance(remote, dict):
                        url = public_candidate(remote.get("url"), origin_only=True)
                        if url:
                            urls.append((url, "remote_host_hint"))
        for url, kind in urls:
            key = (url, server["name"])
            if key in seen or len(candidates) >= 12:
                continue
            seen.add(key)
            candidates.append({"url": url, "kind": kind, "server": server["name"],
                               "status": meta["status"], "source": BASE + source,
                               "previous_server": previous,
                               "activity_description": registry_description(server)})

    def process(server, meta, detail):
        nonlocal replacement_budget
        ident = server["name"]
        if ident in processed:
            return
        processed.add(ident)
        if meta["status"] == "deprecated":
            message = safe_text(meta.get("statusMessage"))
            notices.append(ident + " is deprecated." + (" " + message if message else ""))
            moved = re.match(r"^Moved to (" + SERVER + r")(?=\s|$)", message, re.I)
            if moved and replacement_budget and moved.group(1).casefold() != ident.casefold():
                replacement_budget -= 1
                replacement = moved.group(1)
                target = "/v0.1/servers/" + quote(replacement, safe="") + "/versions/latest"
                try:
                    new, new_meta = unpack(get(target))
                    if new and new["name"] == replacement and new_meta["status"] == "active":
                        add(new, new_meta, target, ident)
                except (ValueError, OSError, http.client.HTTPException, RecursionError):
                    notices.append("Declared replacement could not be retrieved: " + replacement)
            return  # Do not offer retired endpoints as current sites.
        add(server, meta, detail)

    # Prefer exact historical identifiers over similarity to a display name.
    # If a historical server is found, never replace it with a namesake.
    exact_found = False
    for ident in imported_server_ids(evidence):
        detail = "/v0.1/servers/" + quote(ident, safe="") + "/versions/latest"
        paths.append(detail)
        try:
            server, meta = unpack(get(detail))
            if server and server["name"] == ident:
                lookup_ok = exact_found = True
                notices.append("Exact imported registry reference: " + ident)
                process(server, meta, detail)
            else:
                notices.append("Imported registry reference no longer current: " + ident)
        except (ValueError, OSError, http.client.HTTPException, RecursionError):
            notices.append("Imported registry reference unavailable: " + ident)

    if not exact_found:
        for term in search_names(name):
            path = "/v0.1/servers?" + urlencode({"search": term, "version": "latest", "limit": 20})
            paths.append(path)
            try:
                data = get(path)
                if not isinstance(data, dict) or not isinstance(data.get("servers"), list):
                    raise ValueError("Invalid registry results")
                lookup_ok = True
            except (ValueError, OSError, http.client.HTTPException, RecursionError):
                notices.append("Registry search unavailable: " + term)
                continue
            for entry in data["servers"][:20]:
                server, meta = unpack(entry)
                if not server:
                    continue
                ident = server["name"]
                title = safe_text(server.get("title")).casefold()
                query = term.casefold()
                if not (ident.casefold() == query
                        or publisher_matches(ident, query)
                        or (" " in name and title == name.casefold())):
                    continue
                detail = "/v0.1/servers/" + quote(ident, safe="") + "/versions/latest"
                process(server, meta, detail)
            metadata = data.get("metadata")
            if isinstance(metadata, dict) and metadata.get("nextCursor"):
                notices.append("Search bounded to the first 20 results; more records may exist.")
            if candidates:
                break
    if not lookup_ok:
        raise ValueError("Registry lookup unavailable")
    return {"candidates": candidates, "notices": notices[:24],
            "source": BASE + paths[0] if paths else BASE,
            "searches": [BASE + path for path in paths]}


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1:
            result = discover(sys.argv[1])
        else:
            raw = sys.stdin.buffer.read(24001)
            if len(raw) > 24000:
                raise ValueError("Discovery input too large")
            request = json.loads(raw)
            if (not isinstance(request, dict) or set(request) != {"name", "evidence"}
                    or not isinstance(request["evidence"], list)):
                raise ValueError("Invalid discovery input")
            result = discover(request["name"], evidence=request["evidence"])
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False))
    except (IndexError, ValueError, OSError, http.client.HTTPException, RecursionError):
        print(json.dumps({"ok": False, "error": "MCP Registry lookup unavailable. No website was inferred."}))
        sys.exit(1)
