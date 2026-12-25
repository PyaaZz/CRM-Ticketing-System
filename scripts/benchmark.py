"""
scripts/benchmark.py — End-to-end API benchmark using FastAPI TestClient + temp SQLite DB.

Measures:
  1. 10,000-row CSV upload through `POST /api/tickets/import` (Pandas parsing,
     header normalization, validation, deduplication, and single-transaction bulk insert).
  2. p50 / p95 / mean latency across 100 iterations of filtered, searched, and sorted
     `GET /api/tickets` queries plus `GET /api/stats` SQL aggregations on 10,000 records.
"""

import csv
import io
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.routes.auth import hash_password  # noqa: E402
from scripts.seed import generate_ticket_rows  # noqa: E402


def percentile(sorted_values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile (0..100) from a sorted list."""
    if not sorted_values:
        return 0.0
    k = (len(sorted_values) - 1) * (pct / 100.0)
    low = int(k)
    high = min(low + 1, len(sorted_values) - 1)
    weight = k - low
    return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight


def build_csv_bytes(row_count: int) -> bytes:
    """Serialize `row_count` synthetic ticket records into an in-memory CSV payload."""
    rows = generate_ticket_rows(row_count, seed=99)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "customer_name",
            "customer_email",
            "subject",
            "description",
            "status",
            "priority",
            "assigned_to",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r["customer_name"],
                r["customer_email"],
                r["subject"],
                r["description"],
                r["status"],
                r["priority"],
                r["assigned_to"] or "",
            ]
        )
    return buf.getvalue().encode("utf-8")


def run_benchmark(row_count: int = 10_000, iterations: int = 100) -> None:
    os.environ["SECRET_KEY"] = "benchmark-hmac-secret-key-2026"
    os.environ["AGENT_PASSWORD_HASH"] = hash_password("bench-pass-123")

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "benchmark.db"
        bench_engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=bench_engine)
        BenchSession = sessionmaker(
            autocommit=False, autoflush=False, bind=bench_engine
        )

        def _override_get_db():
            db = BenchSession()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_get_db
        try:
            csv_bytes = build_csv_bytes(row_count)
            csv_size_kb = len(csv_bytes) / 1024.0

            with TestClient(app) as client:
                login_res = client.post(
                    "/api/auth/login", json={"password": "bench-pass-123"}
                )
                assert login_res.status_code == 200, login_res.text
                token = login_res.json()["token"]
                headers = {"Authorization": f"Bearer {token}"}

                # 1. Benchmark 10k-row CSV upload & bulk insert
                t0 = time.perf_counter()
                import_res = client.post(
                    "/api/tickets/import",
                    headers=headers,
                    files={"file": ("tickets_10k.csv", csv_bytes, "text/csv")},
                )
                import_elapsed = time.perf_counter() - t0
                assert import_res.status_code == 200, import_res.text
                report = import_res.json()
                assert report["inserted"] == row_count, report

                # Warmup queries
                for _ in range(5):
                    client.get("/api/tickets?status=Open&limit=50&offset=0")
                    client.get("/api/stats")

                # 2. Benchmark query endpoints against the 10k-row SQLite DB
                workloads = [
                    (
                        "Filtered list (status=Open, limit=50)",
                        "/api/tickets?status=Open&limit=50&offset=0",
                    ),
                    (
                        "Paginated sort (status=Closed, offset=200)",
                        "/api/tickets?status=Closed&sort_by=created_at&sort_order=desc&limit=50&offset=200",
                    ),
                    (
                        "Filtered + keyword search (status=Open, search=billing)",
                        "/api/tickets?status=Open&search=billing&limit=50&offset=0",
                    ),
                    (
                        "SQL aggregate analytics (GET /api/stats)",
                        "/api/stats",
                    ),
                ]

                print("=" * 72)
                print("CRM Ticketing System — FastAPI + SQLAlchemy + Pandas Benchmark")
                print("=" * 72)
                print(
                    f"CSV Payload      : {row_count:,} rows ({csv_size_kb:,.1f} KB)"
                )
                print(
                    f"Bulk Import Time : {import_elapsed:.3f} s "
                    f"({row_count / import_elapsed:,.0f} rows/sec)"
                )
                print("-" * 72)
                print(f"{'Endpoint Workload (' + str(iterations) + ' runs)':<46} {'p50':>8} {'p95':>8} {'Mean':>8}")
                print("-" * 72)

                for label, url in workloads:
                    timings_ms: list[float] = []
                    for _ in range(iterations):
                        q0 = time.perf_counter()
                        res = client.get(url)
                        timings_ms.append((time.perf_counter() - q0) * 1000.0)
                        assert res.status_code == 200
                    timings_ms.sort()
                    p50 = percentile(timings_ms, 50)
                    p95 = percentile(timings_ms, 95)
                    mean = statistics.fmean(timings_ms)
                    print(
                        f"{label:<46} {p50:>6.2f}ms {p95:>6.2f}ms {mean:>6.2f}ms"
                    )
                print("=" * 72)
        finally:
            app.dependency_overrides.clear()
            bench_engine.dispose()


if __name__ == "__main__":
    run_benchmark()
