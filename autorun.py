"""
Automated course scraper that:
1. Fetches course catalog data for all subjects
2. Scrapes eCampus sections for each subject
3. Persists all results to the database

Results are persisted between runs - the database acts as the cache.
"""

import argparse
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional

from models.__shared__ import get_session, init_db
from scraper.catalog import persist_catalog_courses
from scraper.ecampus import PeopleSoftScraper, persist_courses_to_db

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def get_subject_codes_from_catalog() -> List[str]:
    """
    Fetch all unique subject codes from the catalog courses table.

    Returns:
        List[str]: List of unique subject codes (e.g., ['CSC', 'MTH', 'BIO'])
    """
    session = None
    try:
        from models.catalog import CatalogCourseDB

        session = get_session()

        # Query all courses with subject codes
        courses = (
            session.query(CatalogCourseDB.subject_code)
            .filter(CatalogCourseDB.subject_code.isnot(None))
            .all()
        )

        # Extract subject code names from the JSON field
        # subject_code is a dict like {name: 'CSC', description: '...', id: '...'}
        subject_names = set()
        for (subject_code_dict,) in courses:
            if subject_code_dict and isinstance(subject_code_dict, dict):
                name = subject_code_dict.get("name")
                if name:
                    subject_names.add(name)

        # Return sorted list
        return sorted(list(subject_names))
    except Exception as e:
        logger.error(
            f"Error querying subject codes from catalog: {str(e)}", exc_info=True
        )
        return []
    finally:
        if session:
            try:
                session.close()
            except Exception as e:
                logger.error(
                    f"Error closing session in get_subject_codes_from_catalog: {str(e)}"
                )


def scrape_subject_ecampus(
    subject: str,
    term: str,
    year: int,
    headless: bool = True,
    fetch_details: bool = True,
    course_number: str = "0",
    course_filter: str = "gte",
) -> int:
    """
    Scrape eCampus sections for a single subject.

    Args:
        subject: Subject code (e.g., 'CSC')
        term: Academic term ('FA', 'SP', 'SU', 'WJ')
        year: Academic year
        headless: Run browser in headless mode
        fetch_details: Fetch enrollment details
        course_number: Course number filter (default: "0" for courses >= 000)
        course_filter: Filter type (default: "gte" for >=)

    Returns:
        int: Number of sections scraped, or -1 if failed
    """
    scraper = None
    session = None

    try:
        logger.info(f"Starting eCampus scrape for {subject}...")

        # Initialize scraper with error handling
        try:
            scraper = PeopleSoftScraper(headless=headless)
        except Exception as e:
            logger.error(f"Failed to initialize scraper for {subject}: {str(e)}")
            return -1

        # Perform search with error handling
        try:
            courses = scraper.search(
                term=term,
                year=year,
                subject=subject,
                course_number=course_number,
                course_filter=course_filter,
                fetch_details=fetch_details,
            )
        except Exception as e:
            logger.error(
                f"Failed to search eCampus for {subject}: {str(e)}", exc_info=True
            )
            return -1

        # Validate results
        if courses is None:
            logger.warning(f"Search returned None for {subject}")
            return 0

        # Persist to database with error handling
        try:
            session = get_session()
            persist_courses_to_db(session, courses)
            session.commit()
        except Exception as e:
            logger.error(
                f"Failed to persist {subject} to database: {str(e)}", exc_info=True
            )
            if session:
                try:
                    session.rollback()
                except Exception as rollback_error:
                    logger.error(
                        f"Error during rollback for {subject}: {str(rollback_error)}"
                    )
            return -1

        # Count total sections
        total_sections = sum(len(course.sections) for course in courses)

        logger.info(
            f"Successfully scraped {subject}: {len(courses)} courses, {total_sections} sections"
        )
        return total_sections

    except Exception as e:
        logger.error(f"Unexpected error scraping {subject}: {str(e)}", exc_info=True)
        if session:
            try:
                session.rollback()
            except Exception as rollback_error:
                logger.error(
                    f"Error during rollback for {subject}: {str(rollback_error)}"
                )
        return -1

    finally:
        # Ensure cleanup happens even if there are errors
        if scraper:
            try:
                scraper.driver.quit()
            except Exception as e:
                logger.error(f"Error closing scraper for {subject}: {str(e)}")
        if session:
            try:
                session.close()
            except Exception as e:
                logger.error(f"Error closing session for {subject}: {str(e)}")


