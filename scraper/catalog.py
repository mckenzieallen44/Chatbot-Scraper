import json
from typing import Dict, Iterable, List, Optional

import requests

from models import CatalogCourseDB, add_or_update_catalog_course

# you can find this by going to
# https://web.uri.edu/catalog/#/courses
# Inspect Element -> Network
KUALI_API = "https://uri.kuali.co/api/v1"
COURSE_SCHEMA = KUALI_API + "/catalog/schema/67d1d5f37a3472af016158a7/courses"
COURSE_DATA = KUALI_API + "/catalog/courses/67d1d5f37a3472af016158a7?q="
QCOURSE_DATA = KUALI_API + "/catalog/course/67d1d5f37a3472af016158a7/"


def get_course_list() -> List[Dict]:
    """Return the raw course list from the catalog API."""
    txt = requests.get(COURSE_DATA, timeout=60).text
    return json.loads(txt)


def get_course_by_code(course_code: str) -> Dict:
    """Fetch a single catalog entry by its course code."""
    txt = requests.get(QCOURSE_DATA + course_code, timeout=60).text
    return json.loads(txt)


def persist_catalog_courses(session, subject_filter: Optional[Iterable[str]] = None) -> List[CatalogCourseDB]:
    """
    Fetch catalog courses and persist them to the database.

    Args:
        session: SQLAlchemy session.
        subject_filter: Optional iterable of subject codes (e.g., ["CSC"]) to ep.
    """
    raw_courses = get_course_list()
    persisted: List[CatalogCourseDB] = []
    subjects = set(s.upper() for s in subject_filter) if subject_filter else None

    for course in raw_courses:
        subject_code = course.get("subjectCode", {}) or {}
        subject = subject_code.get("code", subject_code.get("name", ""))
        if subjects and subject.upper() not in subjects:
            continue
        persisted.append(add_or_update_catalog_course(session, course))
    return persisted


def main():
    from models.__shared__ import get_session #uses db_url or otherwise points at postgress

    session = get_session()

    persisted = persist_catalog_courses(session)
    session.commit()

    print(f"Retrieved {len(get_course_list())} catalog courses")
    print(f"Persisted {len(persisted)} catalog courses into DB")
    print(persisted[0] if persisted else "No courses persisted")

if __name__ == "__main__":
    main()
