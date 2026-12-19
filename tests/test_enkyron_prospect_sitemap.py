import unittest
from desktop.enkyron_prospect_research import research, sitemap_candidates, MAX_SITEMAPS


class SitemapTests(unittest.TestCase):
    def test_nested_index_and_same_site_filter(self):
        root = "https://example.com/"
        docs = {
            root + "sitemap.xml": '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://example.com/pages.xml</loc></sitemap><sitemap><loc>https://evil.com/pages.xml</loc></sitemap></sitemapindex>',
            root + "pages.xml": '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.com/contact</loc></url><url><loc>https://evil.com/legal</loc></url><url><loc>https://example.com/blog</loc></url></urlset>',
        }
        calls = []
        def fetch(url, site):
            calls.append(url)
            return url, docs[url]
        self.assertEqual(sitemap_candidates(root, "example.com", fetch), [root + "contact"])
        self.assertEqual(calls, [root + "sitemap.xml", root + "pages.xml"])

    def test_malformed_and_dtd_refused(self):
        root = "https://example.com/"
        for xml in ('<broken>', '<!DOCTYPE urlset [<!ENTITY x "https://example.com/contact">]><urlset><url><loc>&x;</loc></url></urlset>'):
            with self.subTest(xml=xml):
                self.assertEqual(sitemap_candidates(root, "example.com", lambda url, site: (url, xml)), [])

    def test_missing_sitemap_is_nonfatal(self):
        def fail(url, site):
            raise OSError("unavailable")
        self.assertEqual(sitemap_candidates("https://example.com/", "example.com", fail), [])

    def test_discovery_requires_direct_page_evidence(self):
        root = "https://example.com/"
        def fetch(url, site):
            return url, "<p>City: Paris</p>" if url.endswith("/contact") else "<html></html>"
        result = research(root, fetch, discover=lambda root, site: [root + "contact"])
        self.assertEqual(result["candidates"]["city"]["value"], "Paris")
        self.assertEqual(result["candidates"]["city"]["source"], root + "contact")
        self.assertNotIn(root + "sitemap.xml", result["sources"])

    def test_index_budget(self):
        calls = []
        def fetch(url, site):
            calls.append(url)
            return url, '<sitemapindex>' + ''.join('<sitemap><loc>https://example.com/map%d.xml</loc></sitemap>' % i for i in range(10)) + '</sitemapindex>'
        sitemap_candidates("https://example.com/", "example.com", fetch)
        self.assertLessEqual(len(calls), MAX_SITEMAPS)


if __name__ == "__main__":
    unittest.main()
