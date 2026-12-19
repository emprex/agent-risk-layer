import unittest
from desktop.enkyron_prospect_research import research, text_candidates


class ContractIdentityTests(unittest.TestCase):
    def test_contract_customer_and_provider(self):
        html = '<p>These Customer Terms and Conditions (the “Agreement”) set forth terms between Customer (as defined below) and Example Web Systems Inc., a Delaware corporation.</p>'
        self.assertIn(("legal_name", "Example Web Systems Inc.", 160), text_candidates(html, "terms", "example.com"))

    def test_binding_contract_and_alias(self):
        html = '<p>These Terms of Use are a binding contract between you and EXAMPLE WEB SYSTEMS INC. (“Example,” “we” and “us”).</p>'
        self.assertIn(("legal_name", "EXAMPLE WEB SYSTEMS INC.", 160), text_candidates(html, "terms", "example.com"))

    def test_case_variants_merge_without_conflict(self):
        root = "https://example.com/"
        def fetch(url, site):
            if url == root:
                return url, '<a href="/customer-terms">Customer terms</a><a href="/terms-of-service">Terms</a>'
            name = "Example Web Systems Inc." if url.endswith("customer-terms") else "EXAMPLE WEB SYSTEMS INC."
            return url, '<p>These Terms of Use are a binding contract between you and ' + name + ' (“Example”).</p>'
        result = research(root, fetch)
        self.assertEqual(result["candidates"]["legal_name"]["value"], "Example Web Systems Inc.")
        self.assertNotIn("legal_name", result["conflicts"])

    def test_unrelated_vendor_not_extracted(self):
        self.assertFalse(text_candidates('<p>Our services integrate with Other Systems Inc., a Delaware corporation.</p>', "terms", "example.com"))


if __name__ == "__main__":
    unittest.main()
