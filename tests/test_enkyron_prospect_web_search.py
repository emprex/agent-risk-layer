import unittest
from desktop.enkyron_prospect_research import search_public_pages, research

class WebSearchTests(unittest.TestCase):
    def test_no_key_no_request(self):
        self.assertEqual(search_public_pages("example.com", "", lambda _: self.fail("network")), ([], "Web search not configured"))

    def test_bounded_search_only_same_site_page_urls(self):
        def request(payload):
            self.assertEqual(payload["search_depth"], "basic")
            self.assertFalse(payload["auto_parameters"])
            self.assertFalse(payload["include_answer"])
            return {"results": [
                {"url": "https://www.example.com/hub/legal/example-api-terms-of-service", "content": "Legal name: invented"},
                {"url": "https://evil.com/contact"},
                {"url": "https://example.com@evil.com/contact"},
                {"url": "https://example.com/contact?secret=1"},
                {"url": "https://example.com/contact"},
            ]}
        urls, _ = search_public_pages("example.com", "test-key-12345", request)
        self.assertEqual(urls, ["https://www.example.com/hub/legal/example-api-terms-of-service", "https://example.com/contact"])

    def test_direct_retrieval_not_search_snippets_supplies_fields(self):
        def fetch(url, site):
            if url.endswith("/contact"):
                return url, "<p>City: Paris</p><p>Country: France</p>"
            raise ValueError("home unavailable")
        result = research("https://example.com/", fetch, search=lambda _: (
            ["https://example.com/contact"], "Search complete"))
        self.assertEqual(result["candidates"]["city"]["value"], "Paris")
        self.assertEqual(result["candidates"]["country"]["value"], "France")
        self.assertEqual(result["sources"], ["https://example.com/contact"])

    def test_provider_failure_does_not_prevent_direct_research(self):
        def fail(_):
            raise OSError("unavailable")
        urls, status = search_public_pages("example.com", "test-key-12345", fail)
        self.assertEqual(urls, [])
        self.assertIn("unavailable", status)

if __name__ == "__main__":
    unittest.main()
