"""eCampus section database model and operations."""

from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint

from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from .__shared__ import Base

if TYPE_CHECKING:
    from .catalog import CatalogCourseDB


class EcampusSectionDB(Base):
    """
    SQLAlchemy model for course sections from eCampus enrollment system.
    Represents specific offerings of courses with enrollment data.
    No cascade delete - sections can be deleted/readded independently.
    """

    __tablename__ = "data_ecampus_sections"

    __table_args__ = (
        UniqueConstraint("strm", "class_number", name="uq_data_ecampus_strm_classnum"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)

    strm: Mapped[str] = mapped_column(String, nullable=False, index=True)

    course_code: Mapped[str] = mapped_column(
        String, ForeignKey("data_catalog_courses.course_code"), nullable=False, index=True
    )

    #id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    #course_code: Mapped[str] = mapped_column(
    #    String, ForeignKey("data_catalog_courses.course_code"), nullable=False, index=True
    #)
    class_number: Mapped[str] = mapped_column(##################
        String, nullable=False, index=True
    )
    section_code: Mapped[str] = mapped_column(String, nullable=False)
    section_type: Mapped[str] = mapped_column(
        String, nullable=False
    )  # LEC, LAB, SEM, etc.
    instructor: Mapped[str] = mapped_column(String, nullable=False)
    room: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    days_times: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    dates: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(
        String, nullable=False
    )  # Open, Closed, Waitlist
    schedule: Mapped[Optional[list]] = mapped_column(
        JSON, nullable=True
    )  # [[day, start_time, end_time], ...]
    capacity: Mapped[int] = mapped_column(Integer, default=0)
    enrollment: Mapped[int] = mapped_column(Integer, default=0)
    available: Mapped[int] = mapped_column(Integer, default=0)
    wait_cap: Mapped[int] = mapped_column(Integer, default=0)
    wait_tot: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )

    # Relationship to catalog course (no cascade delete)
    course: Mapped["CatalogCourseDB"] = relationship(
        "CatalogCourseDB", back_populates="sections"
    )

    @classmethod
    def from_ecampus_data(
        cls, course_code: str, data: Dict[str, Any]
    ) -> "EcampusSectionDB":
        """Create an EcampusSectionDB from raw eCampus API data."""
        return cls(
            strm=data.get("strm", ""), #added
            course_code=course_code,
            class_number=data.get("class_number", ""),
            section_code=data.get("section_code", ""),
            section_type=data.get("section_type", ""),
            instructor=data.get("instructor", ""),
            room=data.get("room", ""),
            days_times=data.get("days_times", ""),
            dates=data.get("dates", ""),
            status=data.get("status", ""),
            schedule=data.get("schedule", []),
            capacity=data.get("capacity", 0),
            enrollment=data.get("enrollment", 0),
            available=data.get("available", 0),
            wait_cap=data.get("wait_cap", 0),
            wait_tot=data.get("wait_tot", 0),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "course_code": self.course_code,
            "class_number": self.class_number,
            "section_code": self.section_code,
            "section_type": self.section_type,
            "instructor": self.instructor,
            "room": self.room,
            "days_times": self.days_times,
            "dates": self.dates,
            "status": self.status,
            "schedule": self.schedule,
            "capacity": self.capacity,
            "enrollment": self.enrollment,
            "available": self.available,
            "wait_cap": self.wait_cap,
            "wait_tot": self.wait_tot,
            "strm": self.strm
        }

    def is_open(self) -> bool:
        """Check if section has available seats."""
        return self.available > 0

    def is_full(self) -> bool:
        """Check if section is at capacity."""
        return self.enrollment >= self.capacity

    def __repr__(self) -> str:
        return f"EcampusSectionDB(code={self.section_code!r}, type={self.section_type!r}, instructor={self.instructor!r})"


