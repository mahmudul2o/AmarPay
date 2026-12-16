from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import ApiKey
from app.services.api_keys import lookup_api_key


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _raw_key(authorization: str | None, x_api_key: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        if token:
            return token
    if x_api_key:
        token = x_api_key.strip()
        if token:
            return token
    return None


def require_api_key(scope: str | None = None):
    """Authenticate a server-to-server request and check one scope."""

    def dependency(
        authorization: str | None = Header(default=None),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        db: Session = Depends(get_db),
    ) -> ApiKey:
        raw = _raw_key(authorization, x_api_key)
        if raw is None:
            raise HTTPException(
                status_code=401,
                detail="Missing API key. Send Authorization: Bearer <key>.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        key = lookup_api_key(db, raw)
        if key is None:
            raise HTTPException(status_code=401, detail="Invalid or revoked API key.")

        if not key.has_scope(scope):
            raise HTTPException(
                status_code=403,
                detail=f"This API key does not have the {scope} permission.",
            )

        now = datetime.now(timezone.utc)
        if key.last_used_at is None or now - _as_utc(key.last_used_at) > timedelta(minutes=5):
            key.last_used_at = now
            db.commit()
        return key

    return dependency
