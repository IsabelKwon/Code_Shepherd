"""FastAPI dependencies for api-core only — authentication including session verification."""

from __future__ import annotations

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from shared.auth import get_current_user
from shared.db import get_session

from .services.auth_service import is_session_valid


async def get_current_active_user(
    payload: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """Verify the JWT + check whether the session was revoked.

    Also checks the DB session to prevent reuse of the same token after logout.
    """
    jti = payload.get("jti")
    if jti:
        valid = await is_session_valid(db, jti)
        if not valid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session has been revoked",
                headers={"WWW-Authenticate": "Bearer"},
            )
    return payload
