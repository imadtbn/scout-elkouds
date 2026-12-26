import json
import unittest
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
SITE_URL = "https://imadtbn.github.io/scout-elkouds/"
SITE = urlparse(SITE_URL)
EXCLUDED = {"404.html", "offline.html", "search.html"}


def indexable_pages():
    pages = {}
    for path in ROOT.rglob("*.html"):
        relative = path.relative_to(ROOT).as_posix()
        if relative in EXCLUDED or relative.startswith("google"):
            continue
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        if not soup.title:
            continue
        robots = soup.find("meta", attrs={"name": lambda value: value and value.lower() == "robots"})
        if robots and "noindex" in (robots.get("content") or "").lower():
            continue
        pages[relative] = soup
    return pages


def breadcrumb_objects(soup):
    found = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(script.string or script.get_text())
        except (TypeError, json.JSONDecodeError):
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                kind = item.get("@type", [])
                if kind == "BreadcrumbList" or (isinstance(kind, list) and "BreadcrumbList" in kind):
                    found.append(item)
                graph = item.get("@graph", [])
                if isinstance(graph, list):
                    stack.extend(graph)
    return found


class CanonicalAndBreadcrumbTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = indexable_pages()

    def test_every_indexable_page_has_one_self_canonical(self):
        invalid = []
        for path, soup in self.pages.items():
            links = soup.find_all("link", rel=lambda value: value and "canonical" in [part.lower() for part in (value if isinstance(value, list) else value.split())])
            expected = urljoin(SITE_URL, "" if path == "index.html" else path)
            if len(links) != 1 or links[0].get("href") != expected:
                invalid.append(f"{path}: expected exactly one canonical {expected}; found {[x.get('href') for x in links]}")
        self.assertEqual(invalid, [], "Invalid canonical tags:\\n" + "\\n".join(invalid))

    def test_every_non_homepage_has_one_breadcrumb_list(self):
        missing_or_duplicate = []
        for path, soup in self.pages.items():
            if path == "index.html":
                continue
            crumbs = breadcrumb_objects(soup)
            if len(crumbs) != 1:
                missing_or_duplicate.append(f"{path}: found {len(crumbs)} BreadcrumbList objects")
        self.assertEqual(missing_or_duplicate, [], "BreadcrumbList issues:\\n" + "\\n".join(missing_or_duplicate))

    def test_breadcrumb_positions_and_urls_are_valid(self):
        problems = []
        for path, soup in self.pages.items():
            if path == "index.html":
                continue
            for crumb in breadcrumb_objects(soup):
                items = crumb.get("itemListElement", [])
                positions = [entry.get("position") for entry in items if isinstance(entry, dict)]
                if positions != list(range(1, len(items) + 1)):
                    problems.append(f"{path}: non-sequential positions {positions}")
                for entry in items:
                    if not isinstance(entry, dict):
                        problems.append(f"{path}: malformed ListItem")
                        continue
                    item_url = entry.get("item")
                    if not isinstance(item_url, str) or not item_url.startswith(SITE_URL):
                        problems.append(f"{path}: invalid breadcrumb URL {item_url!r}")
                        continue
                    target = unquote(urlparse(item_url).path[len(SITE.path):]).lstrip("/")
                    target = target or "index.html"
                    if target.endswith("/"):
                        target += "index.html"
                    if not (ROOT / target).is_file():
                        problems.append(f"{path}: breadcrumb target does not exist: {item_url}")
        self.assertEqual(problems, [], "Invalid breadcrumb data:\\n" + "\\n".join(problems))

    def test_internal_html_links_resolve_to_existing_files(self):
        broken = []
        for source, soup in self.pages.items():
            source_url = urljoin(SITE_URL, source)
            for anchor in soup.find_all("a", href=True):
                href = anchor["href"].strip()
                if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
                    continue
                target_url = urljoin(source_url, href)
                parsed = urlparse(target_url)
                if parsed.netloc != SITE.netloc or not parsed.path.startswith(SITE.path):
                    continue
                relative = unquote(parsed.path[len(SITE.path):]).lstrip("/")
                if not relative or relative.endswith("/"):
                    relative = (relative.rstrip("/") + "/index.html").lstrip("/")
                target = ROOT / relative
                if target.suffix.lower() == ".html" and not target.is_file():
                    broken.append(f"{source} -> {href} ({relative})")
        self.assertEqual(broken, [], "Broken internal HTML links:\\n" + "\\n".join(broken))


if __name__ == "__main__":
    unittest.main()
