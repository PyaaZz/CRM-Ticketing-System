"""
database.py — SQLAlchemy setup.

Responsibilities:
  1. Read DATABASE_URL from the environment (falls back to a local SQLite file).
  2. Create the SQLAlchemy engine and session factory.
  3. Expose `get_db` — a FastAPI dependency that hands each request a fresh
     DB session and closes it automatically when the request is done.
  4. Expose `create_tables` called once at app startup to create all tables.
"""

import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from dotenv import load_dotenv

# Load variables from a local .env file if it exists (ignored in production
# where env vars are set directly by the host, e.g. Railway).
load_dotenv()

# Default to a local SQLite file so the app works out-of-the-box with no setup.
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./tickets.db")

# `check_same_thread=False` is required for SQLite when used with FastAPI
# because FastAPI may handle a single request across multiple threads.
# This argument is harmless and ignored for other databases like PostgreSQL.
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)

# Each call to SessionLocal() gives us a new database session (connection).
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# All ORM models inherit from this Base so SQLAlchemy knows about them.
class Base(DeclarativeBase):
    pass


def get_db():
    """
    FastAPI dependency: yields a DB session for a single request, then closes it.

    Usage in a route:
        @router.get("/example")
        def my_route(db: Session = Depends(get_db)):
            ...
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_tables():
    """Create all tables defined in models.py (called once at app startup)."""
    # Import models here so Base knows about them before create_all runs.
    from app import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
