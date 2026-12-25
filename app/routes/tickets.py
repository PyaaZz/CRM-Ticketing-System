"""
tickets.py — Ticket CRUD, Pandas CSV/Excel bulk import, and CSV export endpoints.

Endpoints:
  POST   /api/tickets              — Create a single ticket (collision-safe ID)
  GET    /api/tickets              — List tickets (filter, search, sort, paginate + X-Total-Count)
  POST   /api/tickets/import       — Bulk import .csv / .xlsx via Pandas (agent-only)
  GET    /api/tickets/export       — Export tickets as CSV
  GET    /api/tickets/{ticket_id}  — Get full ticket detail + notes
  PUT    /api/tickets/{ticket_id}  — Update status/priority/assignee or add note (agent-only)
"""

import csv
import io
import re
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

import pandas as pd
from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    Security,
    UploadFile,
)
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, insert, or_, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Note, Ticket, format_ticket_id
from app.routes.auth import verify_access_token
from app.schemas import (
    VALID_PRIORITIES,
    VALID_STATUSES,
    ImportRowError,
    TicketCreate,
    TicketCreateResponse,
    TicketDetail,
    TicketImportReport,
    TicketSummary,
    TicketUpdate,
    TicketUpdateResponse,
)

router = APIRouter(prefix="/api/tickets", tags=["tickets"])

_bearer = HTTPBearer(auto_error=False)
_email_adapter = TypeAdapter(EmailStr)

BULK_INSERT_CHUNK_SIZE = 2000

COLUMN_ALIASES: dict[str, str] = {
    "customer_name": "customer_name",
    "name": "customer_name",
    "customer": "customer_name",
    "client_name": "customer_name",
    "full_name": "customer_name",
    "customer_email": "customer_email",
    "email": "customer_email",
    "client_email": "customer_email",
    "email_address": "customer_email",
    "subject": "subject",
    "title": "subject",
    "issue": "subject",
    "summary": "subject",
    "description": "description",
    "details": "description",
    "body": "description",
    "message": "description",
    "status": "status",
    "ticket_status": "status",
    "priority": "priority",
    "ticket_priority": "priority",
    "assigned_to": "assigned_to",
    "assignee": "assigned_to",
    "agent": "assigned_to",
}

REQUIRED_IMPORT_COLUMNS = {"customer_name", "customer_email", "subject", "description"}

STATUS_NORMALIZATION = {
    "open": "Open",
    "in progress": "In Progress",
    "in_progress": "In Progress",
    "in-progress": "In Progress",
    "closed": "Closed",
}

PRIORITY_NORMALIZATION = {
    "low": "Low",
    "medium": "Medium",
    "high": "High",
}

SORTABLE_COLUMNS = {
    "created_at": Ticket.created_at,
    "updated_at": Ticket.updated_at,
    "priority": Ticket.priority,
    "status": Ticket.status,
    "ticket_id": Ticket.ticket_id,
}


def verify_agent(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(_bearer),
) -> dict:
    """FastAPI dependency enforcing signed HMAC Bearer token authentication."""
    payload = (
        verify_access_token(credentials.credentials) if credentials is not None else None
    )
    if payload is None:
        raise HTTPException(
            status_code=403,
            detail="Agent authentication required. Please log in as an agent to perform this action.",
        )
    return payload


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_col_name(col: object) -> str:
    cleaned = re.sub(r"[\s\-]+", "_", str(col).strip().lower())
    return COLUMN_ALIASES.get(cleaned, cleaned)


def _apply_ticket_filters(
    query,
    status: Optional[str] = None,
    priority: Optional[str] = None,
    search: Optional[str] = None,
):
    if status:
        if status not in VALID_STATUSES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status '{status}'. Must be one of: {', '.join(sorted(VALID_STATUSES))}",
            )
        query = query.filter(Ticket.status == status)

    if priority:
        if priority not in VALID_PRIORITIES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid priority '{priority}'. Must be one of: {', '.join(sorted(VALID_PRIORITIES))}",
            )
        query = query.filter(Ticket.priority == priority)

    if search:
        term = f"%{search}%"
        query = query.filter(
            or_(
                Ticket.ticket_id.ilike(term),
                Ticket.customer_name.ilike(term),
                Ticket.customer_email.ilike(term),
                Ticket.subject.ilike(term),
                Ticket.description.ilike(term),
            )
        )
    return query


