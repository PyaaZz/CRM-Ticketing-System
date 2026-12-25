"""
test_api.py — End-to-end API, validation, auth, ETL import/export, and SQL stats tests.
"""

import csv
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.database import normalize_database_url
from app.models import Ticket
from app.routes.auth import create_access_token
from migrate import run_migrations


def _create_sample_ticket(
    client: TestClient,
    name: str = "Jane Smith",
    email: str = "jane@example.com",
    subject: str = "Cannot log in",
    description: str = "Getting an invalid session error on login.",
    priority: str = "Medium",
) -> dict:
    res = client.post(
        "/api/tickets",
        json={
            "customer_name": name,
            "customer_email": email,
            "subject": subject,
            "description": description,
            "priority": priority,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


# ---------------------------------------------------------------------------
# 1. Create, Collision-Safe Ticket IDs, & Detail
# ---------------------------------------------------------------------------


def test_create_and_get_ticket_detail(client: TestClient):
    created = _create_sample_ticket(client)
    assert created["ticket_id"] == "TKT-000001"
    assert "created_at" in created

    detail_res = client.get(f"/api/tickets/{created['ticket_id']}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["customer_name"] == "Jane Smith"
    assert detail["customer_email"] == "jane@example.com"
    assert detail["status"] == "Open"
    assert detail["priority"] == "Medium"
    assert detail["notes"] == []


def test_ticket_id_collision_safe_after_delete(
    client: TestClient, db_session_factory
):
    first = _create_sample_ticket(client, email="a@example.com", subject="First")
    second = _create_sample_ticket(client, email="b@example.com", subject="Second")
    assert first["ticket_id"] == "TKT-000001"
    assert second["ticket_id"] == "TKT-000002"

    # Delete the latest row directly to verify IDs never collide with TKT-000002
    with db_session_factory() as db:
        row = db.query(Ticket).filter(Ticket.ticket_id == "TKT-000002").first()
        db.delete(row)
        db.commit()

    third = _create_sample_ticket(client, email="c@example.com", subject="Third")
    assert third["ticket_id"] == "TKT-000003"


def test_get_unknown_ticket_returns_404(client: TestClient):
    res = client.get("/api/tickets/TKT-999999")
    assert res.status_code == 404


# ---------------------------------------------------------------------------
# 2. Request Validation (422)
# ---------------------------------------------------------------------------


def test_create_ticket_validation_422(client: TestClient):
    # Invalid email format
    bad_email = client.post(
        "/api/tickets",
        json={
            "customer_name": "Jane",
            "customer_email": "not-an-email",
            "subject": "Help",
            "description": "Details",
        },
    )
    assert bad_email.status_code == 422

    # Blank required field (whitespace only)
    blank_subject = client.post(
        "/api/tickets",
        json={
            "customer_name": "Jane",
            "customer_email": "jane@example.com",
            "subject": "   ",
            "description": "Details",
        },
    )
    assert blank_subject.status_code == 422

    # Invalid priority enum
    bad_priority = client.post(
        "/api/tickets",
        json={
            "customer_name": "Jane",
            "customer_email": "jane@example.com",
            "subject": "Help",
            "description": "Details",
            "priority": "Urgent",
        },
    )
    assert bad_priority.status_code == 422


# ---------------------------------------------------------------------------
# 3. List Filtering, Search, Sorting, & Pagination (X-Total-Count)
# ---------------------------------------------------------------------------


def test_list_filter_search_sort_and_pagination(
    client: TestClient, agent_headers: dict[str, str]
):
    t1 = _create_sample_ticket(
        client,
        name="Alice Carter",
        email="alice@acme.io",
        subject="Invoice billing question",
        description="Need itemized receipt",
        priority="Low",
    )
    t2 = _create_sample_ticket(
        client,
        name="Bob Singh",
        email="bob@cloud.dev",
        subject="API webhook timeout",
        description="Billing webhook retries fail",
        priority="High",
    )
    t3 = _create_sample_ticket(
        client,
        name="Clara Diaz",
        email="clara@studio.co",
        subject="SSO login error",
        description="SAML assertion rejected",
        priority="Medium",
    )

    # Close t2 so we can test status filtering
    upd = client.put(
        f"/api/tickets/{t2['ticket_id']}",
        headers=agent_headers,
        json={"status": "Closed"},
    )
    assert upd.status_code == 200

    # Pagination: limit=2, offset=0 -> returns 2 items, X-Total-Count == 3
    page1 = client.get("/api/tickets?limit=2&offset=0&sort_by=ticket_id&sort_order=asc")
    assert page1.status_code == 200
    assert page1.headers["X-Total-Count"] == "3"
    assert [r["ticket_id"] for r in page1.json()] == [t1["ticket_id"], t2["ticket_id"]]

    # Page 2: limit=2, offset=2 -> returns remaining 1 item, X-Total-Count == 3
    page2 = client.get("/api/tickets?limit=2&offset=2&sort_by=ticket_id&sort_order=asc")
    assert page2.status_code == 200
    assert page2.headers["X-Total-Count"] == "3"
    assert [r["ticket_id"] for r in page2.json()] == [t3["ticket_id"]]

    # Status filter
    closed_res = client.get("/api/tickets?status=Closed")
    assert closed_res.status_code == 200
    assert closed_res.headers["X-Total-Count"] == "1"
    assert closed_res.json()[0]["ticket_id"] == t2["ticket_id"]

    # Invalid status filter -> 400
    bad_status = client.get("/api/tickets?status=Archived")
    assert bad_status.status_code == 400

    # Case-insensitive search across subject/description
    search_res = client.get("/api/tickets?search=BILLING")
    assert search_res.status_code == 200
    assert search_res.headers["X-Total-Count"] == "2"

    # Pagination limit cap > 500 -> 422
    over_limit = client.get("/api/tickets?limit=1000")
    assert over_limit.status_code == 422


# ---------------------------------------------------------------------------
# 4. Stateless HMAC Auth & Protected Update Endpoint (403)
# ---------------------------------------------------------------------------


def test_update_requires_auth_and_rejects_bad_or_expired_tokens(
    client: TestClient, agent_headers: dict[str, str]
):
    created = _create_sample_ticket(client)
    tid = created["ticket_id"]

    # Missing token -> 403
    no_auth = client.put(f"/api/tickets/{tid}", json={"status": "In Progress"})
    assert no_auth.status_code == 403

    # Tampered HMAC signature -> 403
    tampered = client.put(
        f"/api/tickets/{tid}",
        headers={"Authorization": f"{agent_headers['Authorization']}tampered"},
        json={"status": "In Progress"},
    )
    assert tampered.status_code == 403

    # Expired token -> 403
    expired_tok = create_access_token(ttl_seconds=-10)
    expired_res = client.put(
        f"/api/tickets/{tid}",
        headers={"Authorization": f"Bearer {expired_tok}"},
        json={"status": "In Progress"},
    )
    assert expired_res.status_code == 403

    # Wrong login password -> 401
    wrong_pw = client.post("/api/auth/login", json={"password": "wrong-password"})
    assert wrong_pw.status_code == 401

    # Authenticated update + internal note -> 200
    ok_res = client.put(
        f"/api/tickets/{tid}",
        headers=agent_headers,
        json={
            "status": "In Progress",
            "priority": "High",
            "assigned_to": "Alice",
            "notes": "Investigating SAML logs.",
        },
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["success"] is True

    detail = client.get(f"/api/tickets/{tid}").json()
    assert detail["status"] == "In Progress"
    assert detail["priority"] == "High"
    assert detail["assigned_to"] == "Alice"
    assert len(detail["notes"]) == 1
    assert detail["notes"][0]["note_text"] == "Investigating SAML logs."

    # Logout invalidates token
    token = agent_headers["Authorization"].split(" ", 1)[1]
    client.post("/api/auth/logout", json={"token": token})
    after_logout = client.put(
        f"/api/tickets/{tid}",
        headers=agent_headers,
        json={"status": "Closed"},
    )
    assert after_logout.status_code == 403


# ---------------------------------------------------------------------------
# 5. Bulk Import (.csv & .xlsx) Happy Path, Bad Rows, Deduplication, & Auth
# ---------------------------------------------------------------------------


def test_import_csv_happy_path_and_sample_file(
    client: TestClient, agent_headers: dict[str, str]
):
    # Unauthenticated import must fail with 403
    unauth = client.post(
        "/api/tickets/import",
        files={"file": ("tickets.csv", b"name,email,subject,description\n", "text/csv")},
    )
    assert unauth.status_code == 403

    sample_path = (
        Path(__file__).resolve().parent.parent / "samples" / "sample_tickets.csv"
    )
    csv_bytes = sample_path.read_bytes()

    res = client.post(
        "/api/tickets/import",
        headers=agent_headers,
        files={"file": ("sample_tickets.csv", csv_bytes, "text/csv")},
    )
    assert res.status_code == 200, res.text
    report = res.json()
    assert report["total_rows"] == 12
    assert report["inserted"] == 12
    assert report["skipped"] == 0
    assert report["duplicates"] == 0
    assert report["errors"] == []

    # Re-importing the exact same CSV deduplicates all 12 rows cleanly
    reimport = client.post(
        "/api/tickets/import",
        headers=agent_headers,
        files={"file": ("sample_tickets.csv", csv_bytes, "text/csv")},
    )
    assert reimport.status_code == 200
    rep2 = reimport.json()
    assert rep2["total_rows"] == 12
    assert rep2["inserted"] == 0
    assert rep2["skipped"] == 12
    assert rep2["duplicates"] == 12


def test_import_csv_with_bad_rows_and_xlsx_support(
    client: TestClient, agent_headers: dict[str, str]
):
    # Uses column aliases ("Client Name", "Email Address", "Issue", "Details")
    csv_content = (
        "Client Name,Email Address,Issue,Details,Status,Priority\n"
        "  Maya Lin , maya@acme.io , API 500 error , Stack trace attached , open , high \n"
        "Maya Duplicate, MAYA@acme.io , api 500 error , Duplicate email+subject , Open , Low\n"
        ", bad@acme.io , Missing name , Body text , Open , Low\n"
        "Sam Roy, invalid-email , Bad email row , Body text , Open , Low\n"
        "Leo Wu, leo@acme.io , Bad status row , Body text , PendingReview , Urgent\n"
        "Nina Patel, nina@acme.io , Valid second row , Works fine , in_progress , medium\n"
    ).encode("utf-8")

    res = client.post(
        "/api/tickets/import",
        headers=agent_headers,
        files={"file": ("mixed.csv", csv_content, "text/csv")},
    )
    assert res.status_code == 200, res.text
    report = res.json()
    assert report["total_rows"] == 6
    assert report["inserted"] == 2
    assert report["duplicates"] == 1
    assert report["skipped"] == 4
    assert len(report["errors"]) == 3
    assert [err["row"] for err in report["errors"]] == [4, 5, 6]

    # Also test Excel (.xlsx) upload via Pandas + openpyxl
    df = pd.DataFrame(
        [
            {
                "customer_name": "Excel Client",
                "customer_email": "excel@client.org",
                "subject": "XLSX import verification",
                "description": "Imported from an Excel workbook.",
                "status": "Closed",
                "priority": "High",
            }
        ]
    )
    xlsx_buf = io.BytesIO()
    df.to_excel(xlsx_buf, index=False, engine="openpyxl")
    xlsx_res = client.post(
        "/api/tickets/import",
        headers=agent_headers,
        files={
            "file": (
                "batch.xlsx",
                xlsx_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert xlsx_res.status_code == 200
    assert xlsx_res.json()["inserted"] == 1


# ---------------------------------------------------------------------------
# 6. Export CSV & SQL Aggregate Stats
# ---------------------------------------------------------------------------


def test_export_csv(client: TestClient):
    _create_sample_ticket(
        client, name="Export User 1", email="exp1@example.com", subject="Subj 1"
    )
    _create_sample_ticket(
        client, name="Export User 2", email="exp2@example.com", subject="Subj 2"
    )

    res = client.get("/api/tickets/export?format=csv")
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]

    reader = list(csv.DictReader(io.StringIO(res.text)))
    assert len(reader) == 2
    assert reader[0]["ticket_id"] == "TKT-000001"
    assert reader[1]["customer_email"] == "exp2@example.com"

    bad_fmt = client.get("/api/tickets/export?format=xml")
    assert bad_fmt.status_code == 400


def test_stats_sql_aggregates(client: TestClient, db_session_factory):
    # Empty DB stats
    empty_stats = client.get("/api/stats").json()
    assert empty_stats["total_tickets"] == 0
    assert empty_stats["avg_resolution_hours"] is None

    base = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    with db_session_factory() as db:
        db.add_all(
            [
                Ticket(
                    ticket_id="TKT-000001",
                    customer_name="U1",
                    customer_email="u1@example.com",
                    subject="S1",
                    description="D1",
                    status="Open",
                    priority="Low",
                    created_at=base,
                    updated_at=base,
                ),
                Ticket(
                    ticket_id="TKT-000002",
                    customer_name="U2",
                    customer_email="u2@example.com",
                    subject="S2",
                    description="D2",
                    status="Closed",
                    priority="High",
                    created_at=base,
                    updated_at=base + timedelta(hours=4),
                ),
                Ticket(
                    ticket_id="TKT-000003",
                    customer_name="U3",
                    customer_email="u3@example.com",
                    subject="S3",
                    description="D3",
                    status="Closed",
                    priority="High",
                    created_at=base,
                    updated_at=base + timedelta(hours=8),
                ),
            ]
        )
        db.commit()

    stats_res = client.get("/api/stats")
    assert stats_res.status_code == 200
    stats = stats_res.json()
    assert stats["total_tickets"] == 3
    assert stats["by_status"] == {"Closed": 2, "In Progress": 0, "Open": 1}
    assert stats["by_priority"] == {"Low": 1, "Medium": 0, "High": 2}
    assert stats["avg_resolution_hours"] == 6.0


# ---------------------------------------------------------------------------
# 7. Database URL Normalization & Idempotent Migration Script
# ---------------------------------------------------------------------------


def test_postgres_url_normalization_and_migrate_idempotency(tmp_path: Path):
    assert (
        normalize_database_url("postgres://user:pw@db.internal:5432/crm")
        == "postgresql+psycopg://user:pw@db.internal:5432/crm"
    )
    assert (
        normalize_database_url("postgresql://user:pw@db.internal:5432/crm")
        == "postgresql+psycopg://user:pw@db.internal:5432/crm"
    )

    mig_db = tmp_path / "mig.db"
    mig_engine = create_engine(f"sqlite:///{mig_db}")
    try:
        # Running twice should succeed cleanly and return no extra changes on run 2
        run_migrations(mig_engine)
        second_steps = run_migrations(mig_engine)
        assert second_steps == []
    finally:
        mig_engine.dispose()
