import unittest
from desktop.enkyron_mail_html import safe_mail_html


class MailFlowLayoutTests(unittest.TestCase):
    def test_nested_email_tables_render_as_flowing_blocks(self):
        source = '<table width="600"><tr><td width="1"><table><tr><td>Thanks for reaching out.</td></tr></table></td><td>Best regards</td></tr></table>'
        result = safe_mail_html(source)
        self.assertNotIn("<table", result)
        self.assertNotIn("<td", result)
        self.assertNotIn("width=", result)
        self.assertIn("Thanks for reaching out.", result)
        self.assertIn("Best regards", result)
        self.assertEqual(result.count("<div>"), result.count("</div>"))

    def test_incomplete_table_balanced_and_security_preserved(self):
        result = safe_mail_html('<table><tr><td><script>bad()</script><a href="https://example.com/">Read</a><img src="https://example.com/track.png">')
        self.assertEqual(result.count("<div>"), result.count("</div>"))
        self.assertNotIn("bad()", result)
        self.assertNotIn("href=", result)
        self.assertNotIn("<img", result)
        self.assertIn("Image blocked", result)
        self.assertIn("https://example.com/", result)


if __name__ == "__main__":
    unittest.main()
