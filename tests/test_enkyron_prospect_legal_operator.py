import unittest
from desktop.enkyron_prospect_research import text_candidates, research


class LegalOperatorTests(unittest.TestCase):
    def test_explicit_operator_and_country(self):
        html = "<p>This service is operated by Example Systems Inc. with offices abroad.</p><p>Country: Georgia</p>"
        values = text_candidates(html, "terms", "example.com")
        self.assertIn(("legal_name", "Example Systems Inc", 160), values)
        self.assertIn(("country", "Georgia", 90), values)

    def test_third_party_mention_not_identity(self):
        html = "<p>Our service integrates with Example Systems Inc.</p>"
        self.assertFalse(text_candidates(html, "terms", "example.com"))

    def test_conflicting_operators_not_prefilled(self):
        root = "https://example.com/"
        def fetch(url, site):
            if url == root:
                return url, '<a href="/legal">Legal</a><a href="/terms">Terms</a>'
            return url, "<p>Legal entity: " + ("First LLC" if url.endswith("/legal") else "Second LLC") + "</p>"
        result = research(root, fetch)
        self.assertNotIn("legal_name", result["candidates"])
        self.assertIn("legal_name", result["conflicts"])


if __name__ == "__main__":
    unittest.main()