def bulk_insert_tickets(db: Session, rows: list[dict]) -> int:
    """
    Insert a batch of validated ticket dictionaries in a single transaction
    and assign collision-safe `TKT-XXXXXX` IDs derived from database primary keys.
    """
    if not rows:
        return 0

    now = _utcnow()
    batch_tag = uuid.uuid4().hex[:6]

    try:
        total_inserted = 0
        for chunk_start in range(0, len(rows), BULK_INSERT_CHUNK_SIZE):
            chunk = rows[chunk_start : chunk_start + BULK_INSERT_CHUNK_SIZE]
            insert_payloads = []
            for offset, row in enumerate(chunk):
                created_at = row.get("created_at") or now
                updated_at = row.get("updated_at") or created_at
                insert_payloads.append(
                    {
                        # Unique temporary placeholder within String(20); replaced below
                        # using the DB-allocated autoincrement primary key before commit.
                        "ticket_id": f"_{batch_tag}_{chunk_start + offset}",
                        "customer_name": row["customer_name"],
                        "customer_email": row["customer_email"],
                        "subject": row["subject"],
                        "description": row["description"],
                        "status": row.get("status", "Open"),
                        "priority": row.get("priority", "Low"),
                        "assigned_to": row.get("assigned_to"),
                        "created_at": created_at,
                        "updated_at": updated_at,
                    }
                )

            inserted_pks = (
                db.execute(insert(Ticket).returning(Ticket.id), insert_payloads)
                .scalars()
                .all()
            )
            update_payloads = [
                {"id": pk, "ticket_id": format_ticket_id(pk)} for pk in inserted_pks
            ]
            db.execute(update(Ticket), update_payloads)
            total_inserted += len(inserted_pks)

        db.commit()
        return total_inserted
    except Exception:
        db.rollback()
        raise


# ---------------------------------------------------------------------------
# 1. POST /api/tickets — Create a single ticket
# ---------------------------------------------------------------------------


@router.post("", response_model=TicketCreateResponse, status_code=201)
def create_ticket(payload: TicketCreate, db: Session = Depends(get_db)):
    """
    Create a new support ticket with a collision-safe ID derived from its primary key.
    """
    now = _utcnow()
    ticket = Ticket(
        ticket_id=f"_tmp_{uuid.uuid4().hex[:14]}",
        customer_name=payload.customer_name,
        customer_email=str(payload.customer_email),
        subject=payload.subject,
        description=payload.description,
        status="Open",
        priority=payload.priority,
        created_at=now,
        updated_at=now,
    )
    db.add(ticket)
    db.flush()  # Allocates unique autoincrement ticket.id atomically
    ticket.ticket_id = format_ticket_id(ticket.id)
    db.commit()
    db.refresh(ticket)

    return TicketCreateResponse(
        ticket_id=ticket.ticket_id, created_at=ticket.created_at
    )


# ---------------------------------------------------------------------------
# 2. GET /api/tickets — List tickets (filter, search, sort, paginate)
# ---------------------------------------------------------------------------


@router.get("", response_model=list[TicketSummary])
def list_tickets(
    response: Response,
    status: Optional[str] = Query(
        default=None, description="Filter by status: Open, In Progress, or Closed"
    ),
    priority: Optional[str] = Query(
        default=None, description="Filter by priority: Low, Medium, or High"
    ),
    search: Optional[str] = Query(
        default=None,
        description="Case-insensitive match on ticket_id, name, email, subject, description",
    ),
    limit: int = Query(
        default=50, ge=1, le=500, description="Maximum tickets to return (1–500)"
    ),
    offset: int = Query(default=0, ge=0, description="Number of tickets to skip"),
    sort_by: Literal["created_at", "updated_at", "priority", "status", "ticket_id"] = Query(
        default="created_at", description="Column to sort by"
    ),
    sort_order: Literal["asc", "desc"] = Query(
        default="desc", description="Sort direction (asc or desc)"
    ),
    db: Session = Depends(get_db),
):
    """
    List tickets with filtering, sorting, and limit/offset pagination.

    Sets the `X-Total-Count` response header with the total number of matching
    rows while keeping the response body a JSON array for frontend compatibility.
    """
    query = _apply_ticket_filters(
        db.query(Ticket), status=status, priority=priority, search=search
    )

    total_matching = query.order_by(None).count()
    response.headers["X-Total-Count"] = str(total_matching)

    sort_col = SORTABLE_COLUMNS[sort_by]
    order_clause = sort_col.asc() if sort_order == "asc" else sort_col.desc()

    tickets = (
        query.order_by(order_clause, Ticket.id.desc()).offset(offset).limit(limit).all()
    )
    return [TicketSummary.model_validate(t) for t in tickets]


