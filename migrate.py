"""
migrate.py — Idempotent schema migration utility for SQLite and PostgreSQL.

Ensures all ORM tables, columns added in later versions (`priority`, `assigned_to`),
and lookup/filter indexes exist on the configured `DATABASE_URL`.
"""

from sqlalchemy import inspect, text

from app.database import create_tables, engine


def run_migrations(target_engine=None) -> list[str]:
    """Apply missing columns and indexes idempotently. Returns applied step names."""
    eng = target_engine or engine
    applied: list[str] = []

    create_tables(eng)
    inspector = inspect(eng)

    if "tickets" not in inspector.get_table_names():
        return applied

    existing_cols = {col["name"] for col in inspector.get_columns("tickets")}

    with eng.begin() as conn:
        if "priority" not in existing_cols:
            conn.execute(
                text(
                    "ALTER TABLE tickets ADD COLUMN priority VARCHAR(20) NOT NULL DEFAULT 'Low'"
                )
            )
            applied.append("added_column:tickets.priority")

        if "assigned_to" not in existing_cols:
            conn.execute(
                text("ALTER TABLE tickets ADD COLUMN assigned_to VARCHAR(255)")
            )
            applied.append("added_column:tickets.assigned_to")

        index_statements = {
            "ix_tickets_customer_email": (
                "CREATE INDEX IF NOT EXISTS ix_tickets_customer_email ON tickets (customer_email)"
            ),
            "ix_tickets_status": (
                "CREATE INDEX IF NOT EXISTS ix_tickets_status ON tickets (status)"
            ),
            "ix_tickets_created_at": (
                "CREATE INDEX IF NOT EXISTS ix_tickets_created_at ON tickets (created_at)"
            ),
            "ix_tickets_status_created_at": (
                "CREATE INDEX IF NOT EXISTS ix_tickets_status_created_at ON tickets (status, created_at)"
            ),
        }
        existing_indexes = {idx["name"] for idx in inspector.get_indexes("tickets")}
        for idx_name, ddl in index_statements.items():
            if idx_name not in existing_indexes:
                conn.execute(text(ddl))
                applied.append(f"created_index:{idx_name}")

    return applied


def main() -> None:
    steps = run_migrations()
    if steps:
        print(f"Applied {len(steps)} migration step(s): {', '.join(steps)}")
    else:
        print("Database schema and indexes are already up to date.")


if __name__ == "__main__":
    main()
