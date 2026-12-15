"""Discover website candidates from official MCP registry metadata only."""
import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
import unicodedata
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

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


def discover(name, get=registry_get):
    name = safe_text(name, 160)
    if len(name) < 3 or not any(c.isalnum() for c in name):
        return {"candidates": [], "notices": ["A searchable public name is required."]}
    path = "/v0.1/servers?" + urlencode({"search": name, "version": "latest", "limit": 20})
    data = get(path)
    if not isinstance(data, dict) or not isinstance(data.get("servers"), list):
        raise ValueError("Invalid registry results")
    candidates, notices = [], []
    seen = set()
    replacement_budget = 2

    def add(server, meta, source, previous=""):
        website = public_candidate(server.get("websiteUrl"))
        urls = [(website, "publisher_website")] if website else []
        if not website and isinstance(server.get("remotes"), list):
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
                               "previous_server": previous})

    for entry in data["servers"][:20]:
        server, meta = unpack(entry)
        if not server:
            continue
        ident = server["name"]
        namespace, product = ident.casefold().split("/", 1)
        query = name.casefold()
        # Whole component or exact title/name only; no arbitrary substring hits.
        if query not in (ident.casefold(), namespace, product, safe_text(server.get("title")).casefold()) and query not in re.split(r"[._-]", namespace):
            continue
        detail = "/v0.1/servers/" + quote(ident, safe="") + "/versions/latest"
        if meta["status"] == "deprecated":
            message = safe_text(meta.get("statusMessage"))
            notices.append(ident + " is deprecated." + (" " + message if message else ""))
            # Only a declared replacement ID, never an arbitrary URL or instruction.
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
            continue  # Do not offer retired endpoints as current sites.
        add(server, meta, detail)
    metadata = data.get("metadata")
    if isinstance(metadata, dict) and metadata.get("nextCursor"):
        notices.append("Search bounded to the first 20 results; more records may exist.")
    return {"candidates": candidates, "notices": notices[:24], "source": BASE + path}


if __name__ == "__main__":
    try:
        print(json.dumps({"ok": True, "result": discover(sys.argv[1])}, ensure_ascii=False))
    except (IndexError, ValueError, OSError, http.client.HTTPException, RecursionError):
        print(json.dumps({"ok": False, "error": "MCP Registry lookup unavailable. No website was inferred."}))
        sys.exit(1)
