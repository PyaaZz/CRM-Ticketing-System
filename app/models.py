"""
models.py — SQLAlchemy ORM table definitions.

Two tables only:
  - Ticket  : the support ticket itself
  - Note    : internal notes attached to a ticket (one-to-many)
"""

from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow() -> datetime:
    """Return the current UTC time (timezone-aware)."""
    return datetime.now(timezone.utc)


class Ticket(Base):
    """
    Represents a customer support ticket.

    ticket_id is the human-readable ID (e.g. "TKT-001") used in URLs and
    displayed to users. The plain integer `id` is only used internally by
    SQLAlchemy as the primary key.
    """
    __tablename__ = "tickets"

    id             = Column(Integer, primary_key=True, autoincrement=True)
    ticket_id      = Column(String(20), unique=True, nullable=False, index=True)
    customer_name  = Column(String(255), nullable=False)
    customer_email = Column(String(255), nullable=False)
    subject        = Column(String(500), nullable=False)
    description    = Column(Text, nullable=False)
    status         = Column(String(20), nullable=False, default="Open")
    priority       = Column(String(20), nullable=False, default="Low")
    assigned_to    = Column(String(255), nullable=True)
    created_at     = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at     = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    # SQLAlchemy relationship: ticket.notes gives the list of Note objects.
    # cascade="all, delete-orphan" means notes are deleted if the ticket is deleted.
    notes = relationship("Note", back_populates="ticket", cascade="all, delete-orphan", order_by="Note.created_at")


class Note(Base):
    """
    A free-text internal note added to a ticket by a support agent.

    Linked to its parent ticket via the string ticket_id (e.g. "TKT-001"),
    matching how the frontend and API refer to tickets — no integer FK leaks out.
    """
    __tablename__ = "notes"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    ticket_id  = Column(String(20), ForeignKey("tickets.ticket_id"), nullable=False, index=True)
    note_text  = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    # Back-reference so note.ticket gives the parent Ticket object.
    ticket = relationship("Ticket", back_populates="notes")
