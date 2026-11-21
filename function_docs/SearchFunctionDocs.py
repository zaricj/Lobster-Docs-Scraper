from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from bs4 import BeautifulSoup
from multiprocessing import Process, Queue, cpu_count
from queue import Empty
import argparse
import csv
import os
import time
import re
import random


# ---------------------------
# CONFIG
# ---------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(SCRIPT_DIR)

RESULT_DIR = os.path.join(REPO_DIR, "FunctionsResult")
FUNCTION_DOC_LINKS_CSV = os.path.join(RESULT_DIR, "FunctionDocLinks.csv")
# Functions as listed in the Lobster UI, written by GetAllFunctions.py.
UI_FUNCTIONS_CSV = os.path.join(RESULT_DIR, "LobsterUiFunctions.csv")
KEYWORD_SEARCH_CSV = os.path.join(RESULT_DIR, "FunctionKeywordSearch.csv")

BASE_URL = "https://legacy-docs.lobstersoftware.com/_data/docs/46/en/"
# The sidebar table of contents; it holds the link to every documentation page.
TOC_URL = BASE_URL + "toc.html"
# TOC entry whose children are the function groups.
FUNCTIONS_TOC_PAGE = "functions.html"
TIMEOUT = 20000  # ms
RETRIES = 3
RATE_LIMIT_RANGE = (0.5, 2.0)
MAX_WORKERS = 4  # every worker is a full Firefox hitting the same server

KEYWORDS = ["load balancing", "node controller", "working node"]

FETCH_FAILED = "FETCH FAILED"
NO_MATCH = "No match found"
NO_DOC_PAGE = "No documentation page"

# The UI and the documentation spell a few function names differently.
# Both sides are mapped to the same name after normalize_function_name().
NAME_ALIASES = {
    "call post-executer class": "call post-executor class",
    "manage additional id of channel": "manage additional value of channel",
}


def clean_text(tag):
    """Text of a tag with whitespace collapsed.

    get_text(strip=True) glues the pieces of nested tags together without a
    space ("the <b>node</b> controller" -> "thenodecontroller"), which makes
    multi-word keywords impossible to find.
    """
    return " ".join(tag.get_text(" ").split())


def group_name_from_title(title):
    """'AI functions' -> 'AIFunctions', 'ETL/ELT functions' -> 'ELTFunctions'.

    Same names as the hand-saved group pages used before, so the Group column
    stays comparable with older results.
    """
    name = re.sub(r"\s*functions\s*$", "", title, flags=re.IGNORECASE)
    name = name.split("/")[-1]
    return re.sub(r"[^A-Za-z0-9]", "", name) + "Functions"


def parse_function_list(toc_html):
    """Every function in the documentation's table of contents.

    The TOC tree is Functions -> one entry per group -> one entry per function.
    Groups without function entries (e.g. 'Macros (functions)') are skipped.
    """
    soup = BeautifulSoup(toc_html, "lxml")

    functions_link = soup.find(
        "a", href=lambda h: h and h.split("?")[0] == FUNCTIONS_TOC_PAGE
    )
    groups_list = (
        functions_link.find_parent("li").find("ul") if functions_link else None
    )
    if groups_list is None:
        raise RuntimeError(
            f"'{FUNCTIONS_TOC_PAGE}' with its group list not found in {TOC_URL}; "
            "the documentation layout may have changed"
        )

    data_list = []
    for group_item in groups_list.find_all("li", recursive=False):
        group_link = group_item.find("a")
        function_list = group_item.find("ul")
        if group_link is None or function_list is None:
            continue

        group_name = group_name_from_title(clean_text(group_link))

        for a in function_list.find_all("a"):
            link = a.get("href")
            if link:
                data_list.append(
                    {
                        "Group": group_name,
                        "Function": clean_text(a),
                        "Link": BASE_URL + link,
                    }
                )

    return data_list


def normalize_function_name(name):
    """Name without its parameter list, for matching UI and documentation names.

    The UI shows full signatures ("set-vars(select a, dbalias b, ...)",
    "isFirstRecord?"), the documentation mostly short ones ("set-vars()").
    """
    name = " ".join(name.lower().split())
    # Names like "(int) a / b" start with a bracket; keep those whole.
    name = re.split(r"[(\[?]", name, maxsplit=1)[0] or name
    name = re.sub(r"\s+deprecated$", "", name.strip())
    return NAME_ALIASES.get(name, name)


