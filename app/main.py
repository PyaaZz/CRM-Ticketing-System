"""
main.py — FastAPI application entry point.

Responsibilities:
  1. Create the FastAPI app instance with metadata (used by /docs).
  2. On startup, create all DB tables (safe to call repeatedly — SQLAlchemy
     only creates tables that don't already exist).
  3. Mount /static so FastAPI serves the HTML/JS frontend files directly.
  4. Include the tickets router at /api.
  5. Redirect the root URL (/) to the frontend index page.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.database import create_tables
from app.routes.tickets import router as tickets_router
from app.routes.auth import router as auth_router


# ---------------------------------------------------------------------------
# Lifespan — runs once at startup, once at shutdown
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create DB tables on startup. Nothing special needed on shutdown."""
    create_tables()
    yield  # application runs here
    # (add cleanup logic here if needed in the future)


# ---------------------------------------------------------------------------
# App instance
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Customer Support CRM",
    description="Simple ticketing system — FastAPI + SQLite + plain HTML frontend.",
    version="1.0.0",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

# All ticket API endpoints live under /api/tickets
app.include_router(tickets_router)

# Agent authentication endpoints live under /api/auth
app.include_router(auth_router)

# Serve the static frontend (HTML/JS/CSS) from the /static directory.
# Any file in /static/ is accessible at its path, e.g. /static/index.html.
app.mount("/static", StaticFiles(directory="static"), name="static")


# Redirect the root URL to the frontend home page for convenience.
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/static/index.html")
