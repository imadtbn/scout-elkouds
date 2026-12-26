#!/usr/bin/env python3
"""Audit external HTTP(S) links found in repository HTML pages."""
from __future__ import annotations
import argparse, concurrent.futures, json, os, time
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

USER_AGENT = "ScoutElkouds-LinkHealthAudit/1.0 (+https://imadtbn.github.io/scout-elkouds/)"
FALLBACK_CODES = {403, 405, 501}

class AnchorParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hrefs = []
    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href.strip())

class RedirectTracker(HTTPRedirectHandler):
    def __init__(self):
        super().__init__()
        self.codes = []
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.codes.append(code)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def discover_links(root: Path, site_url: str):
    site = urlparse(site_url)
    site_path = site.path or "/"
    site_scope = site_path if site_path.endswith("/") else site_path + "/"
    site_host = (site.hostname or "").lower()
    found = {}
    for path in sorted(root.rglob("*.html")):
        if any(part in {".git", ".venv", "node_modules"} for part in path.parts):
            continue
        try:
            source = path.relative_to(root).as_posix()
            parser = AnchorParser()
            parser.feed(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        page_url = urljoin(site_url, source)
        for href in parser.hrefs:
            absolute = urljoin(page_url, href)
            parsed = urlparse(absolute)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
                continue
            # GitHub Pages can host multiple projects on one hostname.
            # Treat a URL as internal only when it belongs to this site's
            # project path, not merely because its hostname matches.
            same_host = (parsed.hostname or "").lower() == site_host
            path = parsed.path or "/"
            inside_site_path = (
                path == site_path.rstrip("/")
                or path.startswith(site_scope)
            )
            if same_host and inside_site_path:
                continue
            clean = parsed._replace(fragment="").geturl()
            found.setdefault(clean, set()).add(source)
    return [{"url": url, "sources": ", ".join(sorted(sources))}
            for url, sources in sorted(found.items())]

def check_one(item, timeout):
    url = item["url"]
    tracker = RedirectTracker()
    opener = build_opener(tracker)
    result = {"url": url, "sources": item["sources"], "status": None,
              "final_url": url, "redirects": [], "category": "ERROR",
              "error": None, "method": "HEAD"}
    try:
        req = Request(url, method="HEAD", headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
        try:
            response = opener.open(req, timeout=timeout)
        except HTTPError as exc:
            if exc.code not in FALLBACK_CODES:
                raise
            result["method"] = "GET"
            req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*",
                                        "Range": "bytes=0-1023"})
            response = opener.open(req, timeout=timeout)
        with response:
            status, final_url = response.getcode(), response.geturl()
        result.update(status=status, final_url=final_url, redirects=tracker.codes[:])
        if tracker.codes or 300 <= status < 400:
            result["category"] = "3xx"
        elif 200 <= status < 300:
            result["category"] = "200"
        elif 400 <= status < 500:
            result["category"] = "4xx"
        elif 500 <= status < 600:
            result["category"] = "5xx"
        else:
            result["category"] = "OTHER"
    except HTTPError as exc:
        result.update(status=exc.code, final_url=exc.geturl(),
                      redirects=tracker.codes[:], error=str(exc.reason))
        result["category"] = ("3xx" if 300 <= exc.code < 400 else
                              "4xx" if 400 <= exc.code < 500 else
                              "5xx" if 500 <= exc.code < 600 else "ERROR")
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        result.update(redirects=tracker.codes[:],
                      error=str(getattr(exc, "reason", exc)))
    return result

def render_markdown(results, elapsed):
    counts = Counter(str(row["category"]) for row in results)
    lines = ["# External link health audit", "",
             f"- Unique external HTTP(S) links: **{len(results)}**",
             f"- Scan duration: **{elapsed:.1f}s**", "",
             "| Category | Count |", "|---|---:|"]
    for category in ("200", "3xx", "4xx", "5xx", "ERROR", "OTHER"):
        lines.append(f"| {category} | {counts.get(category, 0)} |")
    lines += ["", "## Link details", "",
              "| Category | HTTP | URL | Final URL | Source HTML | Error |",
              "|---|---:|---|---|---|---|"]
    for row in results:
        safe = lambda value: str(value or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {safe(row['category'])} | {safe(row['status'])} | "
                     f"{safe(row['url'])} | {safe(row['final_url'])} | "
                     f"{safe(row['sources'])} | {safe(row['error'])} |")
    lines += ["", "## Interpretation", "",
              "- 200: successful response without redirect.",
              "- 3xx: at least one redirect occurred, or the final response remained 3xx.",
              "- 4xx / 5xx: client-side / server-side HTTP error.",
              "- ERROR: DNS, TLS, timeout, connection, or other transport failure.",
              "- Some hosts block automated checks. Verify isolated 403/429 results manually.",
              ""]
    return "\n".join(lines)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    parser.add_argument("--site-url", default="https://imadtbn.github.io/scout-elkouds/")
    parser.add_argument("--timeout", type=float, default=15)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--json", default="link-health-report.json")
    parser.add_argument("--markdown", default="link-health-report.md")
    args = parser.parse_args()
    links = discover_links(Path(args.root).resolve(), args.site_url)
    started = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        results = list(pool.map(lambda item: check_one(item, args.timeout), links))
    elapsed = time.monotonic() - started
    payload = {"site_url": args.site_url,
               "checked_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "unique_external_links": len(results), "results": results}
    Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
    markdown = render_markdown(results, elapsed)
    Path(args.markdown).write_text(markdown, encoding="utf-8")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write(markdown)
    print(markdown)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