def is_documented(ui_key, doc_keys):
    """True if a documentation name equals the UI name or is a whole-word
    prefix of it ('update-statement' covers 'update-statement a, alias b')."""
    return any(
        ui_key == key or (ui_key.startswith(key) and ui_key[len(key)] in " ,")
        for key in doc_keys
    )


def undocumented_ui_functions(doc_rows, ui_csv=UI_FUNCTIONS_CSV):
    """Functions listed in the Lobster UI that have no documentation page."""
    if not os.path.exists(ui_csv):
        print(
            f"[WARN] {ui_csv} not found (run GetAllFunctions.py); "
            "the list will only contain documented functions"
        )
        return []

    with open(ui_csv, "r", encoding="utf-8") as f:
        ui_rows = list(csv.DictReader(f))

    doc_keys = {normalize_function_name(r["Function"]) for r in doc_rows}

    return [
        {
            "Group": group_name_from_title(r["Group"]),
            "Function": r["Function"],
            "Link": "",
        }
        for r in ui_rows
        if r["Function"]
        and not is_documented(normalize_function_name(r["Function"]), doc_keys)
    ]


def download_toc():
    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        page = browser.new_page()
        try:
            for attempt in range(RETRIES):
                try:
                    page.goto(TOC_URL, timeout=TIMEOUT)
                    page.wait_for_selector(
                        f'a[href^="{FUNCTIONS_TOC_PAGE}"]',
                        state="attached",
                        timeout=TIMEOUT,
                    )
                    return page.content()
                except PlaywrightTimeout:
                    print(f"[WARN] Timeout ({attempt + 1}/{RETRIES}) → {TOC_URL}")
                if attempt < RETRIES - 1:
                    time.sleep(2**attempt)
        finally:
            browser.close()

    raise RuntimeError(f"Could not load {TOC_URL} after {RETRIES} attempts")


# ---------------------------
# CSV PREP
# ---------------------------
def write_functions_to_csv(csv_output_file=FUNCTION_DOC_LINKS_CSV):
    print(f"[INFO] Reading function list from {TOC_URL}")
    data_list = parse_function_list(download_toc())

    if not data_list:
        raise RuntimeError(f"No functions found in {TOC_URL}")

    undocumented = undocumented_ui_functions(data_list)
    if undocumented:
        print(
            f"[INFO] {len(undocumented)} functions from "
            f"{os.path.basename(UI_FUNCTIONS_CSV)} have no documentation page"
        )
    data_list += undocumented

    os.makedirs(os.path.dirname(os.path.abspath(csv_output_file)), exist_ok=True)

    with open(csv_output_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, quotechar='"', quoting=csv.QUOTE_ALL)
        writer.writerow(["Group", "Function", "Link"])

        for row in data_list:
            writer.writerow([row["Group"], row["Function"], row["Link"]])

    print(f"[INFO] Written {len(data_list)} rows to {csv_output_file}")


# ---------------------------
# SAFE FETCH
# ---------------------------
def fetch_page(page, url):
    """Fetch page with retries + backoff"""
    for attempt in range(RETRIES):
        try:
            page.goto(url, timeout=TIMEOUT)
            page.wait_for_selector("#main-content", timeout=TIMEOUT)
            return page.content()

        except PlaywrightTimeout:
            print(f"[WARN] Timeout ({attempt + 1}/{RETRIES}) → {url}")
        except Exception as e:
            print(f"[ERROR] {url} → {e}")

        if attempt < RETRIES - 1:
            time.sleep(2**attempt)  # exponential backoff

    return None


# ---------------------------
# WORKER
# ---------------------------
def find_matches(html, keyword_pattern):
    soup = BeautifulSoup(html, "lxml")

    article = soup.find("article", {"id": "ht-content"})
    paragraphs = article.find_all("p") if article else []

    matches = []
    for p_tag in paragraphs:
        text = clean_text(p_tag)
        if keyword_pattern.search(text):
            matches.append(text)

    return matches


