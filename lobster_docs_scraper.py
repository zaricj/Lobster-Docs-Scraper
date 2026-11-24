"""Download the complete Lobster _data documentation into one HTML file.

The file is meant as a knowledge source for an AI assistant (e.g. AI Walker):
it holds the documentation text of every page (no navigation, scripts or
styling) in table-of-contents order, each page with its position in the
documentation tree and its source URL.

The documentation site sits behind Cloudflare, which blocks plain HTTP
clients, so pages are loaded with Playwright (Firefox). BeautifulSoup does
all parsing and cleaning.

    python lobster_docs_scraper.py              # download missing pages, build the HTML
    python lobster_docs_scraper.py --refresh    # ignore the cache, download everything again
    python lobster_docs_scraper.py --limit 20   # only the first 20 pages (quick test)
"""
from __future__ import annotations

import argparse
import asyncio
import os
import random
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from html import escape
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright


# ---------------------------
# CONFIG
# ---------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

BASE_URL = "https://legacy-docs.lobstersoftware.com/_data/docs/46/en/"
TOC_URL = BASE_URL + "toc"

CACHE_DIR = os.path.join(SCRIPT_DIR, "cache")
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "output")
OUTPUT_HTML = os.path.join(OUTPUT_DIR, "LobsterDocumentation.html")

TIMEOUT = 30000  # ms
RETRIES = 3
MAX_WORKERS = 4  # parallel pages in one browser; be gentle with the server
RATE_LIMIT_RANGE = (0.5, 1.5)  # pause per worker between two requests, seconds

# The element holding a page's documentation text.
CONTENT_SELECTOR = "#main-content"

# Attributes worth keeping; everything else is Confluence/theme styling.
KEEP_ATTRIBUTES = {"href", "src", "alt", "colspan", "rowspan", "id"}


# ---------------------------
# TABLE OF CONTENTS
# ---------------------------
@dataclass
class TocEntry:
    title: str
    page: str  # file name, e.g. "login.html"
    path: list[str]  # titles of all parents, root first
    depth: int
    children: list["TocEntry"] = field(default_factory=list)

    @property
    def url(self) -> str:
        return BASE_URL + self.page

    @property
    def anchor(self) -> str:
        return "page-" + re.sub(r"[^A-Za-z0-9]+", "-", self.page.removesuffix(".html")).strip("-").lower()


def page_name(href: str) -> str:
    """'https://…/en/login.html?c123#x' -> 'login.html'"""
    return os.path.basename(urlsplit(href).path)


def clean_text(tag) -> str:
    return " ".join(tag.get_text(" ").split())


def parse_toc(toc_html: str) -> list[TocEntry]:
    """The TOC as a tree: nested <ul>/<li>, one <a> per page."""
    soup = BeautifulSoup(toc_html, "lxml")
    top = soup.select_one("ul.ht-pages-nav-top")
    if top is None:
        raise RuntimeError(f"No table of contents found in {TOC_URL}; the layout may have changed")

    def walk(ul, path, depth):
        entries = []
        for li in ul.find_all("li", recursive=False):
            a = li.find("a", recursive=False)
            if a is None or not a.get("href"):
                continue
            entry = TocEntry(clean_text(a), page_name(a["href"]), path, depth)
            sub = li.find("ul", recursive=False)
            if sub is not None:
                entry.children = walk(sub, path + [entry.title], depth + 1)
            entries.append(entry)
        return entries

    return walk(top, [], 0)


def flatten(entries: list[TocEntry]) -> list[TocEntry]:
    result = []
    for e in entries:
        result.append(e)
        result.extend(flatten(e.children))
    return result


# ---------------------------
# DOWNLOAD
# ---------------------------
def cache_file(page: str) -> str:
    return os.path.join(CACHE_DIR, page)


async def goto_with_retries(page, url: str, selector: str) -> str | None:
    for attempt in range(RETRIES):
        try:
            response = await page.goto(url, timeout=TIMEOUT)
            if response is not None and response.status >= 400:
                raise RuntimeError(f"HTTP {response.status}")
            await page.wait_for_selector(selector, state="attached", timeout=TIMEOUT)
            return await page.content()
        except PlaywrightTimeout:
            print(f"[WARN] Timeout ({attempt + 1}/{RETRIES}) -> {url}")
        except Exception as e:
            print(f"[WARN] {url} -> {e} ({attempt + 1}/{RETRIES})")
        if attempt < RETRIES - 1:
            await asyncio.sleep(2 ** (attempt + 1))
    return None


async def new_browser(p):
    browser = await p.firefox.launch(headless=True)
    context = await browser.new_context(viewport={"width": 1280, "height": 800})
    # Images, fonts and media are not needed for the text; skip them.
    await context.route(
        "**/*",
        lambda route: route.abort()
        if route.request.resource_type in ("image", "media", "font")
        else route.continue_(),
    )
    return browser, context


