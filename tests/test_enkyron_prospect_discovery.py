import unittest
from desktop.enkyron_prospect_discovery import (
    discover, public_candidate, imported_server_ids, qualification_evidence, OFFICIAL
)


def entry(name, website=None, status="active", message=None, **extra):
    return {"server": {"name": name, "websiteUrl": website, **extra},
            "_meta": {OFFICIAL: {"status": status, "isLatest": True, "statusMessage": message}}}


class DiscoveryTests(unittest.TestCase):
    def test_website_and_exact_namespace(self):
        def get(path):
            self.assertIn("search=example", path)
            self.assertIn("version=latest", path)
            return {"servers": [entry("ai.example/server", "https://example.com/docs?token=secret"),
                                entry("ai.notexample/server", "https://other.com/")]}
        result = discover("example", get)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["url"], "https://example.com/docs")
        self.assertEqual(result["candidates"][0]["kind"], "publisher_website")

    def test_rename_petraport(self):
        calls = []
        def get(path):
            calls.append(path)
            if "search=" in path:
                return {"servers": [entry("ai.petraport/agent-commerce", "https://petraport.ai/", "deprecated",
                    "Moved to ai.soldby/agent-commerce (brand rename to SoldByAI).") ]}
            self.assertIn("ai.soldby%2Fagent-commerce/versions/latest", path)
            return entry("ai.soldby/agent-commerce", "https://soldby.ai")
        result = discover("petraport", get)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["url"], "https://soldby.ai/")
        self.assertEqual(result["candidates"][0]["previous_server"], "ai.petraport/agent-commerce")
        self.assertIn("deprecated", result["notices"][0])

    def test_remote_host_is_hint_not_website(self):
        result = discover("example", lambda _: {"servers": [entry("io.github.example/server", remotes=[
            {"url": "https://api.example.com/private/mcp?key=secret"}, {"url": "https://127.0.0.1/"}]) ]})
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["url"], "https://api.example.com/")
        self.assertEqual(result["candidates"][0]["kind"], "remote_host_hint")

    def test_namespace_precedes_remote_mcp_endpoint(self):
        result = discover("pathbound", lambda _: {"servers": [
            entry("ai.pathbound/pathbound", remotes=[{"url": "https://mcp.pathbound.ai/mcp"}])
        ]})
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["url"], "https://pathbound.ai/")
        self.assertEqual(result["candidates"][0]["kind"], "publisher_namespace_hint")

    def test_untrusted_redirect_and_inactive_fail_closed(self):
        for value in ("http://example.com/", "https://user:pass@example.com/", "https://127.0.0.1/",
                      "https://x.local/", "https://example.com:8443/"):
            self.assertIsNone(public_candidate(value))
        old = entry("ai.example/server", "https://example.com/", "deprecated", "Moved to https://evil.com/")
        missing = {"server": {"name": "ai.example/server", "websiteUrl": "https://example.com/"}}
        calls = []
        def get(path):
            calls.append(path)
            return {"servers": [old, missing, entry("ai.example/deleted", "https://example.com/", "deleted")]}
        self.assertEqual(discover("example", get)["candidates"], [])
        self.assertEqual(len(calls), 1)

    def test_perplexity_display_name_fallback_and_namespace_hint(self):
        calls = []
        def get(path):
            calls.append(path)
            if "search=Perplexity+API+Platform" in path:
                return {"servers": []}
            self.assertIn("search=Perplexity&", path)
            return {"servers": [
                entry("com.thirdparty/perplexity", "https://other.com/"),
                entry("ai.perplexity/mcp-server", title="Perplexity API Platform")
            ]}
        result = discover("Perplexity API Platform", get)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(result["candidates"]), 1)
        item = result["candidates"][0]
        self.assertEqual(item["url"], "https://perplexity.ai/")
        self.assertEqual(item["kind"], "publisher_namespace_hint")
        self.assertEqual(item["server"], "ai.perplexity/mcp-server")

    def test_exact_imported_id_precedes_names_and_rejects_external_refs(self):
        references = [
            "https://evil.com/?q=ai.other/mcp",
            "https://registry.modelcontextprotocol.io/?q=ai.perplexity%2Fmcp-server",
            "https://registry.modelcontextprotocol.io/v0.1/servers/ai.perplexity%2Fmcp-server/versions/latest"
        ]
        self.assertEqual(imported_server_ids(references), ["ai.perplexity/mcp-server"])
        calls = []
        def get(path):
            calls.append(path)
            self.assertEqual(path, "/v0.1/servers/ai.perplexity%2Fmcp-server/versions/latest")
            return entry("ai.perplexity/mcp-server", "https://docs.perplexity.ai/")
        result = discover("Perplexity API Platform", get, evidence=references)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["candidates"][0]["url"], "https://docs.perplexity.ai/")

    def test_github_namespace_is_not_website_and_exact_retired_ref_stays_retired(self):
        result = discover("example", lambda _: {"servers": [entry("io.github.example/mcp")]})
        self.assertEqual(result["candidates"], [])
        calls = []
        def get(path):
            calls.append(path)
            return entry("ai.example/mcp", "https://example.com/", "deprecated")
        result = discover("Example API Platform", get, evidence=[
            "https://registry.modelcontextprotocol.io/?q=ai.example%2Fmcp"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["candidates"], [])

    def test_registry_activity_fallback_when_website_has_no_excerpts(self):
        description = "Real-time web search, reasoning, and research through Perplexity's API"
        result = discover("Perplexity API Platform", lambda _: {"servers": [
            entry("ai.perplexity/mcp-server", title="Perplexity API Platform", description=description)
        ]})
        selected = result["candidates"][0]
        self.assertEqual(qualification_evidence(selected["url"], [], selected), [{
            "source": selected["source"],
            "text": "MCP Registry publisher description: " + description
        }])
        self.assertEqual(qualification_evidence(selected["url"], None, selected),
                         qualification_evidence(selected["url"], [], selected))

    def test_registry_activity_requires_selected_current_matching_source(self):
        selected = discover("example", lambda _: {"servers": [
            entry("ai.example/mcp", "https://example.com/", description="API research and agent tools")
        ]})["candidates"][0]
        for bad in ({**selected, "status": "deprecated"},
                    {**selected, "source": "https://other.com/"},
                    {**selected, "activity_description": ""},
                    {**selected, "activity_description": "MCP Registry publisher description: email a@example.com"}):
            self.assertEqual(qualification_evidence(selected["url"], [], bad), [])
        self.assertEqual(qualification_evidence("https://other.com/", [], selected), [])
        self.assertEqual(qualification_evidence(selected["url"], [], None), [])
        empty = discover("example", lambda _: {"servers": [
            entry("ai.example/mcp", "https://example.com/")
        ]})["candidates"][0]
        self.assertEqual(qualification_evidence(empty["url"], [], empty), [])

    def test_website_evidence_preferred_bounded_and_deduplicated(self):
        selected = discover("example", lambda _: {"servers": [
            entry("ai.example/mcp", "https://example.com/", description="API research and agent tools")
        ]})["candidates"][0]
        excerpt = {"source": "https://example.com/about", "text": "Our AI software supports customer teams."}
        evidence = qualification_evidence(selected["url"], [excerpt, excerpt], selected)
        self.assertEqual(len(evidence), 2)
        self.assertEqual(evidence[0], excerpt)
        self.assertEqual(evidence[1]["source"], selected["source"])
        full = [{**excerpt, "text": str(i) + excerpt["text"]} for i in range(8)]
        self.assertEqual(qualification_evidence(selected["url"], full, selected), full)

    def test_ambiguous_candidates_remain_separate(self):
        result = discover("example", lambda _: {"servers": [entry("ai.example/a", "https://one.com/"),
            entry("com.example/b", "https://two.com/")], "metadata": {"nextCursor": "more"}})
        self.assertEqual(len(result["candidates"]), 2)
        self.assertIn("bounded", result["notices"][0])


if __name__ == "__main__":
    unittest.main()