def worker_task(rows, output_queue, keywords):
    """Process (index, row) pairs. Always ends by putting None on the queue,
    so the parent never waits for results that will not come."""
    keyword_pattern = re.compile(
        "|".join(re.escape(k) for k in keywords), re.IGNORECASE
    )

    try:
        with sync_playwright() as p:
            browser = p.firefox.launch(headless=True)

            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                viewport={"width": 1280, "height": 800},
            )

            page = context.new_page()

            for index, row in rows:
                link = row["Link"]
                matched = FETCH_FAILED

                html = fetch_page(page, link)

                if html:
                    try:
                        matches = find_matches(html, keyword_pattern)
                        matched = " | ".join(matches) if matches else NO_MATCH
                    except Exception as e:
                        print(f"[ERROR] Parsing failed → {link}: {e}")

                output_queue.put(
                    {
                        "Index": index,
                        "Group": row["Group"],
                        "Function": row["Function"],
                        "Link": link,
                        "Matched Paragraphs": matched,
                    }
                )

                # rate limiting (avoid hammering server)
                time.sleep(random.uniform(*RATE_LIMIT_RANGE))

            context.close()
            browser.close()

    except Exception as e:
        print(f"[ERROR] Worker stopped early: {e}")
    finally:
        output_queue.put(None)


# ---------------------------
# MAIN DRIVER
# ---------------------------
def fetch_and_parse_playwright(
    csv_file=FUNCTION_DOC_LINKS_CSV,
    output_file=KEYWORD_SEARCH_CSV,
    keywords=KEYWORDS,
    refresh=False,
):
    if refresh or not os.path.exists(csv_file):
        if not refresh:
            print(f"[INFO] {csv_file} not found, building it")
        write_functions_to_csv(csv_file)

    with open(csv_file, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    if not rows:
        print(f"[WARN] No rows in {csv_file}, nothing to do")
        return

    indexed_rows = list(enumerate(rows))
    # Functions without a documentation page have nothing to fetch.
    to_fetch = [(i, row) for i, row in indexed_rows if row["Link"]]

    num_workers = max(1, min(MAX_WORKERS, cpu_count() - 1, len(to_fetch)))
    chunks = [to_fetch[i::num_workers] for i in range(num_workers)]
    chunks = [chunk for chunk in chunks if chunk]

    output_queue = Queue()
    processes = []

    for chunk in chunks:
        p = Process(target=worker_task, args=(chunk, output_queue, keywords))
        p.start()
        processes.append(p)

    print(f"[INFO] {len(to_fetch)} pages, {len(processes)} workers")

    results = {}
    workers_running = len(processes)

    while workers_running:
        try:
            item = output_queue.get(timeout=5)
        except Empty:
            # A worker that was killed never sends its end marker.
            if not any(p.is_alive() for p in processes):
                break
            continue

        if item is None:
            workers_running -= 1
            continue

        results[item["Index"]] = item
        if len(results) % 25 == 0:
            print(f"[INFO] {len(results)}/{len(to_fetch)} done")

    # Pick up anything still in the pipe after the last worker ended.
    while True:
        try:
            item = output_queue.get(timeout=1)
        except Empty:
            break
        if item is not None:
            results[item["Index"]] = item

    for p in processes:
        p.join()

    failed = 0
    os.makedirs(os.path.dirname(os.path.abspath(output_file)), exist_ok=True)

    with open(output_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, quotechar='"', quoting=csv.QUOTE_ALL)
        writer.writerow(["Group", "Function", "Link", "Matched Paragraphs"])

        # Same order as the input file; rows a dead worker never reached are
        # written as failed instead of silently missing.
        for index, row in indexed_rows:
            r = results.get(index)
            if not row["Link"]:
                matched = NO_DOC_PAGE
            else:
                matched = r["Matched Paragraphs"] if r else FETCH_FAILED
            if matched == FETCH_FAILED:
                failed += 1

            writer.writerow([row["Group"], row["Function"], row["Link"], matched])

    print(f"[INFO] Output saved to {output_file}")
    if failed:
        print(
            f"[WARN] {failed}/{len(to_fetch)} pages could not be fetched "
            f"(marked '{FETCH_FAILED}')"
        )


# ---------------------------
# ENTRY POINT
# ---------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Search the Lobster _data function documentation for keywords."
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help=f"rebuild {os.path.basename(FUNCTION_DOC_LINKS_CSV)} from the online "
        "table of contents even if it already exists",
    )
    parser.add_argument(
        "--list-only",
        action="store_true",
        help=f"only build {os.path.basename(FUNCTION_DOC_LINKS_CSV)}, skip the keyword search",
    )
    args = parser.parse_args()

    if args.list_only:
        write_functions_to_csv()
    else:
        print("[INFO] Starting Playwright scraper...")
        fetch_and_parse_playwright(refresh=args.refresh)