async def download_toc() -> str:
    async with async_playwright() as p:
        browser, context = await new_browser(p)
        page = await context.new_page()
        html = await goto_with_retries(page, TOC_URL, "ul.ht-pages-nav-top")
        await browser.close()
    if html is None:
        raise RuntimeError(f"Could not load {TOC_URL} after {RETRIES} attempts")
    return html


async def download_pages(pages: list[str]) -> list[str]:
    """Save every page's HTML to the cache. Returns the pages that failed."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    queue: asyncio.Queue[str] = asyncio.Queue()
    for name in pages:
        queue.put_nowait(name)
    done, failed = 0, []

    async def worker(context):
        nonlocal done
        page = await context.new_page()
        while True:
            try:
                name = queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            html = await goto_with_retries(page, BASE_URL + name, CONTENT_SELECTOR)
            if html is None:
                failed.append(name)
            else:
                with open(cache_file(name), "w", encoding="utf-8") as f:
                    f.write(html)
            done += 1
            if done % 25 == 0 or done == len(pages):
                print(f"[INFO] {done}/{len(pages)} pages loaded")
            await asyncio.sleep(random.uniform(*RATE_LIMIT_RANGE))
        await page.close()

    async with async_playwright() as p:
        browser, context = await new_browser(p)
        workers = max(1, min(MAX_WORKERS, len(pages)))
        await asyncio.gather(*(worker(context) for _ in range(workers)))
        await browser.close()

    return failed


# ---------------------------
# CLEANING
# ---------------------------
# Page headings sit below the page title (h2) in the combined file.
HEADING_SHIFT = {"h1": "h3", "h2": "h4", "h3": "h5", "h4": "h6", "h5": "h6", "h6": "h6"}


def clean_content(html: str, page_anchors: dict[str, str], section_ids: set[str]) -> str | None:
    """Documentation text of one page as plain, mostly attribute-free HTML.

    Section ids (targets of links like 'page.html#src-123_id-...') are moved
    from their wrapper <div> to the section heading and collected in
    section_ids, so those links can jump inside the combined file.
    """
    soup = BeautifulSoup(html, "lxml")
    content = soup.select_one(CONTENT_SELECTOR)
    if content is None:
        return None

    for tag in content.find_all(["script", "style", "iframe", "colgroup", "noscript", "button", "svg"]):
        tag.decompose()
    for comment in content.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()

    # Keep section ids, but on the heading of the section.
    for div in content.find_all("div", id=True):
        heading = div.find(["h1", "h2", "h3", "h4", "h5", "h6"])
        if heading is not None and not heading.get("id"):
            heading["id"] = div["id"]

    # Styling wrappers only; their text stays.
    for tag in content.find_all(["span", "div", "font", "u"]):
        tag.unwrap()

    for tag in content.find_all(True):
        attrs = {k: v for k, v in tag.attrs.items() if k in KEEP_ATTRIBUTES}
        if "id" in attrs and tag.name not in HEADING_SHIFT and tag.name != "a":
            del attrs["id"]
        tag.attrs = attrs

    for tag in content.find_all(True, id=True):
        section_ids.add(tag["id"])

    for p in content.find_all("p"):
        if not p.get_text(strip=True) and not p.find("img"):
            p.decompose()
    for tag in content.find_all(["thead", "tfoot", "tbody", "ul", "ol"]):
        if not tag.get_text(strip=True) and not tag.find("img"):
            tag.decompose()

    for h in content.find_all(list(HEADING_SHIFT)):
        h.name = HEADING_SHIFT[h.name]

    for a in content.find_all("a", href=True):
        href = a["href"]
        target = page_name(href)
        fragment = urlsplit(href).fragment
        if href.startswith("#"):
            continue  # fixed up below, once all section ids are known
        if target in page_anchors:
            a["href"] = "#" + (fragment if fragment else page_anchors[target])
            a["data-page"] = page_anchors[target]
        else:
            a["href"] = urljoin(BASE_URL, href)
    for img in content.find_all("img", src=True):
        img["src"] = urljoin(BASE_URL, img["src"]).split("?")[0]

    return content.decode_contents().strip()


def fix_fragment_links(html: str, section_ids: set[str]) -> str:
    """Links to a section that does not exist in the file fall back to its page;
    links to a page that was left out (no text) become plain text."""
    soup = BeautifulSoup(html, "lxml")
    for a in soup.find_all("a", href=True):
        page_anchor = a.attrs.pop("data-page", None)
        if not a["href"].startswith("#") or a["href"][1:] in section_ids:
            continue
        if page_anchor in section_ids:
            a["href"] = "#" + page_anchor
        else:
            a.unwrap()
    return soup.body.decode_contents() if soup.body else str(soup)


# ---------------------------
# HTML OUTPUT
# ---------------------------
STYLE = """
body { font-family: system-ui, sans-serif; max-width: 1000px; margin: 0 auto; padding: 16px; line-height: 1.5; }
table { border-collapse: collapse; margin: 8px 0; }
td, th { border: 1px solid #ccc; padding: 4px 8px; vertical-align: top; }
section.page { border-top: 1px solid #ddd; margin-top: 24px; }
.meta { color: #555; font-size: 0.9em; }
code, pre { background: #f3f3f3; }
pre { padding: 8px; overflow-x: auto; }
nav.toc ul { list-style: none; padding-left: 1.2em; }
img { max-width: 100%; }
"""


def toc_list(entries: list[TocEntry], contents: dict[str, str]) -> str:
    """Nested TOC; pages without text are shown as unlinked titles so the tree stays intact."""
    if not entries:
        return ""
    items = []
    for e in entries:
        title = escape(e.title)
        label = f'<a href="#{e.anchor}">{title}</a>' if contents.get(e.page) else title
        items.append(f"<li>{label}{toc_list(e.children, contents)}</li>")
    return "<ul>" + "".join(items) + "</ul>"


def write_reference(tree, entries, contents, output_file):
    body = []
    written = sum(1 for e in entries if contents.get(e.page))
    for e in entries:
        path = " › ".join(e.path + [e.title])
        text = contents.get(e.page)
        if not text:
            continue  # empty or unloadable page: left out
        body.append(
            f'<section class="page" id="{e.anchor}">\n'
            f"<h2>{escape(e.title)}</h2>\n"
            f'<p class="meta">Path: {escape(path)}<br>'
            f'Source: <a href="{escape(e.url)}">{escape(e.url)}</a></p>\n'
            f"{text}\n</section>"
        )

    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lobster _data documentation</title>
<style>{STYLE}</style>
</head>
<body>
<h1>Lobster _data documentation</h1>
<p>Complete Lobster _data documentation (version 4.6, English): {written} pages in the order of the
official table of contents. The text was taken from <a href="{BASE_URL}">{BASE_URL}</a> on {date.today().isoformat()}.
Every page starts with its title, its path in the documentation tree and the link to the original page.
Links between pages jump within this file.</p>
<h2>Contents</h2>
<nav class="toc">
{toc_list(tree, contents)}
</nav>
{chr(10).join(body)}
</body>
</html>
"""
    os.makedirs(os.path.dirname(os.path.abspath(output_file)), exist_ok=True)
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(html)


# ---------------------------
# MAIN
# ---------------------------
def build(refresh: bool, limit: int | None, output_file: str):
    print(f"[INFO] Reading table of contents from {TOC_URL}")
    tree = parse_toc(asyncio.run(download_toc()))
    entries = flatten(tree)
    if limit:
        entries = entries[:limit]
        keep = {e.page for e in entries}

        def prune(items):
            return [
                TocEntry(i.title, i.page, i.path, i.depth, prune(i.children))
                for i in items
                if i.page in keep
            ]

        tree = prune(tree)
    print(f"[INFO] {len(entries)} pages in the table of contents")

    pages = list(dict.fromkeys(e.page for e in entries))
    missing = pages if refresh else [p for p in pages if not os.path.exists(cache_file(p))]
    if missing:
        print(f"[INFO] Loading {len(missing)} pages ({len(pages) - len(missing)} from cache)...")
        failed = asyncio.run(download_pages(missing))
    else:
        print("[INFO] All pages are cached")
        failed = []

    page_anchors = {}
    for e in entries:
        page_anchors.setdefault(e.page, e.anchor)

    contents, section_ids, empty = {}, set(), []
    for name in pages:
        if not os.path.exists(cache_file(name)):
            continue
        with open(cache_file(name), encoding="utf-8") as f:
            content = clean_content(f.read(), page_anchors, section_ids)
        if content:
            contents[name] = content
            section_ids.add(page_anchors[name])
        elif content is not None:
            empty.append(name)  # the page has no text of its own: left out
        elif name not in failed:
            failed.append(name)

    contents = {name: fix_fragment_links(c, section_ids) for name, c in contents.items()}
    write_reference(tree, entries, contents, output_file)

    size_mb = os.path.getsize(output_file) / 1024 / 1024
    print(
        f"[INFO] {len(contents)} pages written to {output_file} ({size_mb:.1f} MB); "
        f"{len(empty)} pages without text left out"
    )
    if failed:
        print(f"[WARN] {len(failed)} pages could not be loaded (rerun to retry):")
        for name in failed:
            print(f"       {BASE_URL}{name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--refresh", action="store_true", help="download every page again, ignoring the cache")
    parser.add_argument("--limit", type=int, help="only process the first N pages of the table of contents")
    parser.add_argument("--output", default=OUTPUT_HTML, help=f"output file (default: {OUTPUT_HTML})")
    args = parser.parse_args()
    try:
        build(args.refresh, args.limit, args.output)
    except KeyboardInterrupt:
        sys.exit("[INFO] Stopped; already loaded pages stay cached")
