"""Catalog course database model and operations."""

from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from .__shared__ import Base

if TYPE_CHECKING:
    from .ecampus import EcampusSectionDB
    from .gened import GenEdDB


class CatalogCourseDB(Base):
    """
    SQLAlchemy model for course definitions from the URI Course Catalog.
    Stores in database and linked to EcampusSection by course_code.
    """

    __tablename__ = "data_catalog_courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    course_code: Mapped[str] = mapped_column(
        String, unique=True, nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    subject_code: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True
    )  # {name, description, id}
    credits: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True
    )  # {min, max, value, chosen}
    teaching_methods: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True
    )  # {faceToFaceCheckbox, ...}
    department: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True
    )  # groupFilter1
    department_sub: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True
    )  # groupFilter2
    catalog_id: Mapped[Optional[str]] = mapped_column(
        String, nullable=True
    )  # Internal catalog ID
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )

    # Relationship to sections (no cascade delete)
    sections: Mapped[List["EcampusSectionDB"]] = relationship(
        "EcampusSectionDB", back_populates="course"
    )

    gen_eds: Mapped[List["GenEdDB"]] = relationship(
        "GenEdDB",
        back_populates="course",
        #GenEdDB.course_code has a ForeignKey to catalog_courses.course_code
        #SQLAlchemy can figure out the join automatically
        foreign_keys="[GenEdDB.course_code]",
        # If a course is deleted from the catalog, delete its gen ed requirements too
        cascade="all, delete-orphan",
    )

    @classmethod
    def from_catalog_data(cls, data: Dict[str, Any]) -> "CatalogCourseDB":
        """Create a CatalogCourseDB from raw catalog API data."""
        return cls(
            course_code=data.get("__catalogCourseId", ""),
            title=data.get("title", ""),
            description=data.get("description", ""),
            subject_code=data.get("subjectCode"),
            credits=data.get("credits"),
            teaching_methods=data.get("teachingMethodCheckboxes"),
            department=data.get("groupFilter1"),
            department_sub=data.get("groupFilter2"),
            catalog_id=data.get("id"),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "course_code": self.course_code,
            "title": self.title,
            "description": self.description,
            "subject_code": self.subject_code,
            "credits": self.credits,
            "teaching_methods": self.teaching_methods,
            "department": self.department,
            "department_sub": self.department_sub,
        }

    def __repr__(self) -> str:
        return f"CatalogCourseDB(code={self.course_code!r}, title={self.title!r})"


def add_or_update_catalog_course(
    session: Session, catalog_data: Dict[str, Any]
) -> CatalogCourseDB:
    """
    Add or update a catalog course in the database.

    Args:
        session: SQLAlchemy session
        catalog_data: Raw catalog data dictionary

    Returns:
        CatalogCourseDB instance
    """
    course_code = catalog_data.get("__catalogCourseId") or catalog_data.get(
        "course_code", ""
    )

    # Check if course already exists
    existing = (
        session.query(CatalogCourseDB)
        .filter(CatalogCourseDB.course_code == course_code)
        .first()
    )

    if existing:
        #Update existing
        existing.title = catalog_data.get("title", existing.title)
        existing.description = catalog_data.get("description", existing.description)
        existing.subject_code = catalog_data.get("subjectCode", existing.subject_code)
        existing.credits = catalog_data.get("credits", existing.credits)
        existing.teaching_methods = catalog_data.get(
            "teachingMethodCheckboxes", existing.teaching_methods
        )
        existing.department = catalog_data.get("groupFilter1", existing.department)
        existing.department_sub = catalog_data.get(
            "groupFilter2", existing.department_sub
        )
        existing.catalog_id = catalog_data.get("id", existing.catalog_id)
        session.commit()
        return existing
    else:
        # Create new
        course = CatalogCourseDB.from_catalog_data(catalog_data)
        session.add(course)
        session.commit()
        return course


def get_catalog_course(session: Session, course_code: str) -> Optional[CatalogCourseDB]:
    """
    Retrieve a catalog course by code.

    Args:
        session: SQLAlchemy session
        course_code: The course code to look up

    Returns:
        CatalogCourseDB instance or None if not found
    """
    return (
        session.query(CatalogCourseDB)
        .filter(CatalogCourseDB.course_code == course_code)
        .first()
    )


def get_all_catalog_courses(session: Session) -> List[CatalogCourseDB]:
    """
    Retrieve all catalog courses.

    Args:
        session: SQLAlchemy session

    Returns:
        List of CatalogCourseDB instances
    """
    return session.query(CatalogCourseDB).all()


def delete_catalog_course(session: Session, course_code: str) -> bool:
    """
    Delete a catalog course by code.

    Args:
        session: SQLAlchemy session
        course_code: The course code to delete

    Returns:
        True if deleted, False if not found
    """
    course = (
        session.query(CatalogCourseDB)
        .filter(CatalogCourseDB.course_code == course_code)
        .first()
    )

    if course:
        session.delete(course)
        session.commit()
        return True
    return False
