"""
stats.py — SQL aggregate analytics endpoint (`GET /api/stats`).
"""

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Ticket
from app.schemas import VALID_PRIORITIES, VALID_STATUSES, StatsResponse

router = APIRouter(prefix="/api", tags=["analytics"])


@router.get("/stats", response_model=StatsResponse)
def get_ticket_stats(db: Session = Depends(get_db)):
    """
    Compute ticket counts by status, counts by priority, and average resolution
    time (in hours) for closed tickets directly via SQL aggregate queries.
    """
    by_status = {s: 0 for s in sorted(VALID_STATUSES)}
    for status_val, count in (
        db.query(Ticket.status, func.count(Ticket.id)).group_by(Ticket.status).all()
    ):
        by_status[status_val] = int(count)

    by_priority = {p: 0 for p in ("Low", "Medium", "High") if p in VALID_PRIORITIES}
    for prio_val, count in (
        db.query(Ticket.priority, func.count(Ticket.id))
        .group_by(Ticket.priority)
        .all()
    ):
        by_priority[prio_val] = int(count)

    total_tickets = sum(by_status.values())

    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        duration_seconds_expr = func.extract(
            "epoch", Ticket.updated_at - Ticket.created_at
        )
    else:
        duration_seconds_expr = (
            func.julianday(Ticket.updated_at) - func.julianday(Ticket.created_at)
        ) * 86400.0

    avg_seconds = (
        db.query(func.avg(duration_seconds_expr))
        .filter(Ticket.status == "Closed", Ticket.updated_at >= Ticket.created_at)
        .scalar()
    )
    avg_resolution_hours = (
        round(float(avg_seconds) / 3600.0, 2) if avg_seconds is not None else None
    )

    return StatsResponse(
        total_tickets=total_tickets,
        by_status=by_status,
        by_priority=by_priority,
        avg_resolution_hours=avg_resolution_hours,
    )
