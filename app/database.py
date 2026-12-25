"""
database.py — SQLAlchemy engine, session factory, and schema initialization.

Supports both SQLite (default for local development) and PostgreSQL
(automatically normalizes `postgres://` and `postgresql://` URLs to use psycopg v3).
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

load_dotenv()

DEFAULT_SQLITE_URL = "sqlite:///./tickets.db"


def normalize_database_url(raw_url: str) -> str:
    """
    Normalize cloud DATABASE_URL formats for SQLAlchemy 2.0 + psycopg v3.

    Railway and Heroku often supply `postgres://...` or `postgresql://...`.
    Rewriting to `postgresql+psycopg://` ensures SQLAlchemy uses the installed
    `psycopg` (v3) driver instead of looking for `psycopg2`.
    """
    url = (raw_url or "").strip() or DEFAULT_SQLITE_URL
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


DATABASE_URL = normalize_database_url(os.getenv("DATABASE_URL", DEFAULT_SQLITE_URL))

_is_sqlite = DATABASE_URL.startswith("sqlite")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if _is_sqlite else {},
    pool_pre_ping=not _is_sqlite,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI dependency yielding a per-request SQLAlchemy Session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_tables(target_engine=None) -> None:
    """Create all ORM tables and indexes if they do not exist yet."""
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=target_engine or engine)
