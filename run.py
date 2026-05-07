"""
Main entry point for scraping catalog and eCampus data into the database.

Examples:
    python run.py --subjects CSC MTH --term FA --year 2025
    python run.py --subjects CSC --update-catalog --max-workers 3 --headless
"""

import argparse
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List

from models import get_session, init_db
from scraper.catalog import persist_catalog_courses
from scraper.ecampus import (
    CourseFilterType,
    PeopleSoftScraper,
    TermType,
    persist_courses_to_db,
)

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)


def scrape_subject(
    subject: str,
    term: TermType,
    year: int,
    course_number: str,
    course_filter: CourseFilterType,
    fetch_details: bool,
    headless: bool,
):
    """Scrape a single subject and persist results."""
    scraper = PeopleSoftScraper(headless=headless)
    courses = scraper.search(
        term=term,
        year=year,
        subject=subject,
        course_number=course_number,
        course_filter=course_filter,
        fetch_details=fetch_details,
    )

    session = get_session()
    try:
        persist_courses_to_db(session, courses)
    finally:
        session.close()

    return subject, len(courses)


def main(argv: List[str] | None = None):
    parser = argparse.ArgumentParser(
        description="Scrape URI catalog/eCampus data into the database."
    )
    parser.add_argument(
        "--subjects",
        nargs="+",
        required=True,
        help="List of subject codes to scrape (e.g., CSC MTH).",
    )
    parser.add_argument(
        "--term",
        default="FA",
        choices=["FA", "SP", "SU", "WI"],
        help="Academic term to scrape.",
    )
    parser.add_argument(
        "--year", type=int, required=True, help="Academic year (e.g., 2025)."
    )
    parser.add_argument(
        "--course-number",
        default="0",
        help="Course number to search for. Defaults to 0 with gte filter.",
    )
    parser.add_argument(
        "--course-filter",
        default="gte",
        choices=["exact", "contains", "gte", "lte"],
        help="Course number filter to use with the search.",
    )
    parser.add_argument(
        "--update-catalog",
        action="store_true",
        default=True,
        help="If set, refresh catalog courses before scraping sections.",
    )
    parser.add_argument(
        "--headless", action="store_true", help="Run browser in headless mode."
    )
    parser.add_argument(
        "--no-details",
        dest="fetch_details",
        action="store_false",
        help="Skip fetching seat counts (detail pages).",
    )
    parser.add_argument(
        "--max-workers", type=int, default=3, help="Max concurrent scrapers to run."
    )

    parser.set_defaults(fetch_details=True)
    args = parser.parse_args(argv)

    init_db()
    subjects = [s.upper() for s in args.subjects]

    if args.update_catalog:
        session = get_session()
        try:
            logger.info("Refreshing catalog data...")
            persist_catalog_courses(session, subjects)
        finally:
            session.close()

    logger.info(f"Starting scrape for subjects: {subjects}")
    with ThreadPoolExecutor(max_workers=args.max_workers) as executor:
        futures = {
            executor.submit(
                scrape_subject,
                subject,
                args.term,
                args.year,
                args.course_number,
                args.course_filter,
                args.fetch_details,
                args.headless,
            ): subject
            for subject in subjects
        }

        for future in as_completed(futures):
            subject = futures[future]
            try:
                _, count = future.result()
                logger.info(f"Scraped {count} course(s) for subject {subject}")
            except Exception as exc:
                logger.error(f"Scrape failed for subject {subject}: {exc}")


if __name__ == "__main__":
    main()
