"""
auth.py — Simple agent authentication.

How it works:
  - One shared password is set in the environment (AGENT_PASSWORD).
  - POST /api/auth/login validates the password and returns a token (a UUID).
  - Valid tokens are stored in an in-memory set for the lifetime of the process.
  - The PUT /api/tickets endpoint checks for a valid Bearer token in the
    Authorization header before allowing any writes.

Trade-offs worth discussing in an interview:
  - In-memory token store means tokens are lost on server restart (fine for a demo).
  - For production you'd store tokens in Redis or the DB, add expiry, and use
    proper JWTs or an OAuth2 provider.
  - One shared password is intentionally simple — the goal here is to show
    the CONCEPT of protecting write endpoints, not build a full auth system.
"""

import os
import uuid
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(prefix="/api/auth", tags=["auth"])

# In-memory store of valid agent tokens (UUID strings).
# Any token in this set is considered a valid logged-in agent session.
VALID_TOKENS: set[str] = set()


class LoginRequest(BaseModel):
    password: str


class LoginResponse(BaseModel):
    token: str


@router.post("/login", response_model=LoginResponse)
def agent_login(payload: LoginRequest):
    """
    Validate the agent password and return a session token.

    The correct password is read from the AGENT_PASSWORD environment variable.
    Returns 401 if the password is wrong.
    """
    correct_password = os.getenv("AGENT_PASSWORD", "agent123")

    if payload.password != correct_password:
        raise HTTPException(status_code=401, detail="Incorrect password.")

    # Generate a random UUID as the session token.
    token = str(uuid.uuid4())
    VALID_TOKENS.add(token)
    return LoginResponse(token=token)


@router.post("/logout")
def agent_logout(payload: dict):
    """Remove a token from the valid set (log the agent out)."""
    token = payload.get("token", "")
    VALID_TOKENS.discard(token)
    return {"success": True}
