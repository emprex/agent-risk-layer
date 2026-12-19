import unittest
from desktop.enkyron_prospect_research import recommend_outreach_contact, research


def mailbox(role):
    return {"value": role + "@example.com", "role_hint": role,
            "source": "https://example.com/contact"}


class OutreachContactTests(unittest.TestCase):
    def test_general_contact_preferred_over_support(self):
        self.assertEqual(recommend_outreach_contact([mailbox("support"), mailbox("hello")]), mailbox("hello"))

    def test_equal_priority_requires_review(self):
        self.assertIsNone(recommend_outreach_contact([mailbox("hello"), mailbox("contact")]))

    def test_single_support_preserved(self):
        self.assertEqual(recommend_outreach_contact([mailbox("support")]), mailbox("support"))

    def test_research_preserves_alternatives(self):
        root = "https://example.com/"
        def fetch(url, site):
            return url, '<a href="mailto:hello@example.com">Hello</a><a href="mailto:support@example.com">Support</a>'
        result = research(root, fetch)
        self.assertEqual(result["recommended_contact"]["value"], "hello@example.com")
        self.assertEqual(len(result["contact_options"]), 2)
        self.assertIn("general_email", result["conflicts"])


    def test_founders_preferred_to_support_but_not_sales(self):
        self.assertEqual(recommend_outreach_contact([mailbox("support"), mailbox("founders")]), mailbox("founders"))
        self.assertEqual(recommend_outreach_contact([mailbox("founders"), mailbox("sales")]), mailbox("sales"))

if __name__ == "__main__":
    unittest.main()
