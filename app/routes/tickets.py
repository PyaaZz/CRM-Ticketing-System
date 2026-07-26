"""
tickets.py — All 4 REST endpoints for the ticketing system.

Endpoints:
  POST   /api/tickets              — Create a new ticket
  GET    /api/tickets              — List tickets (with optional filter/search)
  GET    /api/tickets/{ticket_id}  — Get full ticket detail + notes
  PUT    /api/tickets/{ticket_id}  — Update status and/or add a note (agents only)
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Security
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import or_, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Note, Ticket
from app.schemas import (
    TicketCreate,
    TicketCreateResponse,
    TicketDetail,
    TicketSummary,
    TicketUpdate,
    TicketUpdateResponse,
)

router = APIRouter(prefix="/api/tickets", tags=["tickets"])

# Reuse the HTTPBearer scheme for extracting the token from the
# "Authorization: Bearer <token>" header.
_bearer = HTTPBearer(auto_error=False)


def verify_agent(
    credentials: HTTPAuthorizationCredentials = Security(_bearer),
) -> str:
    """
    FastAPI dependency that enforces agent-only access.

    Reads the Bearer token from the Authorization header and checks it
    against the in-memory set of valid tokens in auth.py.
    Returns 403 if the token is missing or invalid.

    Usage in a route:
        @router.put(...)
        def update(agent: str = Depends(verify_agent), ...):
    """
    from app.routes.auth import VALID_TOKENS

    if credentials is None or credentials.credentials not in VALID_TOKENS:
        raise HTTPException(
            status_code=403,
            detail="Agent authentication required. Please log in as an agent to perform this action.",
        )
    return credentials.credentials


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _generate_ticket_id(db: Session) -> str:
    """
    Generate the next sequential ticket ID in the format TKT-NNN.

    Strategy: count how many tickets already exist, add 1.
    Simple and easy to explain — the trade-off (gaps after deletes) is
    acceptable for this use-case and worth discussing in an interview.
    """
    count = db.query(func.count(Ticket.id)).scalar()  # total rows in table
    next_num = count + 1
    return f"TKT-{next_num:03d}"  # zero-pads to at least 3 digits


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 1. POST /api/tickets — Create a ticket
# ---------------------------------------------------------------------------

@router.post("", response_model=TicketCreateResponse, status_code=201)
def create_ticket(payload: TicketCreate, db: Session = Depends(get_db)):
    """
    Create a new support ticket.

    - Validates the request body via the TicketCreate Pydantic schema.
    - Auto-generates a sequential ticket_id (TKT-001, TKT-002, …).
    - Returns the new ticket_id and its creation timestamp.
    """
    ticket_id = _generate_ticket_id(db)
    now = _utcnow()

    ticket = Ticket(
        ticket_id=ticket_id,
        customer_name=payload.customer_name,
        customer_email=payload.customer_email,
        subject=payload.subject,
        description=payload.description,
        status="Open",
        priority=payload.priority,
        created_at=now,
        updated_at=now,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)  # reload from DB so defaults/generated values are populated

    return TicketCreateResponse(ticket_id=ticket.ticket_id, created_at=ticket.created_at)


# ---------------------------------------------------------------------------
# 2. GET /api/tickets — List tickets (with optional filter/search)
# ---------------------------------------------------------------------------

@router.get("", response_model=list[TicketSummary])
def list_tickets(
    status: Optional[str] = Query(default=None, description="Filter by exact status (Open / In Progress / Closed)"),
    search: Optional[str] = Query(default=None, description="Partial match against ticket_id, customer_name, customer_email, description"),
    db: Session = Depends(get_db),
):
    """
    Return a list of tickets, optionally filtered by status and/or a search term.

    Search is case-insensitive and checks ticket_id, customer_name,
    customer_email, and description. Multiple filters are combined with AND.
    Results are ordered newest-first.
    """
    query = db.query(Ticket)

    # --- Status filter (exact match) ---
    if status:
        from app.schemas import VALID_STATUSES
        if status not in VALID_STATUSES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status '{status}'. Must be one of: {', '.join(sorted(VALID_STATUSES))}",
            )
        query = query.filter(Ticket.status == status)

    # --- Search filter (case-insensitive partial match across 4 columns) ---
    if search:
        term = f"%{search}%"  # SQL LIKE wildcard on both sides
        query = query.filter(
            or_(
                Ticket.ticket_id.ilike(term),
                Ticket.customer_name.ilike(term),
                Ticket.customer_email.ilike(term),
                Ticket.description.ilike(term),
            )
        )

    tickets = query.order_by(Ticket.created_at.desc()).all()
    return [TicketSummary.model_validate(t) for t in tickets]


# ---------------------------------------------------------------------------
# 3. GET /api/tickets/{ticket_id} — Full ticket detail + notes
# ---------------------------------------------------------------------------

@router.get("/{ticket_id}", response_model=TicketDetail)
def get_ticket(ticket_id: str, db: Session = Depends(get_db)):
    """
    Return the full details of a single ticket, including its notes.

    Returns 404 with a descriptive message if the ticket_id doesn't exist.
    """
    ticket = db.query(Ticket).filter(Ticket.ticket_id == ticket_id).first()
    if not ticket:
        raise HTTPException(
            status_code=404,
            detail=f"Ticket '{ticket_id}' not found.",
        )
    return TicketDetail.model_validate(ticket)


# ---------------------------------------------------------------------------
# 4. PUT /api/tickets/{ticket_id} — Update status and/or add a note
# ---------------------------------------------------------------------------

@router.put("/{ticket_id}", response_model=TicketUpdateResponse)
def update_ticket(
    ticket_id: str,
    payload: TicketUpdate,
    db: Session = Depends(get_db),
    _agent: str = Depends(verify_agent),   # 403 if no valid Bearer token
):
    """
    Update a ticket's status and/or append a new note.

    - If `status` is provided, the ticket's status is updated and updated_at is bumped.
    - If `notes` is provided, a new Note row is inserted linked to this ticket.
    - At least one of `status` or `notes` should be provided (but both is fine).
    - Returns 404 if the ticket doesn't exist, 400 if the status value is invalid
      (caught earlier by the Pydantic schema, but 400 is still returned).
    """
    ticket = db.query(Ticket).filter(Ticket.ticket_id == ticket_id).first()
    if not ticket:
        raise HTTPException(
            status_code=404,
            detail=f"Ticket '{ticket_id}' not found.",
        )

    now = _utcnow()
    changed = False

    if payload.status is not None:
        ticket.status = payload.status
        ticket.updated_at = now
        changed = True

    if payload.priority is not None:
        ticket.priority = payload.priority
        ticket.updated_at = now
        changed = True

    if payload.assigned_to is not None:
        ticket.assigned_to = payload.assigned_to
        ticket.updated_at = now
        changed = True

    if payload.notes is not None:
        new_note = Note(
            ticket_id=ticket_id,
            note_text=payload.notes,
            created_at=now,
        )
        db.add(new_note)
        # Also bump updated_at when a note is added — keeps the ticket "fresh"
        ticket.updated_at = now
        changed = True

    if not changed:
        # Nothing was provided — still a valid call, just a no-op
        pass

    db.commit()
    db.refresh(ticket)

    return TicketUpdateResponse(success=True, updated_at=ticket.updated_at)
