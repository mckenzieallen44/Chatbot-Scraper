import concurrent.futures
import re
from typing import List
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from models.gened import ScrapedGenEdResult, update_geneds_for_course

GEN_ED_URL = "https://web.uri.edu/general-education/current-gen-ed-course-search/"
MAX_WORKERS = 5  # Number of concurrent requests


def get_base_url(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.scheme:
        parsed = urlparse("http://" + url)
    return f"{parsed.scheme}://{parsed.netloc}"


def expand_course_codes(code: str) -> list[str]:
    """
    Turn things like:
        AAF484 -> ["AAF484"]
        AAF/ENG352 -> ["AAF352", "ENG352"]
    """
    # Cross-list format: AAF/ENG352
    if "/" in code:
        left, right = code.split("/", 1)

        # right looks like ENG352 -> we want number part
        m2 = re.match(r"([A-Za-z]+)(\d+)", right)
        if not m2:
            return [code]  #fallback, don't crash

        right_subject = m2.group(1).upper()
        number = m2.group(2)

        left_subject = re.sub(r"[^A-Za-z]", "", left).upper()

        return [f"{left_subject}{number}", f"{right_subject}{number}"]

    return [code]


def fetch_and_parse_page(url: str) -> List[ScrapedGenEdResult]:
    """
    Fetches a single URL and extracts GenEd results.
    Designed to be run by a worker thread.
    """
    try:
        print(f"Scraping: {url}")
        response = requests.get(url, timeout=10)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        result_div = soup.find_all("div", {"class": "search-filter-results-posts"})
        if not result_div:
            print(f"WARN: No results div found on {url}")
            return []

        result_entries = result_div[0].find_all(
            "div", {"class": "search-filter-result-default"}
        )

        results: list[ScrapedGenEdResult] = []

        # Regex to capture: CODE: Description (GENEDS)
        pattern = re.compile(
            r"^(?P<course_code>[^:]+):\s*(?P<description>.*)\((?P<gen_eds>[^()]*)\)[^()]*$"
        )

        for x in result_entries:
            text_content = x.get_text().strip()
            m = pattern.match(text_content)
            if not m:
                continue

            # --- Extract fields ---
            raw_code = m.group("course_code").strip()
            description = m.group("description").strip()
            gen_eds_raw = m.group("gen_eds").strip()

            # --- Clean up GenEd list ---
            clean_geneds = [g.strip() for g in gen_eds_raw.split(",") if g.strip()]

            # --- Clean up course code ---
            # 1) remove spaces
            raw_code = re.sub(r"\s+", "", raw_code)
            # 2) remove parentheses parts like (PSC484)
            raw_code = re.sub(r"\(.*?\)", "", raw_code)

            # --- Expand cross-listed course codes ---
            for course_code in expand_course_codes(raw_code):
                results.append(
                    ScrapedGenEdResult(
                        course_code=course_code,
                        description=description,
                        geneds=clean_geneds,
                    )
                )

        return results

    except Exception as e:
        print(f"ERROR processing {url}: {e}")
        return []


def scrape_geneds_concurrently() -> List[ScrapedGenEdResult]:
    """
    Main orchestration function.
    1. Scrapes Page 1 to get data AND pagination links.
    2. Uses ThreadPool to scrape remaining pages in parallel.
    3. Aggregates results.
    """
    all_results: list[ScrapedGenEdResult] = []

    # --- Step 1: Get Page 1 ---
    print("Fetching Page 1 and map...")
    page_one_response = requests.get(GEN_ED_URL, timeout=10)
    page_one_response.raise_for_status()
    page_one_soup = BeautifulSoup(page_one_response.text, "html.parser")

    #Extract data from Page 1
    page_one_results = fetch_and_parse_page(GEN_ED_URL)
    all_results.extend(page_one_results)

    # --- Step 2: Find Pagination Links ---
    links_div = page_one_soup.find_all(
        "div", {"class": "results-meta results-meta-before"}
    )
    if not links_div:
        print("WARN: Links div not found; returning page 1 results only.")
        return all_results

    link_elements = links_div[0].find_all("a", {"class": "page-number"})

    base_url = get_base_url(GEN_ED_URL)
    urls_to_scrape: list[str] = []

    for link in link_elements:
        href = link.get("href")
        if href:
            #already absolute this will duplicate base_url.
            full_url = f"{base_url}{href}"
            urls_to_scrape.append(full_url)

    print(f"Found {len(urls_to_scrape)} additional pages to scrape.")

    #Step 3: Concurrent Scraping 
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_url = {
            executor.submit(fetch_and_parse_page, url): url for url in urls_to_scrape
        }
        for future in concurrent.futures.as_completed(future_to_url):
            data = future.result()
            all_results.extend(data)

    return all_results


def save_results_to_db(session: Session, results: List[ScrapedGenEdResult]):
    """
    Iterates through results and updates the database using the
    operation defined in geneds.py
    """
    print(f"Saving {len(results)} courses to database...")
    count = 0
    try:
        for result in results:
            update_geneds_for_course(session, result)
            count += 1
            if count % 100 == 0:
                session.commit()
                print(f"Committed {count} records...")

        session.commit()
        print("Database update complete.")

    except Exception as e:
        session.rollback()
        print(f"Database error: {e}")
        raise


def main():
    from models.__shared__ import get_session

    db_session = get_session()

    try:
        scraped_data = scrape_geneds_concurrently()
        print(f"Total courses scraped: {len(scraped_data)}")

        if scraped_data:
            save_results_to_db(db_session, scraped_data)

            from models.gened import GenEdDB
            count = db_session.query(GenEdDB).count()
            print(f"Total GenEd rows in DB: {count}")

    finally:
        db_session.close()


if __name__ == "__main__":
    main()