# ---------------------------------------------------------------------------
# 3. POST /api/tickets/import — Pandas CSV / Excel bulk import (agent-only)
# ---------------------------------------------------------------------------


@router.post("/import", response_model=TicketImportReport)
async def import_tickets(
    file: UploadFile = File(..., description="CSV (.csv) or Excel (.xlsx) ticket file"),
    db: Session = Depends(get_db),
    _agent: dict = Depends(verify_agent),
):
    """
    Bulk-import client ticket records from a `.csv` or `.xlsx` upload using Pandas.

    Pipeline:
      1. Parse file into a DataFrame (`dtype=str`) and normalize column headers.
      2. Trim whitespace, validate required fields, email format, and status/priority enums.
      3. Deduplicate on `(lower(customer_email), lower(subject))` within the upload
         and against existing database records.
      4. Bulk-insert valid unique records in a single SQLAlchemy transaction.
    """
    filename = (file.filename or "").strip().lower()
    if not (filename.endswith(".csv") or filename.endswith(".xlsx")):
        raise HTTPException(
            status_code=400,
            detail="Unsupported file format. Please upload a .csv or .xlsx file.",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    try:
        buffer = io.BytesIO(raw_bytes)
        if filename.endswith(".csv"):
            df = pd.read_csv(buffer, dtype=str, keep_default_na=False)
        else:
            df = pd.read_excel(buffer, dtype=str, keep_default_na=False, engine="openpyxl")
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Failed to parse file: {exc}"
        ) from exc

    df.columns = [_normalize_col_name(c) for c in df.columns]
    # Drop duplicate normalized column names if present, keeping the first occurrence
    df = df.loc[:, ~df.columns.duplicated()]

    missing_cols = sorted(REQUIRED_IMPORT_COLUMNS - set(df.columns))
    if missing_cols:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required columns: {', '.join(missing_cols)}",
        )

    total_rows = len(df)
    if total_rows == 0:
        return TicketImportReport(
            total_rows=0, inserted=0, skipped=0, duplicates=0, errors=[]
        )

    # Trim string columns via vectorized Pandas string operations
    present_cols = [
        c
        for c in (
            "customer_name",
            "customer_email",
            "subject",
            "description",
            "status",
            "priority",
            "assigned_to",
        )
        if c in df.columns
    ]
    for col in present_cols:
        df[col] = df[col].astype(str).str.strip()

    # Load existing (lower(email), lower(subject)) keys for deduplication
    existing_pairs: set[tuple[str, str]] = {
        (email, subj)
        for email, subj in db.query(
            func.lower(Ticket.customer_email), func.lower(Ticket.subject)
        ).all()
    }
    seen_pairs = set(existing_pairs)

    valid_rows: list[dict] = []
    errors: list[ImportRowError] = []
    duplicates = 0

    has_status = "status" in df.columns
    has_priority = "priority" in df.columns
    has_assigned = "assigned_to" in df.columns

    for idx, record in enumerate(df.to_dict(orient="records")):
        row_num = idx + 2  # Header is row 1; first data row is row 2
        row_errors: list[str] = []

        name = record["customer_name"]
        raw_email = record["customer_email"]
        subject = record["subject"]
        description = record["description"]

        if not name:
            row_errors.append("customer_name is required")
        if not subject:
            row_errors.append("subject is required")
        if not description:
            row_errors.append("description is required")

        validated_email = ""
        if not raw_email:
            row_errors.append("customer_email is required")
        else:
            try:
                validated_email = str(_email_adapter.validate_python(raw_email))
            except ValidationError:
                row_errors.append(f"invalid email '{raw_email}'")

        raw_status = record["status"] if has_status and record["status"] else "Open"
        norm_status = STATUS_NORMALIZATION.get(raw_status.lower())
        if norm_status is None:
            row_errors.append(
                f"invalid status '{raw_status}' (expected Open, In Progress, or Closed)"
            )

        raw_priority = (
            record["priority"] if has_priority and record["priority"] else "Low"
        )
        norm_priority = PRIORITY_NORMALIZATION.get(raw_priority.lower())
        if norm_priority is None:
            row_errors.append(
                f"invalid priority '{raw_priority}' (expected Low, Medium, or High)"
            )

        assigned_to = (
            record["assigned_to"] or None
            if has_assigned
            else None
        )

        if row_errors:
            errors.append(ImportRowError(row=row_num, error="; ".join(row_errors)))
            continue

        dedupe_key = (validated_email.lower(), subject.lower())
        if dedupe_key in seen_pairs:
            duplicates += 1
            continue
        seen_pairs.add(dedupe_key)

        valid_rows.append(
            {
                "customer_name": name,
                "customer_email": validated_email,
                "subject": subject,
                "description": description,
                "status": norm_status,
                "priority": norm_priority,
                "assigned_to": assigned_to,
            }
        )

    inserted = bulk_insert_tickets(db, valid_rows)
    skipped = total_rows - inserted

    return TicketImportReport(
        total_rows=total_rows,
        inserted=inserted,
        skipped=skipped,
        duplicates=duplicates,
        errors=errors,
    )


