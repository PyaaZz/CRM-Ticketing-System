"""
conftest.py — Isolated temporary SQLite database and authenticated client fixtures.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.routes.auth import _REVOKED_JTIS, hash_password

TEST_AGENT_PASSWORD = "test-agent-secret-99"


@pytest.fixture()
def db_session_factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Create a fresh temporary SQLite database for each test."""
    monkeypatch.setenv("SECRET_KEY", "unit-test-hmac-secret-key-0123456789")
    monkeypatch.setenv("AGENT_PASSWORD_HASH", hash_password(TEST_AGENT_PASSWORD))
    _REVOKED_JTIS.clear()

    db_file = tmp_path / "test_tickets.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=test_engine)
    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=test_engine
    )

    yield TestingSessionLocal

    test_engine.dispose()


@pytest.fixture()
def client(db_session_factory):
    """FastAPI TestClient wired to the isolated temporary SQLite database."""

    def _override_get_db():
        db = db_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def agent_headers(client: TestClient) -> dict[str, str]:
    """Log in via POST /api/auth/login and return Authorization Bearer headers."""
    res = client.post("/api/auth/login", json={"password": TEST_AGENT_PASSWORD})
    assert res.status_code == 200
    token = res.json()["token"]
    return {"Authorization": f"Bearer {token}"}
