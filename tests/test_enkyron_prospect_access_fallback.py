import unittest
from desktop.enkyron_prospect_research import research, MAX_PAGES


class AccessFallbackTests(unittest.TestCase):
    def test_home_failure_still_reads_public_contact(self):
        root = "https://example.com/"
        calls = []
        def fetch(url, site):
            calls.append(url)
            if url == root:
                raise ValueError("HTTP 403")
            if url == root + "contact":
                return url, "<p>City: Paris</p><p>Country: France</p>"
            raise ValueError("HTTP 404")
        result = research(root, fetch)
        self.assertEqual(result["failure_reasons"][root], "HTTP 403")
        self.assertEqual(result["candidates"]["city"]["value"], "Paris")
        self.assertEqual(result["candidates"]["city"]["source"], root + "contact")
        self.assertLessEqual(len(calls), MAX_PAGES)

    def test_unknown_exception_does_not_disclose_message(self):
        def fetch(url, site):
            raise OSError("private diagnostic")
        result = research("https://example.com/", fetch)
        self.assertEqual(set(result["failure_reasons"].values()), {"OSError"})
        self.assertFalse(result["candidates"])


if __name__ == "__main__":
    unittest.main()
