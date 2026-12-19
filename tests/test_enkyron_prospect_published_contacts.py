import unittest
from desktop.enkyron_prospect_research import research, text_candidates


class PublishedContactTests(unittest.TestCase):
    def test_api_mailbox_in_terms_prose(self):
        root = "https://example.com/"
        terms = root + "api-terms-of-service"
        def fetch(url, site):
            if url == root:
                return url, '<a href="/api-terms-of-service">Terms</a>'
            return url, "<p>For API questions, contact api@example.com or support@other.example.</p><p>Legal name: Example Inc.</p>"
        result = research(root, fetch)
        self.assertEqual(result["candidates"]["general_email"]["value"], "api@example.com")
        self.assertEqual(result["candidates"]["general_email"]["source"], terms)
        self.assertEqual(result["candidates"]["legal_name"]["value"], "Example Inc.")

    def test_hidden_and_personal_mailboxes_are_not_proposed(self):
        html = '<p hidden>api@example.com</p><p>jane@example.com</p><p>sales@other.example</p>'
        self.assertFalse(text_candidates(html, "terms", "example.com"))

    def test_prose_does_not_relax_contact_card_or_about_rules(self):
        self.assertEqual(text_candidates("<p>Learn more at contact@example.com Paris, France</p>", "contact", "example.com"), [])
        self.assertEqual(text_candidates("<p>contact@example.com Paris, France</p>", "about", "example.com"), [])

    def test_conflicting_mailboxes_not_prefilled(self):
        root = "https://example.com/"
        def fetch(url, site):
            return url, '<a href="/contact">Contact</a>' if url == root else '<p>Contact sales@example.com or support@example.com for help.</p>'
        result = research(root, fetch)
        self.assertNotIn("general_email", result["candidates"])
        self.assertIn("general_email", result["conflicts"])


    def test_sentence_final_mailbox_and_domain_boundary(self):
        html = ('<p>If you have any questions about these Terms, please contact us '
                'at founders@example.com.</p>'
                '<p>Contact founders@example.com.evil.net for unrelated services.</p>'
                '<p>Contact jane.founders@example.com for personal matters.</p>')
        self.assertEqual(text_candidates(html, "terms", "example.com"),
                         [("general_email", "founders@example.com", 254)])

    def test_founders_mailbox_in_legal_prose(self):
        root = "https://example.com/"
        def fetch(url, site):
            if url == root:
                return url, '<a href="/terms">Terms</a>'
            return url, '<p>Contact founders@example.com or founders@other.example.</p><p hidden>founder@example.com</p><p>jane@example.com</p>'
        result = research(root, fetch)
        self.assertEqual(result["candidates"]["general_email"]["value"], "founders@example.com")
        self.assertEqual(result["candidates"]["general_email"]["source"], root + "terms")
        self.assertEqual(len(result["contact_options"]), 1)

if __name__ == "__main__":
    unittest.main()
