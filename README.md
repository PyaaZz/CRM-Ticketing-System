# Customer Support Ticketing CRM

A RESTful customer support ticketing backend and lightweight dashboard built with **FastAPI**, **SQLAlchemy 2.0**, **Pydantic v2**, and **Pandas**. Designed to handle single-ticket workflows alongside bulk CSV/Excel data ingestion, SQL aggregate analytics, and indexed pagination across 10,000+ client ticket records.

---

## Features

- **RESTful Ticket Lifecycle & Strict Validation:** Create, filter, search, sort, paginate, inspect, and update customer support tickets with internal agent notes, validated via Pydantic v2 schemas (`EmailStr`, status/priority enums, non-blank field validators).
- **Collision-Safe Ticket IDs:** Human-readable IDs (`TKT-000001`, `TKT-000002`, ...) derived atomically from database autoincrement primary keys (`AUTOINCREMENT` on SQLite / `IDENTITY` on PostgreSQL) with a `UNIQUE` index—preventing collisions under concurrent writes or after row deletions.
- **Pandas CSV/Excel Bulk ETL (`POST /api/tickets/import`):** Accepts `.csv` and `.xlsx` uploads, normalizes column headers and common aliases, trims strings, validates email format and enum values per row, deduplicates on `(lower(customer_email), lower(subject))` within the upload and against existing DB rows, and bulk-inserts valid records in a single SQLAlchemy transaction with a structured row-level error report.
- **Streaming CSV Export & SQL Analytics:** `GET /api/tickets/export?format=csv` streams filtered ticket exports; `GET /api/stats` computes status/priority distributions and average resolution hours directly via SQL `GROUP BY` and `AVG` aggregates.
- **Indexed Pagination & Sorting:** `GET /api/tickets` supports `limit`/`offset` pagination (capped at 500), multi-column sorting (`created_at`, `updated_at`, `priority`, `status`, `ticket_id`), and returns `X-Total-Count` in response headers so clients can paginate without breaking array responses.
- **Stateless HMAC Authentication:** Protected agent endpoints (`PUT /api/tickets/{id}`, `POST /api/tickets/import`) verify HMAC-SHA256 signed bearer tokens (`SECRET_KEY`, `exp` claim) and PBKDF2-HMAC-SHA256 password hashes (`AGENT_PASSWORD_HASH`) using constant-time `hmac.compare_digest`.
- **SQLite & PostgreSQL Ready:** Works out-of-the-box on local SQLite and automatically normalizes `postgres://` / `postgresql://` URLs to `postgresql+psycopg://` (`psycopg` v3) with `pool_pre_ping` for cloud PostgreSQL deployments.

---

## Tech Stack

| Layer | Technology |
|---|---|
| API Framework | Python 3.11+ / FastAPI 0.115 / Uvicorn |
| ORM & Database | SQLAlchemy 2.0 (SQLite default, PostgreSQL via `psycopg[binary]` v3) |
| Data Ingestion | Pandas 2.2 + OpenPyXL (`.csv` & `.xlsx` ETL) |
| Validation & Auth | Pydantic v2 (`EmailStr`), stdlib `hmac` / `hashlib` (HMAC-SHA256 + PBKDF2) |
| Frontend | Static HTML + Tailwind CSS + Vanilla JS + Chart.js |
| Quality & Ops | Pytest + FastAPI `TestClient`, Ruff, Docker, GitHub Actions CI, Railway |

---

## Architecture & Project Structure

```text
CRM-Ticketing-System/
├── app/
│   ├── main.py              # FastAPI app, lifespan table init, static mount, health check
│   ├── database.py          # SQLAlchemy engine, postgres:// URL normalization, get_db session
│   ├── models.py            # Ticket & Note ORM models, composite/single-column indexes
│   ├── schemas.py           # Pydantic v2 request/response schemas & import/stats models
│   └── routes/
│       ├── auth.py          # PBKDF2 password verification & stateless HMAC-SHA256 tokens
│       ├── tickets.py       # Ticket CRUD, pagination/sorting, Pandas import, CSV export
│       └── stats.py         # SQL GROUP BY / AVG analytics endpoint (/api/stats)
├── samples/
│   └── sample_tickets.csv   # Sample 12-row CSV for testing bulk import
├── scripts/
│   ├── seed.py              # Bulk synthetic data generator (default: 10,000 tickets)
│   └── benchmark.py         # End-to-end 10k-row CSV import & query latency benchmark
├── static/                  # Vanilla JS + Tailwind dashboard (marked linguist-vendored)
│   ├── index.html           # Stats cards, status chart, search/filter/sort, pagination, CSV export
│   ├── new-ticket.html      # Public ticket submission form
│   └── ticket.html          # Ticket detail view, agent login modal, status/priority/notes controls
├── tests/
│   ├── conftest.py          # Temporary SQLite DB & authenticated TestClient fixtures
│   └── test_api.py          # End-to-end CRUD, 422 validation, 403 auth, CSV/XLSX ETL, stats tests
├── .github/workflows/ci.yml # Automated Ruff lint + Pytest pipeline
├── Dockerfile               # Production Python 3.12-slim container image
├── migrate.py               # Idempotent schema & index migration utility
├── Procfile                 # Process start command for Railway / PaaS
├── railway.json             # Railway deployment configuration
└── requirements.txt
```

---

## API Reference

