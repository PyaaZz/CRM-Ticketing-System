"""
main.py — FastAPI application entry point.
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.database import create_tables
from app.routes.auth import router as auth_router
from app.routes.stats import router as stats_router
from app.routes.tickets import router as tickets_router

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Ensure database tables and indexes exist on application startup."""
    create_tables()
    yield


app = FastAPI(
    title="Customer Support Ticketing CRM",
    description=(
        "RESTful customer support ticketing backend with FastAPI, SQLAlchemy ORM, "
        "Pydantic validation, Pandas CSV/Excel bulk ETL, and SQL analytics."
    ),
    version="1.2.0",
    lifespan=lifespan,
)

app.include_router(tickets_router)
app.include_router(stats_router)
app.include_router(auth_router)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/api/health", tags=["system"])
def health_check():
    """Lightweight health check for container orchestrators and Railway."""
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/static/index.html")
