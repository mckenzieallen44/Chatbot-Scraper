"""Shared database configuration and SQLAlchemy setup."""
import os #added
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# Database URL - configure as needed
# SQLite for development: sqlite:///./courses.db
# PostgreSQL for production: postgresql://user:password@localhost/courses_db
#changed move from SQ lite -> postgre
DATABASE_URL = os.getenv("DB_URL", "sqlite:///./courses.db")

class Base(DeclarativeBase):
    """Base declarative class for all ORM models."""
    pass

# Use check_same_thread=False so SQLite can be used across threads when scraping in parallel
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, echo=False, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db():
    """Create all database tables."""
    Base.metadata.create_all(bind=engine)


def get_session():
    """Get a new database session."""
    init_db()
    return SessionLocal()
