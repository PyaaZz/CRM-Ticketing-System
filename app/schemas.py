"""
schemas.py — Pydantic v2 schemas for request validation and API responses.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, field_validator

VALID_STATUSES = {"Open", "In Progress", "Closed"}
VALID_PRIORITIES = {"Low", "Medium", "High"}


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------


class TicketCreate(BaseModel):
    """Body for POST /api/tickets."""

    customer_name: str
    customer_email: EmailStr
    subject: str
    description: str
    priority: str = "Low"

    @field_validator("customer_name", "subject", "description")
    @classmethod
    def must_not_be_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Field must not be blank")
        return v.strip()

    @field_validator("priority")
    @classmethod
    def priority_must_be_valid(cls, v: str) -> str:
        if v not in VALID_PRIORITIES:
            raise ValueError(
                f"priority must be one of: {', '.join(sorted(VALID_PRIORITIES))}"
            )
        return v


class TicketUpdate(BaseModel):
    """Body for PUT /api/tickets/{ticket_id} — all fields optional."""

    status: Optional[str] = None
    priority: Optional[str] = None
    assigned_to: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("status")
    @classmethod
    def status_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in VALID_STATUSES:
            raise ValueError(
                f"status must be one of: {', '.join(sorted(VALID_STATUSES))}"
            )
        return v

    @field_validator("priority")
    @classmethod
    def priority_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in VALID_PRIORITIES:
            raise ValueError(
                f"priority must be one of: {', '.join(sorted(VALID_PRIORITIES))}"
            )
        return v

    @field_validator("notes")
    @classmethod
    def note_must_not_be_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("notes must not be blank")
        return v.strip() if v else v


# ---------------------------------------------------------------------------
# Response shapes
# ---------------------------------------------------------------------------


class NoteOut(BaseModel):
    """Single internal note inside a ticket detail response."""

    note_text: str
    created_at: datetime

    model_config = {"from_attributes": True}


class TicketSummary(BaseModel):
    """Lightweight ticket row returned by GET /api/tickets."""

    ticket_id: str
    customer_name: str
    subject: str
    status: str
    priority: str
    assigned_to: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class TicketDetail(BaseModel):
    """Full ticket record plus notes, returned by GET /api/tickets/{ticket_id}."""

    ticket_id: str
    customer_name: str
    customer_email: str
    subject: str
    description: str
    status: str
    priority: str
    assigned_to: Optional[str]
    created_at: datetime
    updated_at: datetime
    notes: list[NoteOut]

    model_config = {"from_attributes": True}


class TicketCreateResponse(BaseModel):
    """Response after creating a single ticket."""

    ticket_id: str
    created_at: datetime


class TicketUpdateResponse(BaseModel):
    """Response after updating a ticket."""

    success: bool
    updated_at: datetime


class ImportRowError(BaseModel):
    """Per-row validation failure reported during bulk CSV/Excel import."""

    row: int
    error: str


class TicketImportReport(BaseModel):
    """Summary report returned by POST /api/tickets/import."""

    total_rows: int
    inserted: int
    skipped: int
    duplicates: int
    errors: list[ImportRowError]


class StatsResponse(BaseModel):
    """Aggregated ticket metrics returned by GET /api/stats."""

    total_tickets: int
    by_status: dict[str, int]
    by_priority: dict[str, int]
    avg_resolution_hours: Optional[float]
