"""
Course models package.
Provides database models and collated Course model for querying from both tables.
"""

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from .__shared__ import SessionLocal, get_session, init_db

# Import all models first to ensure they're registered with SQLAlchemy
# before any relationship configurations are evaluated
from .catalog import CatalogCourseDB
from .ecampus import EcampusSectionDB
from .gened import GenEdDB

# Now import the functions
from .catalog import (
    add_or_update_catalog_course,
    delete_catalog_course,
    get_all_catalog_courses,
    get_catalog_course,
)
from .ecampus import (
    add_or_update_ecampus_section,
    delete_ecampus_section,
    get_all_sections,
    get_ecampus_section,
    get_open_sections,
    get_sections_by_course,
)
from .gened import (
    get_geneds_by_course,
    get_courses_by_gened,
    get_all_gened_codes,
    update_geneds_for_course,
)

# Export all database-related items
__all__ = [
    # Database utilities
    "init_db",
    "get_session",
    "SessionLocal",
    # Models
    "CatalogCourseDB",
    "EcampusSectionDB",
    "GenEdDB",
    "Course",
    # Catalog functions
    "add_or_update_catalog_course",
    "get_catalog_course",
    "get_all_catalog_courses",
    "delete_catalog_course",
    # eCampus functions
    "add_or_update_ecampus_section",
    "get_ecampus_section",
    "get_sections_by_course",
    "get_open_sections",
    "get_all_sections",
    "delete_ecampus_section",
    # GenEd functions
    "get_geneds_by_course",
    "get_courses_by_gened",
    "get_all_gened_codes",
    "update_geneds_for_course",
    # Course collation functions
    "get_course",
    "get_all_courses",
]


class Course:
    """
    Collated course model that pulls from both database tables.
    Provides unified access to course definition and all available sections.
    Acts as a Data Transfer Object (DTO) for API responses and business logic.
    """

    def __init__(
        self, catalog_course: CatalogCourseDB, sections: List[EcampusSectionDB]
    ):
        """
        Initialize a Course from database models.

        Args:
            catalog_course: CatalogCourseDB instance
            sections: List of EcampusSectionDB instances
        """
        self.catalog_course = catalog_course
        self.sections = sections

    @classmethod
    def from_course_code(cls, course_code: str, session: Session) -> Optional["Course"]:
        """
        Load a course by code from the database.

        Args:
            course_code: The course code to load
            session: SQLAlchemy session

        Returns:
            Course instance or None if not found
        """
        catalog = get_catalog_course(session, course_code)

        if not catalog:
            return None

        sections = get_sections_by_course(session, course_code)

        return cls(catalog, sections)

    @classmethod
    def from_all_courses(cls, session: Session) -> List["Course"]:
        """
        Load all courses with their sections from the database.

        Args:
            session: SQLAlchemy session

        Returns:
            List of Course instances
        """
        catalog_courses = get_all_catalog_courses(session)
        courses = []

        for catalog in catalog_courses:
            sections = get_sections_by_course(session, str(catalog.course_code))
            courses.append(cls(catalog, sections))

        return courses

    def get_course_code(self) -> str:
        """Get the course code."""
        return self.catalog_course.course_code

    def get_title(self) -> str:
        """Get the course title."""
        return self.catalog_course.title

    def get_description(self) -> str:
        """Get the course description."""
        return self.catalog_course.description or ""

    def get_credits(self) -> Dict[str, Any]:
        """Get credit information."""
        return self.catalog_course.credits or {}

    def get_subject(self) -> str:
        """Get subject code name."""
        if self.catalog_course.subject_code:
            return self.catalog_course.subject_code.get("name", "")
        return ""

    def get_open_sections(self) -> List[EcampusSectionDB]:
        """Get all open sections with available seats."""
        return [s for s in self.sections if s.is_open()]

    def get_sections_by_type(self, section_type: str) -> List[EcampusSectionDB]:
        """
        Get sections filtered by type.

        Args:
            section_type: Section type to filter by (e.g., "LEC", "LAB")

        Returns:
            List of matching sections
        """
        return [s for s in self.sections if str(s.section_type) == section_type]

    def get_instructors(self):
        """Get list of unique instructors teaching this course."""
        return list(
            set(s.instructor for s in self.sections if s.instructor is not None)
        )

    def to_dict(self) -> Dict[str, Any]:
        """
        Convert to dictionary for API response or storage.

        Returns:
            Dictionary representation of the course
        """
        return {
            "course_code": self.get_course_code(),
            "title": self.get_title(),
            "description": self.get_description(),
            "subject": self.get_subject(),
            "credits": self.get_credits(),
            "sections": [s.to_dict() for s in self.sections],
            "instructors": self.get_instructors(),
        }

    def __repr__(self) -> str:
        return f"Course(code={self.get_course_code()!r}, sections={len(self.sections)})"


# Convenience functions for Course collation
def get_course(course_code: str, session: Optional[Session] = None) -> Optional[Course]:
    """
    Get a single course by code.

    Args:
        course_code: The course code to retrieve
        session: Optional SQLAlchemy session. If not provided, a new one is created.

    Returns:
        Course instance or None if not found
    """
    if session is None:
        session = SessionLocal()
        should_close = True
    else:
        should_close = False

    try:
        return Course.from_course_code(course_code, session)
    finally:
        if should_close:
            session.close()


def get_all_courses(session: Optional[Session] = None) -> List[Course]:
    """
    Get all courses with their sections.

    Args:
        session: Optional SQLAlchemy session. If not provided, a new one is created.

    Returns:
        List of Course instances
    """
    if session is None:
        session = SessionLocal()
        should_close = True
    else:
        should_close = False

    try:
        return Course.from_all_courses(session)
    finally:
        if should_close:
            session.close()
