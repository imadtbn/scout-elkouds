import tempfile
import unittest
from pathlib import Path
from scripts.check_external_links import discover_links, render_markdown

class ExternalLinkDiscoveryTest(unittest.TestCase):
    def test_collects_unique_external_http_links_and_skips_internal_and_non_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.html").write_text(
                '<a href="https://example.com/path">A</a>'
                '<a href="https://example.com/path#section">B</a>'
                '<a href="/scout-elkouds/about.html">Internal project-root URL</a>'
                '<a href="https://imadtbn.github.io/scout-elkouds/about.html">Same project</a>'
                '<a href="https://imadtbn.github.io/dz_portal/">Other Pages project</a>'
                '<a href="https://imadtbn.github.io/meteo-dz/">Another Pages project</a>'
                '<a href="mailto:test@example.com">Mail</a>'
                '<a href="tel:+213123456789">Phone</a>',
                encoding="utf-8",
            )
            links = discover_links(root, "https://imadtbn.github.io/scout-elkouds/")
            self.assertEqual(len(links), 3)
            urls = {item["url"] for item in links}
            self.assertEqual(urls, {
                "https://example.com/path",
                "https://imadtbn.github.io/dz_portal/",
                "https://imadtbn.github.io/meteo-dz/",
            })
            example = next(item for item in links if item["url"] == "https://example.com/path")
            self.assertEqual(example["sources"], "index.html")

    def test_markdown_report_includes_redirect_category_and_final_url(self):
        report = render_markdown([{
            "url": "https://example.com", "sources": "index.html",
            "status": 200, "final_url": "https://www.example.com/",
            "redirects": [301], "category": "3xx", "error": None,
        }], 1.2)
        self.assertIn("| 3xx | 1 |", report)
        self.assertIn("https://www.example.com/", report)

if __name__ == "__main__":
    unittest.main()
