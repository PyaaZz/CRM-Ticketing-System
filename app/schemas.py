"""
schemas.py — Pydantic models for request/response validation and serialisation.

Keeping these separate from models.py means:
  - Routes stay thin (just HTTP logic).
  - ORM models stay pure (no HTTP concerns).
  - Pydantic handles all input validation and error messages automatically.
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, EmailStr, field_validator


# ---------------------------------------------------------------------------
# Request bodies (data coming IN to the API)
# ---------------------------------------------------------------------------

class TicketCreate(BaseModel):
    """Body for POST /api/tickets — all fields are required."""
    customer_name:  str
    customer_email: EmailStr        # Pydantic validates email format for us
    subject:        str
    description:    str
    priority:       str = "Low"

    @field_validator("customer_name", "subject", "description")
    @classmethod
    def must_not_be_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Field must not be blank")
        return v.strip()


VALID_STATUSES = {"Open", "In Progress", "Closed"}
VALID_PRIORITIES = {"Low", "Medium", "High"}


class TicketUpdate(BaseModel):
    """Body for PUT /api/tickets/{ticket_id} — both fields are optional."""
    status: Optional[str] = None    # If provided, must be a valid status
    priority: Optional[str] = None  # If provided, must be a valid priority
    assigned_to: Optional[str] = None # Agent assignee
    notes:  Optional[str] = None    # If provided, a new note is appended

    @field_validator("status")
    @classmethod
    def status_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in VALID_STATUSES:
            raise ValueError(f"status must be one of: {', '.join(sorted(VALID_STATUSES))}")
        return v

    @field_validator("priority")
    @classmethod
    def priority_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in VALID_PRIORITIES:
            raise ValueError(f"priority must be one of: {', '.join(sorted(VALID_PRIORITIES))}")
        return v

    @field_validator("notes")
    @classmethod
    def note_must_not_be_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("notes must not be blank")
        return v.strip() if v else v


# ---------------------------------------------------------------------------
# Response shapes (data going OUT of the API)
# ---------------------------------------------------------------------------

class NoteOut(BaseModel):
    """A single note, as returned inside a ticket detail response."""
    note_text:  str
    created_at: datetime

    model_config = {"from_attributes": True}  # allows .model_validate(orm_object)


class TicketSummary(BaseModel):
    """Lightweight ticket row used in the list endpoint."""
    ticket_id:     str
    customer_name: str
    subject:       str
    status:        str
    priority:      str
    assigned_to:   Optional[str]
    created_at:    datetime

    model_config = {"from_attributes": True}


class TicketDetail(BaseModel):
    """Full ticket data plus its notes, used in the detail endpoint."""
    ticket_id:      str
    customer_name:  str
    customer_email: str
    subject:        str
    description:    str
    status:         str
    priority:       str
    assigned_to:    Optional[str]
    created_at:     datetime
    updated_at:     datetime
    notes:          list[NoteOut]

    model_config = {"from_attributes": True}


class TicketCreateResponse(BaseModel):
    """Minimal response after creating a ticket."""
    ticket_id:  str
    created_at: datetime


class TicketUpdateResponse(BaseModel):
    """Response after updating a ticket."""
    success:    bool
    updated_at: datetime
