"""
models.py — SQLAlchemy ORM table definitions.

Tables:
  - tickets : customer support tickets with indexed lookup/filter columns
  - notes   : internal agent notes linked one-to-many to tickets
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def format_ticket_id(pk: int) -> str:
    """
    Derive a human-readable, collision-safe ticket ID from the database primary key.

    Zero-padded to 6 digits (e.g. 1 -> 'TKT-000001', 12345 -> 'TKT-012345').
    """
    return f"TKT-{pk:06d}"


class Ticket(Base):
    """
    Represents a customer support ticket.

    `id` is an autoincrement primary key (`AUTOINCREMENT` enabled on SQLite so
    deleted IDs are never reused). `ticket_id` (e.g. 'TKT-000001') is derived
    from `id` within the inserting transaction and enforced by a UNIQUE index.
    """

    __tablename__ = "tickets"
    __table_args__ = (
        Index("ix_tickets_status_created_at", "status", "created_at"),
        {"sqlite_autoincrement": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ticket_id = Column(String(20), unique=True, nullable=False, index=True)
    customer_name = Column(String(255), nullable=False)
    customer_email = Column(String(255), nullable=False, index=True)
    subject = Column(String(500), nullable=False)
    description = Column(Text, nullable=False)
    status = Column(String(20), nullable=False, default="Open", index=True)
    priority = Column(String(20), nullable=False, default="Low")
    assigned_to = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    notes = relationship(
        "Note",
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="Note.created_at",
    )


class Note(Base):
    """Internal support agent note attached to a ticket."""

    __tablename__ = "notes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ticket_id = Column(
        String(20), ForeignKey("tickets.ticket_id"), nullable=False, index=True
    )
    note_text = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    ticket = relationship("Ticket", back_populates="notes")
