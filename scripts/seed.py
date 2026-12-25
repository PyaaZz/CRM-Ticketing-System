"""
scripts/seed.py — Generate N synthetic support tickets via SQLAlchemy bulk insert.

Usage:
    python scripts/seed.py                  # seeds 10,000 tickets
    python scripts/seed.py --count 5000     # seeds 5,000 tickets
    python scripts/seed.py --reset          # clears existing rows before seeding
"""

import argparse
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.database import SessionLocal, create_tables  # noqa: E402
from app.models import Note, Ticket  # noqa: E402
from app.routes.tickets import bulk_insert_tickets  # noqa: E402

FIRST_NAMES = [
    "Aarav",
    "Priya",
    "Liam",
    "Elena",
    "Marcus",
    "Sofia",
    "Daniel",
    "Neha",
    "Noah",
    "Chloe",
    "Rohan",
    "Hannah",
    "Lucas",
    "Ananya",
    "Ethan",
    "Maya",
    "Oliver",
    "Zara",
    " Mateo",
    "Kavya",
]

LAST_NAMES = [
    "Sharma",
    "Nair",
    "Brooks",
    "Rostova",
    "Chen",
    "Morales",
    "Patel",
    "Kulkarni",
    "Lindqvist",
    "Bennett",
    "Mehta",
    "Kim",
    "Silva",
    "garcia",
    "O'Connor",
    "Verma",
    "hughes",
    "Iyer",
    "Foster",
    "Das",
]

DOMAINS = [
    "acme.io",
    "cloudpeak.dev",
    "northwind.co",
    "veloxlabs.ai",
    "finbridge.com",
    "brightleaf.org",
    "zenithdata.in",
    "kinetixpay.com",
    "lumenhealth.org",
    "nordicops.se",
]

SUBJECT_TEMPLATES = [
    "SSO login redirect loop on {area}",
    "Billing invoice discrepancy for {area}",
    "Webhook delivery timeout on {area}",
    "API rate limit 429 error during {area}",
    "CSV export formatting issue in {area}",
    "Permission denied accessing {area}",
    "Two-factor authentication failure on {area}",
    "Slow query response when loading {area}",
    "Seat subscription adjustment for {area}",
    "Audit log sync delay in {area}",
]

AREAS = [
    "workspace settings",
    "monthly billing portal",
    "production API gateway",
    "team onboarding flow",
    "analytics dashboard",
    "SAML identity provider",
    "batch import pipeline",
    "customer notification service",
    "sandbox environment",
    "enterprise account",
]

STATUS_WEIGHTS = [("Open", 0.45), ("In Progress", 0.25), ("Closed", 0.30)]
PRIORITY_WEIGHTS = [("Low", 0.45), ("Medium", 0.35), ("High", 0.20)]
ASSIGNEES = [None, "Alice", "Bob", "Charlie"]


def _weighted_choice(rng: random.Random, items: list[tuple[str, float]]) -> str:
    labels = [item[0] for item in items]
    weights = [item[1] for item in items]
    return rng.choices(labels, weights=weights, k=1)[0]


def generate_ticket_rows(count: int, seed: int = 42) -> list[dict]:
    """Generate `count` realistic ticket dicts with unique (email, subject) pairs."""
    rng = random.Random(seed)
    now = datetime.now(timezone.utc)
    rows: list[dict] = []

    for i in range(1, count + 1):
        first = rng.choice(FIRST_NAMES).strip()
        last = rng.choice(LAST_NAMES).strip().title()
        domain = rng.choice(DOMAINS)
        customer_name = f"{first} {last}"
        customer_email = f"{first.lower()}.{last.lower().replace(chr(39), '')}{i}@{domain}"

        area = rng.choice(AREAS)
        template = rng.choice(SUBJECT_TEMPLATES)
        subject = f"{template.format(area=area)} (#{i})"
        description = (
            f"Customer {customer_name} reported an issue regarding {area}. "
            f"Reference trace ID: req-{seed}-{i:06d}. Expected normal operation."
        )

        status = _weighted_choice(rng, STATUS_WEIGHTS)
        priority = _weighted_choice(rng, PRIORITY_WEIGHTS)
        assigned_to = rng.choice(ASSIGNEES) if status != "Open" else rng.choice([None, None, "Alice", "Bob"])

        created_at = now - timedelta(
            days=rng.uniform(1, 90),
            hours=rng.uniform(0, 23),
            minutes=rng.uniform(0, 59),
        )
        if status == "Closed":
            # Resolution times between 0.5h and 48h
            updated_at = created_at + timedelta(hours=rng.uniform(0.5, 48.0))
        elif status == "In Progress":
            updated_at = created_at + timedelta(hours=rng.uniform(0.2, 12.0))
        else:
            updated_at = created_at

        rows.append(
            {
                "customer_name": customer_name,
                "customer_email": customer_email,
                "subject": subject,
                "description": description,
                "status": status,
                "priority": priority,
                "assigned_to": assigned_to,
                "created_at": created_at,
                "updated_at": updated_at,
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed synthetic customer support tickets into the configured database."
    )
    parser.add_argument(
        "-n",
        "--count",
        type=int,
        default=10_000,
        help="Number of tickets to insert (default: 10000)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for deterministic generation (default: 42)",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete existing notes and tickets before seeding",
    )
    args = parser.parse_args()

    create_tables()
    rows = generate_ticket_rows(args.count, seed=args.seed)

    with SessionLocal() as db:
        if args.reset:
            db.query(Note).delete()
            db.query(Ticket).delete()
            db.commit()

        t0 = time.perf_counter()
        inserted = bulk_insert_tickets(db, rows)
        elapsed = time.perf_counter() - t0

    rate = inserted / elapsed if elapsed > 0 else 0.0
    print(
        f"Seeded {inserted:,} tickets in {elapsed:.3f}s ({rate:,.0f} rows/sec)."
    )


if __name__ == "__main__":
    main()
