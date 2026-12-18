import tempfile
import unittest
from pathlib import Path
from desktop.enkyron_mail_templates import TemplateLibrary, render_text

class TemplateTests(unittest.TestCase):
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
