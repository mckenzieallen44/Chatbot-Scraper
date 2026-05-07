"""General Education database model and operations."""

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from .__shared__ import Base

if TYPE_CHECKING:
    from .catalog import CatalogCourseDB


# Re-defining the dataclass here for type hinting purposes within the module
@dataclass
class ScrapedGenEdResult:
    course_code: str
    description: str
    geneds: list[str]


class GenEdDB(Base):
    """
    SQLAlchemy model for General Education attributes.
    Designed as a Many-to-One relationship with courses.
    One course can have multiple rows here (one for each GenEd code).
    """

    __tablename__ = "data_gen_eds"

    # Composite unique constraint to prevent duplicate assignment of same GenEd to same course
    __table_args__ = (
        UniqueConstraint("course_code", "gened_code", name="_course_gened_uc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)

    # We link to course_code (String) rather than ID to match the scraper's output
    # and to allow GenEds to exist even if the Catalog entry hasn't been scraped yet.
    course_code: Mapped[str] = mapped_column(
        String, ForeignKey("data_catalog_courses.course_code"), nullable=False, index=True
    )

    # The specific code, e.g., "A1", "B4", "C3"
    gened_code: Mapped[str] = mapped_column(String, nullable=False, index=True)

    # Contextual description (often just the course title or specific req description)
    description: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )

    # Relationship back to the Catalog Course
    # The ForeignKey on course_code tells SQLAlchemy how to join
    course: Mapped["CatalogCourseDB"] = relationship(
        "CatalogCourseDB",
        back_populates="gen_eds",
    )

    def __repr__(self) -> str:
        return f"GenEdDB(course={self.course_code!r}, code={self.gened_code!r})"


#
def catalog_course_exists(session: Session, course_code: str) -> bool:
    # Import here to avoid circular imports at top of file
    from .catalog import CatalogCourseDB
    return (
        session.query(CatalogCourseDB.course_code)
        .filter(CatalogCourseDB.course_code == course_code)
        .first()
        is not None
    )




# -------------------------------------------------------------------------
# Operations
# -------------------------------------------------------------------------


def update_geneds_for_course(
    session: Session, scraped_data: ScrapedGenEdResult
) -> List[GenEdDB]:
    """
    Updates GenEds for a specific course.

    Strategy:
    1. Delete all existing GenEd records for this course_code.
    2. Insert new records based on the list provided.

    This ensures that if a course loses a GenEd attribute in the catalog,
    our database reflects that removal.
    """
    #for now want to skip missing catalog rows
    if not catalog_course_exists(session, scraped_data.course_code):
        print(f"SKIP GenEd (not in catalog): {scraped_data.course_code}")
        return []
    

    # 1. Delete existing entries for this course
    session.query(GenEdDB).filter(
        GenEdDB.course_code == scraped_data.course_code
    ).delete()

    new_entries = []

    # 2. Create new entries
    for code in scraped_data.geneds:
        # Clean the code just in case (e.g., " A1 " -> "A1")
        clean_code = code.strip()

        gen_ed_entry = GenEdDB(
            course_code=scraped_data.course_code,
            gened_code=clean_code,
            description=scraped_data.description,
        )
        session.add(gen_ed_entry)
        new_entries.append(gen_ed_entry)

    session.commit()
    return new_entries


def get_geneds_by_course(session: Session, course_code: str) -> List[GenEdDB]:
    """Retrieve all GenEd requirements satisfied by a specific course."""
    return session.query(GenEdDB).filter(GenEdDB.course_code == course_code).all()


def get_courses_by_gened(session: Session, gened_code: str) -> List[GenEdDB]:
    """
    Retrieve all courses that satisfy a specific GenEd code (e.g., 'A1').
    Returns the GenEdDB objects (which contain the course_code).
    """
    return session.query(GenEdDB).filter(GenEdDB.gened_code == gened_code).all()


def get_all_gened_codes(session: Session) -> List[str]:
    """Return a list of all unique GenEd codes currently in the database."""
    results = session.query(GenEdDB.gened_code).distinct().all()
    return [r[0] for r in results]