Interactive OpenAPI documentation is served automatically at `/docs` when running locally.

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `POST` | `/api/tickets` | Public | Create a new support ticket (`201 Created`, returns `TKT-XXXXXX`) |
| `GET` | `/api/tickets` | Public | List tickets (`status`, `priority`, `search`, `limit`, `offset`, `sort_by`, `sort_order`; sets `X-Total-Count`) |
| `GET` | `/api/tickets/{ticket_id}` | Public | Fetch full ticket details and chronological internal notes |
| `PUT` | `/api/tickets/{ticket_id}` | Agent Bearer | Update `status`, `priority`, `assigned_to`, and/or append an internal note |
| `POST` | `/api/tickets/import` | Agent Bearer | Bulk-import `.csv` or `.xlsx` client records via Pandas in one transaction |
| `GET` | `/api/tickets/export?format=csv` | Public | Stream matching tickets as a downloadable CSV file |
| `GET` | `/api/stats` | Public | SQL aggregate counts by status/priority and average resolution hours |
| `POST` | `/api/auth/login` | Public | Verify agent password and issue a signed HMAC-SHA256 bearer token |
| `POST` | `/api/auth/logout` | Public | Revoke token JTI in current process |
| `GET` | `/api/health` | Public | Service health check (`{"status": "ok"}`) |

### Example: Authenticate & Bulk-Import a CSV

```bash
# 1. Log in as an agent (default local dev password: agent123)
TOKEN=$(curl -s -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"password":"agent123"}' | python -c "import sys,json; print(json.load(sys.stdin)['token'])")

# 2. Bulk-import sample CSV via Pandas ETL pipeline
curl -X POST http://localhost:8000/api/tickets/import \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@samples/sample_tickets.csv"
```

Sample response:
```json
{
  "total_rows": 12,
  "inserted": 12,
  "skipped": 0,
  "duplicates": 0,
  "errors": []
}
```

### Example: Paginated List & SQL Analytics

```bash
# Paginated filtered query (check X-Total-Count response header)
curl -i "http://localhost:8000/api/tickets?status=Open&sort_by=created_at&sort_order=desc&limit=20&offset=0"

# Aggregated metrics
curl http://localhost:8000/api/stats
```

---

## Benchmarks (10,000 Ticket Dataset)

Measured locally on Python 3.13 + SQLite using `python scripts/benchmark.py` (FastAPI `TestClient` end-to-end HTTP stack against an indexed 10,000-row database):

- **10,000-row CSV Multipart Import (`POST /api/tickets/import`, 2,494 KB payload):** **1.684 s** (**5,938 rows/sec**) — includes HTTP multipart upload, Pandas parsing, column normalization, 10,000-row Pydantic `EmailStr` & enum validation, deduplication, and single-transaction SQLAlchemy bulk insert.
- **Direct Bulk Seeder (`python scripts/seed.py --count 10000`):** **1.417 s** (**7,059 rows/sec**).

| Endpoint Workload (100 iterations on 10,000 rows) | p50 Latency | p95 Latency | Mean |
|---|---:|---:|---:|
| `GET /api/tickets?status=Open&limit=50&offset=0` | **2.81 ms** | **3.23 ms** | 2.84 ms |
| `GET /api/tickets?status=Closed&sort_by=created_at&sort_order=desc&limit=50&offset=200` | **2.76 ms** | **3.17 ms** | 2.79 ms |
| `GET /api/tickets?status=Open&search=billing&limit=50&offset=0` | **11.36 ms** | **12.11 ms** | 11.41 ms |
| `GET /api/stats` (SQL `GROUP BY` + `AVG` resolution time) | **10.70 ms** | **12.12 ms** | 10.88 ms |

Reproduce on your machine:
```bash
python scripts/benchmark.py
```

---

## Local Setup

### 1. Clone and install dependencies

```bash
git clone https://github.com/PyaaZz/CRM-Ticketing-System.git
cd CRM-Ticketing-System

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure environment variables (optional for local dev)

```bash
cp .env.example .env
```

To generate a fresh `SECRET_KEY` and `AGENT_PASSWORD_HASH`:
```bash
python -c "import secrets; print('SECRET_KEY=' + secrets.token_hex(32))"
python -c "from app.routes.auth import hash_password; print('AGENT_PASSWORD_HASH=' + hash_password('your-strong-password'))"
```

### 3. Seed sample data (optional) & start the server

```bash
# Seed 10,000 synthetic tickets into local tickets.db
python scripts/seed.py --count 10000

# Start FastAPI server
uvicorn app.main:app --reload
```

- Dashboard UI: `http://localhost:8000/`
- Swagger API Docs: `http://localhost:8000/docs`

### 4. Run tests and linter

```bash
pytest -v
ruff check app scripts tests migrate.py
```

---

## Docker

```bash
docker build -t crm-ticketing-system .
docker run --rm -p 8000:8000 \
  -e SECRET_KEY="change-me-in-prod" \
  crm-ticketing-system
```

---

## Deploying to Railway

1. Push `https://github.com/PyaaZz/CRM-Ticketing-System` to GitHub.
2. In [Railway](https://railway.app), click **New Project → Deploy from GitHub repo** and select `PyaaZz/CRM-Ticketing-System`.
3. Add a **PostgreSQL** database service in the same Railway project (`+ New → Database → Add PostgreSQL`).
4. On your web service **Variables** tab, configure:
   - `DATABASE_URL` → reference `${{Postgres.DATABASE_URL}}` (`postgres://` is automatically rewritten to `postgresql+psycopg://`).
   - `SECRET_KEY` → output of `python -c "import secrets; print(secrets.token_hex(32))"`.
   - `AGENT_PASSWORD_HASH` → output of `python -c "from app.routes.auth import hash_password; print(hash_password('your-password'))"`.
5. Under **Settings → Networking**, click **Generate Domain** to expose the public HTTPS endpoint.
