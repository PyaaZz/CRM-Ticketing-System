# Customer Support Ticketing CRM

A simple, clean, and fully deployable customer support ticketing system built as a hiring assessment project. One Railway service hosts both the FastAPI backend and the plain HTML/JS frontend.

---

## Tech Stack

| Layer     | Technology                          |
|-----------|-------------------------------------|
| Backend   | Python 3.11 + FastAPI               |
| Database  | SQLite via SQLAlchemy ORM           |
| Frontend  | HTML + Tailwind CSS (CDN) + Vanilla JS |
| Deployment| Railway.app                         |

---

## Project Structure

```
crm/
├── app/
│   ├── __init__.py      # makes app a Python package
│   ├── main.py          # FastAPI app — mounts static files, includes router
│   ├── database.py      # engine, session factory, get_db dependency
│   ├── models.py        # SQLAlchemy ORM models: Ticket, Note
│   ├── schemas.py       # Pydantic schemas for request validation & responses
│   └── routes/
│       ├── __init__.py
│       └── tickets.py   # All 4 REST API endpoints
├── static/
│   ├── index.html       # Ticket list with search & filter
│   ├── new-ticket.html  # Create ticket form
│   └── ticket.html      # Ticket detail, status update, notes
├── .env.example         # Environment variable template
├── .gitignore
├── Procfile             # Railway / Heroku start command
├── railway.json         # Railway deploy config
├── requirements.txt
└── README.md
```

---

## Local Setup

### 1. Clone and create a virtual environment

```bash
git clone <your-repo-url>
cd crm
python -m venv venv

# Activate (Windows)
venv\Scripts\activate

# Activate (macOS/Linux)
source venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment variables (optional)

```bash
cp .env.example .env
# Edit .env if you want to change the database path (default is ./tickets.db)
```

### 4. Run the development server

```bash
uvicorn app.main:app --reload
```

The app will be available at **http://localhost:8000**.

- Frontend home: http://localhost:8000/
- Interactive API docs: http://localhost:8000/docs

The SQLite database file (`tickets.db`) is created automatically on first run.

---

## API Documentation

### Base URL
- Local: `http://localhost:8000/api`
- Production: `https://<your-railway-app>.railway.app/api`

---

### 1. Create a Ticket

**`POST /api/tickets`**

Creates a new support ticket with an auto-generated sequential ID.

**Request body:**
```json
{
  "customer_name": "Jane Smith",
  "customer_email": "jane@example.com",
  "subject": "Cannot log in to my account",
  "description": "I've been trying to log in since yesterday but keep getting an error."
}
```

**Response `201 Created`:**
```json
{
  "ticket_id": "TKT-001",
  "created_at": "2024-01-15T10:30:00Z"
}
```

**Errors:**
- `422` — Missing or invalid fields (e.g. bad email format, blank name)

**curl example:**
```bash
curl -X POST http://localhost:8000/api/tickets \
  -H "Content-Type: application/json" \
  -d '{"customer_name":"Jane Smith","customer_email":"jane@example.com","subject":"Login issue","description":"Cannot log in."}'
```

---

### 2. List Tickets

**`GET /api/tickets`**

Returns all tickets. Both query parameters are optional.

**Query parameters:**

| Parameter | Type   | Description                                              |
|-----------|--------|----------------------------------------------------------|
| `status`  | string | Filter by status: `Open`, `In Progress`, or `Closed`    |
| `search`  | string | Case-insensitive partial match on ticket_id, customer_name, customer_email, description |

**Response `200 OK`:**
```json
[
  {
    "ticket_id": "TKT-001",
    "customer_name": "Jane Smith",
    "subject": "Login issue",
    "status": "Open",
    "created_at": "2024-01-15T10:30:00Z"
  }
]
```

**curl examples:**
```bash
# All tickets
curl http://localhost:8000/api/tickets

# Filter by status
curl "http://localhost:8000/api/tickets?status=Open"

# Search by name or keyword
curl "http://localhost:8000/api/tickets?search=jane"

# Combined
curl "http://localhost:8000/api/tickets?status=Open&search=login"
```

---

### 3. Get Ticket Detail

**`GET /api/tickets/{ticket_id}`**

Returns the full ticket plus all its notes.

**Response `200 OK`:**
```json
{
  "ticket_id": "TKT-001",
  "customer_name": "Jane Smith",
  "customer_email": "jane@example.com",
  "subject": "Login issue",
  "description": "Cannot log in.",
  "status": "In Progress",
  "created_at": "2024-01-15T10:30:00Z",
  "updated_at": "2024-01-15T11:00:00Z",
  "notes": [
    {
      "note_text": "Reached out to customer via email.",
      "created_at": "2024-01-15T11:00:00Z"
    }
  ]
}
```

**Errors:**
- `404` — Ticket ID not found

**curl example:**
```bash
curl http://localhost:8000/api/tickets/TKT-001
```

---

### 4. Update a Ticket

**`PUT /api/tickets/{ticket_id}`**

Update the ticket's status and/or append a new internal note. Both fields are optional, but at least one should be provided.

**Request body:**
```json
{
  "status": "In Progress",
  "notes": "Escalated to the engineering team."
}
```

**Response `200 OK`:**
```json
{
  "success": true,
  "updated_at": "2024-01-15T11:05:00Z"
}
```

**Errors:**
- `400` — Invalid status value
- `404` — Ticket ID not found

**curl examples:**
```bash
# Update status only
curl -X PUT http://localhost:8000/api/tickets/TKT-001 \
  -H "Content-Type: application/json" \
  -d '{"status": "In Progress"}'

# Add a note only
curl -X PUT http://localhost:8000/api/tickets/TKT-001 \
  -H "Content-Type: application/json" \
  -d '{"notes": "Sent follow-up email to customer."}'

# Both at once
curl -X PUT http://localhost:8000/api/tickets/TKT-001 \
  -H "Content-Type: application/json" \
  -d '{"status": "Closed", "notes": "Issue resolved."}'
```

---

## Deployment on Railway

### Prerequisites
- A [Railway.app](https://railway.app) account
- Git repository with this project pushed (GitHub recommended)

### Steps

1. **Push to GitHub:**
   ```bash
   git init
   git add .
   git commit -m "Initial commit"
   git remote add origin https://github.com/<you>/<repo>.git
   git push -u origin main
   ```

2. **Create a new Railway project:**
   - Go to [railway.app](https://railway.app) → New Project → Deploy from GitHub repo
   - Select your repository

3. **Railway auto-detects the Procfile** and runs:
   ```
   uvicorn app.main:app --host 0.0.0.0 --port $PORT
   ```

4. **Environment variables (optional):**
   - In the Railway dashboard → your service → Variables
   - The app works with the default SQLite config — no variables needed to get started
   - For persistence across redeploys, attach a Railway Volume and set:
     ```
     DATABASE_URL=sqlite:////data/tickets.db
     ```

5. **Generate a domain:**
   - Railway dashboard → your service → Settings → Networking → Generate Domain
   - Your app is live at `https://<name>.railway.app`

> **Note on SQLite persistence on Railway:** By default, Railway's filesystem is ephemeral — the database resets on redeploy. For a demo or interview this is fine. For production, either attach a Railway Volume (as shown above) or switch to a Railway PostgreSQL plugin and update `DATABASE_URL`.