def main():
    """Main entry point for automated scraping."""
    parser = argparse.ArgumentParser(
        description="Automated course catalog and eCampus scraper"
    )

    # Required arguments
    parser.add_argument(
        "--term",
        required=True,
        choices=["FA", "SP", "SU", "WJ"],
        help="Academic term (FA=Fall, SP=Spring, SU=Summer, WJ=Winter)",
    )
    parser.add_argument(
        "--year", required=True, type=int, help="Academic year (e.g., 2025)"
    )

    # Optional arguments
    parser.add_argument(
        "--subjects",
        nargs="+",
        help="Specific subject codes to scrape (e.g., CSC MTH). If not provided, scrapes all subjects from catalog.",
    )
    parser.add_argument(
        "--skip-catalog",
        action="store_true",
        help="Skip updating the catalog (use existing catalog data)",
    )
    parser.add_argument(
        "--headless", action="store_true", help="Run browser in headless mode"
    )
    parser.add_argument(
        "--no-details",
        action="store_true",
        help="Skip fetching enrollment details (faster but incomplete data)",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=5,
        help="Maximum number of concurrent scrapers (default: 5)",
    )
    parser.add_argument(
        "--course-number",
        default="0",
        help="Course number filter (default: 0 with gte filter for courses >= 000)",
    )
    parser.add_argument(
        "--course-filter",
        default="gte",
        choices=["exact", "contains", "gte", "lte"],
        help="Course number filter type (default: gte). Use with --course-number.",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry failed subjects once after all subjects complete",
    )

    args = parser.parse_args()

    # Initialize database with error handling
    logger.info("Initializing database...")
    try:
        init_db()
    except Exception as e:
        logger.error(f"Failed to initialize database: {str(e)}", exc_info=True)
        logger.error("Cannot proceed without database. Exiting.")
        return

    # Step 1: Update catalog courses
    if not args.skip_catalog:
        logger.info("Step 1: Fetching catalog courses...")
        session = None
        try:
            session = get_session()
            # Filter by subjects if provided
            subject_filter = args.subjects if args.subjects else None

            catalog_courses = persist_catalog_courses(session, subject_filter)
            session.commit()

            logger.info(
                f"Catalog update complete: {len(catalog_courses)} courses persisted"
            )
        except Exception as e:
            logger.error(f"Error updating catalog: {str(e)}", exc_info=True)
            if session:
                try:
                    session.rollback()
                except Exception as rollback_error:
                    logger.error(
                        f"Error during catalog rollback: {str(rollback_error)}"
                    )
            logger.warning(
                "Catalog update failed, but continuing with eCampus scraping..."
            )
        finally:
            if session:
                try:
                    session.close()
                except Exception as e:
                    logger.error(f"Error closing catalog session: {str(e)}")
    else:
        logger.info("Skipping catalog update (--skip-catalog flag set)")

    # Step 2: Get subject codes to scrape
    if args.subjects:
        subject_codes = args.subjects
        logger.info(f"Using provided subjects: {', '.join(subject_codes)}")
    else:
        logger.info("Fetching all subject codes from catalog...")
        try:
            subject_codes = get_subject_codes_from_catalog()
            if subject_codes:
                logger.info(
                    f"Found {len(subject_codes)} subject codes: {', '.join(subject_codes)}"
                )
            else:
                logger.warning("No subject codes found in catalog.")
        except Exception as e:
            logger.error(f"Error fetching subject codes: {str(e)}", exc_info=True)
            subject_codes = []

    if not subject_codes:
        logger.error("No subject codes to scrape. Exiting.")
        logger.error(
            "Either provide --subjects argument or ensure catalog has been populated."
        )
        return

    # Step 3: Scrape eCampus for each subject
    logger.info(
        f"Step 2: Starting eCampus scraping for {len(subject_codes)} subjects..."
    )
    logger.info(f"Using {args.max_workers} concurrent workers")

    def scrape_subjects_batch(
        subjects_to_scrape: List[str], is_retry: bool = False
    ) -> tuple:
        """Scrape a batch of subjects and return stats."""
        total_sections = 0
        successful_subjects = 0
        failed_subjects = []

        prefix = "RETRY - " if is_retry else ""

        try:
            with ThreadPoolExecutor(max_workers=args.max_workers) as executor:
                # Submit all scraping tasks
                future_to_subject = {
                    executor.submit(
                        scrape_subject_ecampus,
                        subject=subject,
                        term=args.term,
                        year=args.year,
                        headless=args.headless,
                        fetch_details=not args.no_details,
                        course_number=args.course_number,
                        course_filter=args.course_filter,
                    ): subject
                    for subject in subjects_to_scrape
                }

                # Process completed tasks
                for future in as_completed(future_to_subject):
                    subject = future_to_subject[future]
                    try:
                        sections_count = future.result()
                        if sections_count > 0:
                            total_sections += sections_count
                            successful_subjects += 1
                            logger.info(f"{prefix}✓ {subject} completed successfully")
                        elif sections_count == 0:
                            logger.warning(
                                f"{prefix}○ {subject} returned 0 sections (may be empty)"
                            )
                            successful_subjects += 1
                        else:  # sections_count == -1 means error
                            logger.error(f"{prefix}✗ {subject} failed")
                            failed_subjects.append(subject)
                    except Exception as e:
                        logger.error(
                            f"{prefix}✗ {subject} task exception: {str(e)}",
                            exc_info=True,
                        )
                        failed_subjects.append(subject)

        except Exception as e:
            logger.error(f"Executor error during batch: {str(e)}", exc_info=True)

        return total_sections, successful_subjects, failed_subjects

    # Initial scraping attempt
    total_sections, successful_subjects, failed_subjects = scrape_subjects_batch(
        subject_codes
    )

    # Retry failed subjects if requested
    if args.retry_failed and failed_subjects:
        logger.info("=" * 60)
        logger.info(f"RETRYING {len(failed_subjects)} FAILED SUBJECTS")
        logger.info("=" * 60)
        logger.info(f"Failed subjects to retry: {', '.join(failed_subjects)}")

        retry_sections, retry_successful, still_failed = scrape_subjects_batch(
            failed_subjects, is_retry=True
        )

        # Update totals
        total_sections += retry_sections
        successful_subjects += retry_successful
        failed_subjects = still_failed

    # Final Summary
    logger.info("=" * 60)
    logger.info("SCRAPING COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Successful subjects: {successful_subjects}/{len(subject_codes)}")
    logger.info(f"Total sections scraped: {total_sections}")

    if failed_subjects:
        logger.warning("=" * 60)
        logger.warning(f"FAILED SUBJECTS ({len(failed_subjects)}):")
        logger.warning("=" * 60)
        for subject in failed_subjects:
            logger.warning(f"  - {subject}")
        logger.warning("=" * 60)
        logger.warning(
            "Consider re-running with --retry-failed or manually investigating these subjects"
        )
    else:
        logger.info("All subjects scraped successfully!")

    logger.info("All results have been persisted to courses.db")
    logger.info("=" * 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.warning("\nScript interrupted by user (Ctrl+C). Exiting gracefully...")
    except Exception as e:
        logger.critical(f"Unhandled exception in main: {str(e)}", exc_info=True)
        logger.critical("Script terminated due to critical error.")
