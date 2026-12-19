import hashlib
import tempfile
import unittest
from pathlib import Path
from desktop.enkyron_outreach_brochure import BROCHURE_FILENAME, brochure_digest, attach_brochure


class BrochureTests(unittest.TestCase):
    def test_exact_named_pdf_and_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / BROCHURE_FILENAME
            content = b"%PDF-1.4\nsynthetic\n"
            path.write_bytes(content)
            self.assertEqual(brochure_digest(path), hashlib.sha256(content).hexdigest())
            wrong = path.with_name("other.pdf")
            wrong.write_bytes(content)
            with self.assertRaises(ValueError):
                brochure_digest(wrong)
            path.write_bytes(b"not a pdf")
            with self.assertRaises(ValueError):
                brochure_digest(path)
            path.unlink()
            path.symlink_to(wrong)
            with self.assertRaises(ValueError):
                brochure_digest(path)

    def test_attach_requires_approved_hash_and_matching_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / BROCHURE_FILENAME
            path.write_bytes(b"%PDF-1.4\nsynthetic\n")
            sha = brochure_digest(path)
            calls = []
            def add(key, paths):
                calls.append((key, paths))
                return [{"filename": BROCHURE_FILENAME, "sha256": sha}]
            self.assertEqual(attach_brochure("draft", path, sha, lambda _: [], add,
                lambda *_: self.fail("must not remove"))["sha256"], sha)
            self.assertEqual(calls, [("draft", [str(path)])])
            with self.assertRaises(ValueError):
                attach_brochure("draft", path, "0"*64, lambda _: [],
                    lambda *_: self.fail("must not attach"), lambda *_: None)
            removed = []
            with self.assertRaises(ValueError):
                attach_brochure("draft", path, sha, lambda _: [],
                    lambda *_: [{"filename": BROCHURE_FILENAME, "sha256": "0"*64}],
                    lambda *args: removed.append(args))
            self.assertEqual(removed, [("draft", 0)])
            with self.assertRaises(ValueError):
                attach_brochure("draft", path, sha, lambda _: [{"filename": BROCHURE_FILENAME}],
                    lambda *_: self.fail("must not duplicate"), lambda *_: None)


if __name__ == "__main__":
    unittest.main()
