import unittest
from desktop.enkyron_prospect_discovery import discover, public_candidate, OFFICIAL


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
        result = discover("example", lambda _: {"servers": [entry("ai.example/server", remotes=[
            {"url": "https://api.example.com/private/mcp?key=secret"}, {"url": "https://127.0.0.1/"}]) ]})
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["url"], "https://api.example.com/")
        self.assertEqual(result["candidates"][0]["kind"], "remote_host_hint")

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

    def test_ambiguous_candidates_remain_separate(self):
        result = discover("example", lambda _: {"servers": [entry("ai.example/a", "https://one.com/"),
            entry("com.example/b", "https://two.com/")], "metadata": {"nextCursor": "more"}})
        self.assertEqual(len(result["candidates"]), 2)
        self.assertIn("bounded", result["notices"][0])


if __name__ == "__main__":
    unittest.main()
