import unittest
from desktop.enkyron_prospect_research import page_kind, research


class ProspectRoutingTests(unittest.TestCase):
    def test_product_pages_not_legal_notices(self):
        for path in ("/solutions/legal", "/ai/solutions/legal", "/ai/legal"):
            self.assertIsNone(page_kind("https://example.com" + path))
        for path, kind in (("/legal", "legal"), ("/customer-terms", "terms"),
                           ("/hub/legal/api-terms-of-service", "terms")):
            self.assertEqual(page_kind("https://example.com" + path), kind)

    def test_multiple_mailboxes_remain_reviewable_with_sources(self):
        root = "https://example.com/"
        def fetch(url, site):
            if url == root:
                return url, '<a href="/contact">Contact</a>'
            return url, '<p>Contact sales@example.com or support@example.com</p>'
        result = research(root, fetch)
        self.assertNotIn("general_email", result["candidates"])
        self.assertEqual({x["value"] for x in result["contact_options"]},
                         {"sales@example.com", "support@example.com"})
        self.assertTrue(all(x["source"] == root + "contact" for x in result["contact_options"]))


if __name__ == "__main__":
    unittest.main()