def add_or_update_ecampus_section(
    session: Session, course_code: str, section_data: Dict[str, Any] 
) -> EcampusSectionDB:
    """
    Add or update an eCampus section in the database.
    Useful for updating enrollment changes.

    Args:
        session: SQLAlchemy session
        course_code: The course code this section belongs to
        section_data: Raw section data dictionary

    Returns:
        EcampusSectionDB instance
    """
    class_number = section_data.get("class_number", "")
    strm = section_data.get("strm", "")

    # Check if section already exists
    existing = (
        session.query(EcampusSectionDB)
        .filter(EcampusSectionDB.strm == strm, EcampusSectionDB.class_number == class_number)
        .first()
    )

    if existing:
        # Update existing (useful for enrollment changes)
        existing.section_code = section_data.get("section_code", existing.section_code)
        existing.section_type = section_data.get("section_type", existing.section_type)
        existing.instructor = section_data.get("instructor", existing.instructor)
        existing.room = section_data.get("room", existing.room)
        existing.days_times = section_data.get("days_times", existing.days_times)
        existing.dates = section_data.get("dates", existing.dates)
        existing.status = section_data.get("status", existing.status)
        existing.schedule = section_data.get("schedule", existing.schedule)
        existing.capacity = section_data.get("capacity", existing.capacity)
        existing.enrollment = section_data.get("enrollment", existing.enrollment)
        existing.available = section_data.get("available", existing.available)
        existing.wait_cap = section_data.get("wait_cap", existing.wait_cap)
        existing.wait_tot = section_data.get("wait_tot", existing.wait_tot)
        session.commit()
        return existing
    else:
        # Create new
        section = EcampusSectionDB.from_ecampus_data(course_code, section_data)
        session.add(section)
        session.commit()
        return section


def get_ecampus_section(
    session: Session, strm: str, class_number: str
) -> Optional[EcampusSectionDB]:
    """
    Retrieve an eCampus section by class number.

    Args:
        session: SQLAlchemy session
        class_number: The class number to look up

    Returns:
        EcampusSectionDB instance or None if not found
    """
    return (
        session.query(EcampusSectionDB)
        .filter(EcampusSectionDB.class_number == class_number)
        .first()
    )


def get_sections_by_course(
    session: Session, course_code: str
) -> List[EcampusSectionDB]:
    """
    Retrieve all sections for a specific course.

    Args:
        session: SQLAlchemy session
        course_code: The course code to look up

    Returns:
        List of EcampusSectionDB instances
    """
    return (
        session.query(EcampusSectionDB)
        .filter(EcampusSectionDB.course_code == course_code)
        .all()
    )


def get_sections_by_type(
    session: Session, course_code: str, section_type: str
) -> List[EcampusSectionDB]:
    """
    Retrieve sections for a course filtered by type.

    Args:
        session: SQLAlchemy session
        course_code: The course code to look up
        section_type: The section type to filter by (e.g., "LEC", "LAB")

    Returns:
        List of EcampusSectionDB instances
    """
    return (
        session.query(EcampusSectionDB)
        .filter(
            EcampusSectionDB.course_code == course_code,
            EcampusSectionDB.section_type == section_type,
        )
        .all()
    )


def get_open_sections(session: Session, course_code: str) -> List[EcampusSectionDB]:
    """
    Retrieve all open sections for a course.

    Args:
        session: SQLAlchemy session
        course_code: The course code to look up

    Returns:
        List of open EcampusSectionDB instances
    """
    sections = (
        session.query(EcampusSectionDB)
        .filter(EcampusSectionDB.course_code == course_code)
        .all()
    )
    return [s for s in sections if s.is_open()]


def get_all_sections(session: Session) -> List[EcampusSectionDB]:
    """
    Retrieve all sections.

    Args:
        session: SQLAlchemy session

    Returns:
        List of all EcampusSectionDB instances
    """
    return session.query(EcampusSectionDB).all()


def delete_ecampus_section(session: Session, strm: str, class_number: str) -> bool:
    """
    Delete an eCampus section by class number.

    Args:
        session: SQLAlchemy session
        class_number: The class number to delete

    Returns:
        True if deleted, False if not found
    """
    section = (
        session.query(EcampusSectionDB)
        .filter(EcampusSectionDB.class_number == class_number)
        .first()
    )

    if section:
        session.delete(section)
        session.commit()
        return True
    return False
