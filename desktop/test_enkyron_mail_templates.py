import tempfile
import unittest
from pathlib import Path
from desktop.enkyron_mail_templates import TemplateLibrary, render_text, render_styled

class TemplateTests(unittest.TestCase):
    def test_dynamic_style_offsets(self):
        token = "{{recipient_name}}"
        text = token + "!"
        runs = [[0, len(token), 1, 0, 0, 0]]
        rendered, styles = render_styled(text, runs, {"recipient_name": "Alice"})
        self.assertEqual(rendered, "Alice!")
        self.assertEqual(styles, [[0, 5, 1, 0, 0, 0]])
        with self.assertRaises(ValueError):
            render_styled(text, [[0, 2, 1, 0, 0, 0]], {"recipient_name": "Alice"})

    def test_send_advisories(self):
        from desktop.enkyron_mail_send_review import review_warnings
        self.assertEqual(len(review_warnings("See attached file", {}, 0)), 1)
        self.assertEqual(len(review_warnings("Voir pièce jointe", {}, 0)), 1)
        self.assertEqual(review_warnings("See attached file", {}, 1), [])
        self.assertEqual(review_warnings("Hello", {"bcc_recipients": ["a"] * 20}, 0), [])
        self.assertEqual(len(review_warnings("Hello", {"to_recipients": ["a"] * 10}, 0)), 1)

    def test_lifecycle(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "templates.json"
            library = TemplateLibrary(path)
            self.assertEqual(len(library.list()), 3)
            record = library.save("Custom", "Support", "Hello {{recipient_name}}", "Body {{company_name}}")
            self.assertEqual(TemplateLibrary(path).preview(record["id"], {
                "recipient_name": "Alice", "company_name": "Example"}), ("Hello Alice", "Body Example"))
            library.save("Edited", "Commercial", "", "New body", record["id"])
            self.assertEqual(library.preview(record["id"], {}), ("", "New body"))
            library.delete(record["id"])
            self.assertEqual(len(TemplateLibrary(path).list()), 3)

    def test_invalid_variables_and_subject(self):
        with self.assertRaises(ValueError):
            render_text("{{password}}", {"password": "secret"})
        with self.assertRaises(ValueError):
            render_text("{{recipient_name}}", {})
        self.assertEqual(render_text("{{recipient_name}}", {"recipient_name": "{{company_name}}"}), "{{company_name}}")
        with tempfile.TemporaryDirectory() as root:
            library = TemplateLibrary(Path(root) / "templates.json")
            record = library.save("Custom", "Support", "{{recipient_name}}", "Body")
            with self.assertRaises(ValueError):
                library.preview(record["id"], {"recipient_name": "Alice\nBcc: hidden"})
            with self.assertRaises(ValueError):
                library.save("Bad", "Support", "", "{{unknown}}")
            self.assertEqual(len(library.list()), 4)

if __name__ == "__main__":
    unittest.main()


class AdvancedSendTests(__import__("unittest").TestCase):
    def test_followup_payload_limits(self):
        from desktop.enkyron_mail_send_review import quick_followup_supported
        self.assertTrue(quick_followup_supported([], "", "", []))
        for args in [([1], "", "", []), ([], "a@example.org", "", []),
                     ([], "", "b@example.org", []), ([], "", "", ["file"])]:
            self.assertFalse(quick_followup_supported(*args))

    def test_authoritative_recipient_expansion(self):
        from desktop.enkyron_mail_send_review import reviewed_recipient_warnings
        self.assertEqual(len(reviewed_recipient_warnings({"to": ["a"] * 6, "cc": ["b"] * 4})), 1)
        self.assertEqual(reviewed_recipient_warnings({"to": ["a"], "bcc": ["b"] * 20}), [])
