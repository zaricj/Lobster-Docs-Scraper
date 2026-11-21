"""Combine the documentation of every Lobster _data function into one HTML file.

The file is meant as a knowledge source for an AI chatbot: it holds only the
documentation text of each function (no navigation, scripts or styling),
grouped by function group, plus the full signature and description from the
Lobster UI where available.

Uses the function list from SearchFunctionDocs.py (FunctionDocLinks.csv).
"""
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
from bs4 import BeautifulSoup, Comment
from collections import defaultdict
from datetime import date
from html import escape
from urllib.parse import urljoin, urlsplit
import argparse
import asyncio
import csv
import os
import random
import re

import SearchFunctionDocs as docs


# ---------------------------
# CONFIG
# ---------------------------
REFERENCE_HTML = os.path.join(docs.RESULT_DIR, "LobsterFunctionReference.html")

# Attributes worth keeping; everything else is Confluence/theme styling.
KEEP_ATTRIBUTES = {"href", "src", "alt", "colspan", "rowspan"}


# ---------------------------
# HELPERS
# ---------------------------
def page_name(link):
    """'https://…/en/AIChatGPT.html?c123#x' -> 'AIChatGPT.html'"""
    return os.path.basename(urlsplit(link).path)


def anchor_id(text):
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()


def load_csv(path):
    with open(path, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def ui_entries_per_page(doc_rows, ui_rows):
    """Map docs page -> UI rows (full signature + description) for that function.

    UI rows are only attached when their name points to exactly one docs page.
    Names like 'date' or 'replace value' are shared by several pages; guessing
    there would show the chatbot the wrong signatures.
    """
    pages_per_key = defaultdict(list)
    for row in doc_rows:
        if row["Link"]:
            pages_per_key[docs.normalize_function_name(row["Function"])].append(
                page_name(row["Link"])
            )

    result = defaultdict(list)
    for ui in ui_rows:
        ui_key = docs.normalize_function_name(ui["Function"])
        keys = [k for k in pages_per_key if docs.is_documented(ui_key, [k])]
        # Prefer the longest match: 'call db procedure a with resultset into
        # map/list' over 'call db procedure a with resultset'.
        if keys:
            best = max(keys, key=len)
            if len(pages_per_key[best]) == 1:
                result[pages_per_key[best][0]].append(ui)
    return result


def clean_content(html, page_anchors):
    """Documentation text of one page as plain, attribute-free HTML."""
    soup = BeautifulSoup(html, "lxml")
    content = soup.find("div", {"id": "main-content"})
    if content is None:
        return None

    for tag in content.find_all(["script", "style", "iframe", "colgroup", "noscript"]):
        tag.decompose()
    for comment in content.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()

    # Styling wrappers only; their text stays.
    for tag in content.find_all(["span", "div"]):
        tag.unwrap()

    for tag in content.find_all(True):
        tag.attrs = {k: v for k, v in tag.attrs.items() if k in KEEP_ATTRIBUTES}

    for p in content.find_all("p"):
        if not p.get_text(strip=True) and not p.find("img"):
            p.decompose()
    for tag in content.find_all(["thead", "tfoot", "tbody"]):
        if not tag.find("tr"):
            tag.decompose()

    # Page headings sit below the function heading (h3) in the combined file.
    for h in content.find_all(["h1", "h2", "h3"]):
        h.name = {"h1": "h4", "h2": "h5", "h3": "h6"}[h.name]

    for a in content.find_all("a", href=True):
        target = page_name(a["href"])
        if target in page_anchors:
            a["href"] = "#" + page_anchors[target]
        else:
            a["href"] = urljoin(docs.BASE_URL, a["href"])
    for img in content.find_all("img", src=True):
        img["src"] = urljoin(docs.BASE_URL, img["src"])

    return content.decode_contents().strip()


# ---------------------------
# DOWNLOAD
# ---------------------------
async def fetch_content(page, link):
    for attempt in range(docs.RETRIES):
        try:
            await page.goto(link, timeout=docs.TIMEOUT)
            await page.wait_for_selector("#main-content", timeout=docs.TIMEOUT)
            return await page.content()
        except PlaywrightTimeout:
            print(f"[WARN] Timeout ({attempt+1}/{docs.RETRIES}) → {link}")
        except Exception as e:
            print(f"[ERROR] {link} → {e}")
        if attempt < docs.RETRIES - 1:
            await asyncio.sleep(2 ** attempt)
    return None


async def download_pages(links):
    """Raw HTML per link; None for pages that could not be loaded."""
    queue = asyncio.Queue()
    for link in links:
        queue.put_nowait(link)
    results = {}

    async def worker(browser):
        page = await browser.new_page()
        while not queue.empty():
            link = queue.get_nowait()
            results[link] = await fetch_content(page, link)
            if len(results) % 25 == 0:
                print(f"[INFO] {len(results)}/{len(links)} pages loaded")
            await asyncio.sleep(random.uniform(*docs.RATE_LIMIT_RANGE))
        await page.close()

    async with async_playwright() as p:
        browser = await p.firefox.launch(headless=True)
        workers = min(docs.MAX_WORKERS, len(links)) or 1
        await asyncio.gather(*(worker(browser) for _ in range(workers)))
        await browser.close()

    return results


# ---------------------------
# HTML OUTPUT
# ---------------------------
STYLE = """
body { font-family: system-ui, sans-serif; max-width: 960px; margin: 0 auto; padding: 16px; line-height: 1.5; }
table { border-collapse: collapse; margin: 8px 0; }
td, th { border: 1px solid #ccc; padding: 4px 8px; vertical-align: top; }
section.function { border-top: 1px solid #ddd; margin-top: 24px; }
.meta { color: #555; font-size: 0.9em; }
code { background: #f3f3f3; padding: 0 3px; }
"""


def ui_block(ui_rows):
    if not ui_rows:
        return ""
    items = "".join(
        f"<li><code>{escape(r['Function'])}</code>"
        + (f" – {escape(r['Description'])}" if r.get("Description") else "")
        + "</li>"
        for r in ui_rows
    )
    return f"<p><strong>Signature in the Lobster UI:</strong></p><ul>{items}</ul>"


def write_reference(rows, contents, ui_map, ui_rows_by_name, output_file):
    groups = defaultdict(list)
    for row in rows:
        groups[row["Group"]].append(row)

    toc, body = [], []
    used_ids = set()

    for group in sorted(groups):
        group_id = anchor_id(group)
        group_title = re.sub(r"Functions$", " functions", group)
        toc.append(f'<li><a href="#{group_id}">{escape(group_title)}</a> ({len(groups[group])})</li>')
        body.append(f'<section class="group" id="{group_id}">\n<h2>{escape(group_title)}</h2>')

        for row in groups[group]:
            fid = row["_id"]
            used_ids.add(fid)
            name = escape(row["Function"])

            if row["Link"]:
                content = contents.get(row["Link"])
                ui_rows = ui_map.get(page_name(row["Link"]), [])
                source = f'<a href="{escape(row["Link"])}">{escape(row["Link"])}</a>'
                text = content if content else (
                    "<p><em>The documentation page could not be loaded.</em></p>"
                )
            else:
                ui_rows = ui_rows_by_name.get(row["Function"], [])
                source = "no documentation page"
                text = ("<p><em>Lobster offers this function, but the documentation "
                        "has no page for it.</em></p>")

            body.append(
                f'<section class="function" id="{fid}">\n'
                f"<h3>{name}</h3>\n"
                f'<p class="meta">Group: {escape(group_title)} · Source: {source}</p>\n'
                f"{ui_block(ui_rows)}\n{text}\n</section>"
            )
        body.append("</section>")

    documented = sum(1 for r in rows if r["Link"])
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Lobster _data function reference</title>
<style>{STYLE}</style>
</head>
<body>
<h1>Lobster _data function reference</h1>
<p>Documentation of all {len(rows)} functions of Lobster _data, grouped by function group.
{documented} functions have a documentation page; the text was taken from
<a href="{docs.BASE_URL}">{docs.BASE_URL}</a> on {date.today().isoformat()}.
The others are listed with their signature and description from the Lobster UI only.</p>
<p>Parameters are named <code>a</code>, <code>b</code>, <code>c</code>, … in the order they appear in the
function signature. Parameters in square brackets are optional.</p>
<h2>Contents</h2>
<ul>
{chr(10).join(toc)}
</ul>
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
def export_reference(output_file=REFERENCE_HTML, refresh=False):
    if refresh or not os.path.exists(docs.FUNCTION_DOC_LINKS_CSV):
        docs.write_functions_to_csv()

    rows = load_csv(docs.FUNCTION_DOC_LINKS_CSV)
    ui_rows = load_csv(docs.UI_FUNCTIONS_CSV) if os.path.exists(docs.UI_FUNCTIONS_CSV) else []
    if not ui_rows:
        print(f"[WARN] {docs.UI_FUNCTIONS_CSV} not found; UI signatures are left out")

    # Unique anchor per function, and docs page -> anchor for internal links.
    seen = set()
    page_anchors = {}
    for row in rows:
        base = anchor_id(f"{row['Group']}-{row['Function']}") or "function"
        fid, n = base, 2
        while fid in seen:
            fid, n = f"{base}-{n}", n + 1
        seen.add(fid)
        row["_id"] = fid
        if row["Link"]:
            page_anchors.setdefault(page_name(row["Link"]), fid)

    links = list(dict.fromkeys(r["Link"] for r in rows if r["Link"]))
    print(f"[INFO] Loading {len(links)} documentation pages...")
    raw = asyncio.run(download_pages(links))

    contents, failed = {}, []
    for link in links:
        html = raw.get(link)
        content = clean_content(html, page_anchors) if html else None
        if content:
            contents[link] = content
        else:
            failed.append(link)

    ui_map = ui_entries_per_page(rows, ui_rows)
    ui_rows_by_name = defaultdict(list)
    for ui in ui_rows:
        ui_rows_by_name[ui["Function"]].append(ui)

    write_reference(rows, contents, ui_map, ui_rows_by_name, output_file)

    size_kb = os.path.getsize(output_file) / 1024
    print(f"[INFO] {len(rows)} functions written to {output_file} ({size_kb:.0f} KB)")
    if failed:
        print(f"[WARN] {len(failed)} pages could not be loaded and are marked in the file:")
        for link in failed:
            print(f"       {link}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Combine the documentation of all Lobster functions into one HTML file."
    )
    parser.add_argument(
        "--refresh", action="store_true",
        help=f"rebuild {os.path.basename(docs.FUNCTION_DOC_LINKS_CSV)} first"
    )
    args = parser.parse_args()
    export_reference(refresh=args.refresh)
