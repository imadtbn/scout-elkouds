import unittest
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
SITE_URL = "https://imadtbn.github.io/scout-elkouds/"
SITE_HOST = urlparse(SITE_URL).netloc
SITE_PATH = urlparse(SITE_URL).path


def indexable_html_pages():
    pages = {}
    for path in ROOT.rglob("*.html"):
        html = path.read_text(encoding="utf-8")
        soup = BeautifulSoup(html, "html.parser")
        if not soup.title:
            continue
        robots = soup.find("meta", attrs={"name": lambda value: value and value.lower() == "robots"})
        if robots and "noindex" in (robots.get("content") or "").lower():
            continue
        pages[path.relative_to(ROOT).as_posix()] = soup
    return pages


def internal_target(source_path, href):
    absolute = urljoin(urljoin(SITE_URL, source_path), href.strip())
    parsed = urlparse(absolute)
    if parsed.netloc != SITE_HOST or not parsed.path.startswith(SITE_PATH):
        return None
    relative = unquote(parsed.path[len(SITE_PATH):]).lstrip("/")
    if not relative or relative.endswith("/"):
        relative = (relative.rstrip("/") + "/index.html").lstrip("/")
    return relative


class InternalLinkArchitectureTest(unittest.TestCase):
    def test_every_indexable_page_has_an_incoming_internal_link(self):
        pages = indexable_html_pages()
        incoming = {path: set() for path in pages}
        for source, soup in pages.items():
            for anchor in soup.find_all("a", href=True):
                target = internal_target(source, anchor["href"])
                if target in incoming and target != source:
                    incoming[target].add(source)

        orphans = sorted(path for path, sources in incoming.items() if not sources)
        self.assertEqual(
            orphans,
            [],
            "Indexable pages without incoming internal links: " + ", ".join(orphans),
        )

    def test_xml_sitemap_contains_every_indexable_page(self):
        pages = set(indexable_html_pages())
        root = ET.parse(ROOT / "sitemap.xml").getroot()
        namespace = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        listed = set()
        for node in root.findall("sm:url/sm:loc", namespace):
            target = internal_target("index.html", node.text or "")
            if target:
                listed.add(target)
        missing = sorted(pages - listed)
        unexpected = sorted(listed - pages)
        self.assertEqual(missing, [], "Indexable pages missing from sitemap.xml: " + ", ".join(missing))
        self.assertEqual(
            unexpected,
            [],
            "Non-indexable or unknown URLs listed in sitemap.xml: " + ", ".join(unexpected),
        )

    def test_activity_and_news_pages_have_contextual_incoming_links(self):
        pages = indexable_html_pages()
        incoming = {path: set() for path in pages if path.startswith(("activities/", "news/"))}

        for source, soup in pages.items():
            main = soup.find("main")
            if not main:
                continue
            for anchor in main.find_all("a", href=True):
                target = internal_target(source, anchor["href"])
                if target in incoming and target != source:
                    incoming[target].add(source)

        missing = sorted(path for path, sources in incoming.items() if not sources)
        self.assertEqual(
            missing,
            [],
            "Activity/news pages without contextual incoming links: " + ", ".join(missing),
        )

    def test_activity_and_news_pages_are_reachable_within_two_clicks(self):
        pages = indexable_html_pages()
        distances = {"index.html": 0}
        frontier = ["index.html"]

        while frontier:
            source = frontier.pop(0)
            depth = distances[source]
            if depth >= 2:
                continue
            for anchor in pages[source].find_all("a", href=True):
                target = internal_target(source, anchor["href"])
                if target in pages and target not in distances:
                    distances[target] = depth + 1
                    frontier.append(target)

        too_deep = sorted(
            path
            for path in pages
            if path.startswith(("activities/", "news/"))
            and distances.get(path, 99) > 2
        )
        self.assertEqual(
            too_deep,
            [],
            "Activity/news pages more than two clicks from the homepage: " + ", ".join(too_deep),
        )

    def test_html_sitemap_links_to_every_indexable_page(self):
        pages = set(indexable_html_pages())
        soup = BeautifulSoup((ROOT / "sitemap.html").read_text(encoding="utf-8"), "html.parser")
        listed = {
            target
            for anchor in soup.find_all("a", href=True)
            if (target := internal_target("sitemap.html", anchor["href"])) is not None
        }
        missing = sorted(pages - listed)
        self.assertEqual(missing, [], "Indexable pages missing from sitemap.html: " + ", ".join(missing))


if __name__ == "__main__":
    unittest.main()