# ---------------------------------------------------------------------------
# 4. GET /api/tickets/export — Export tickets as CSV
# ---------------------------------------------------------------------------


@router.get("/export")
def export_tickets(
    format: str = Query(default="csv", description="Export format (csv)"),
    status: Optional[str] = Query(default=None, description="Optional status filter"),
    priority: Optional[str] = Query(
        default=None, description="Optional priority filter"
    ),
    search: Optional[str] = Query(default=None, description="Optional search filter"),
    db: Session = Depends(get_db),
):
    """Export matching tickets as a downloadable CSV file."""
    if format.strip().lower() != "csv":
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported export format '{format}'. Only 'csv' is supported.",
        )

    query = _apply_ticket_filters(
        db.query(Ticket), status=status, priority=priority, search=search
    )
    tickets = query.order_by(Ticket.id.asc()).all()

    def _csv_stream():
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "ticket_id",
                "customer_name",
                "customer_email",
                "subject",
                "description",
                "status",
                "priority",
                "assigned_to",
                "created_at",
                "updated_at",
            ]
        )
        yield buf.getvalue()
        buf.seek(0)
        buf.truncate(0)

        for t in tickets:
            writer.writerow(
                [
                    t.ticket_id,
                    t.customer_name,
                    t.customer_email,
                    t.subject,
                    t.description,
                    t.status,
                    t.priority,
                    t.assigned_to or "",
                    t.created_at.isoformat() if t.created_at else "",
                    t.updated_at.isoformat() if t.updated_at else "",
                ]
            )
            if buf.tell() >= 32_768:
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate(0)

        remaining = buf.getvalue()
        if remaining:
            yield remaining

    return StreamingResponse(
        _csv_stream(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="tickets_export.csv"'},
    )


# ---------------------------------------------------------------------------
# 5. GET /api/tickets/{ticket_id} — Full ticket detail + notes
# ---------------------------------------------------------------------------


@router.get("/{ticket_id}", response_model=TicketDetail)
def get_ticket(ticket_id: str, db: Session = Depends(get_db)):
    """Return the full details of a single ticket, including its notes."""
    ticket = db.query(Ticket).filter(Ticket.ticket_id == ticket_id).first()
    if not ticket:
        raise HTTPException(
            status_code=404,
            detail=f"Ticket '{ticket_id}' not found.",
        )
    return TicketDetail.model_validate(ticket)


# ---------------------------------------------------------------------------
# 6. PUT /api/tickets/{ticket_id} — Update ticket and/or append note (agent-only)
# ---------------------------------------------------------------------------


@router.put("/{ticket_id}", response_model=TicketUpdateResponse)
def update_ticket(
    ticket_id: str,
    payload: TicketUpdate,
    db: Session = Depends(get_db),
    _agent: dict = Depends(verify_agent),
):
    """Update a ticket's status, priority, assignee, and/or append an internal note."""
    ticket = db.query(Ticket).filter(Ticket.ticket_id == ticket_id).first()
    if not ticket:
        raise HTTPException(
            status_code=404,
            detail=f"Ticket '{ticket_id}' not found.",
        )

    now = _utcnow()

    if payload.status is not None:
        ticket.status = payload.status
        ticket.updated_at = now

    if payload.priority is not None:
        ticket.priority = payload.priority
        ticket.updated_at = now

    if payload.assigned_to is not None:
        ticket.assigned_to = payload.assigned_to or None
        ticket.updated_at = now

    if payload.notes is not None:
        new_note = Note(
            ticket_id=ticket_id,
            note_text=payload.notes,
            created_at=now,
        )
        db.add(new_note)
        ticket.updated_at = now

    db.commit()
    db.refresh(ticket)

    return TicketUpdateResponse(success=True, updated_at=ticket.updated_at)
