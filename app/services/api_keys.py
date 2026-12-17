from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import generate_api_key, hash_token
from app.models import ApiKey

API_SCOPES: dict[str, str] = {
    "invoices:read": "Read invoices and payment status",
    "invoices:write": "Create and cancel invoices",
    "devices:read": "List registered phones",
    "devices:write": "Register and revoke phones",
}


def create_api_key(
    db: Session,
    *,
    name: str,
    scopes: list[str],
) -> tuple[ApiKey, str]:
    cleaned = [scope for scope in scopes if scope in API_SCOPES]
    if not cleaned:
        raise ValueError("Choose at least one permission for this key.")

    key, prefix, key_hash = generate_api_key()
    record = ApiKey(
        name=name.strip(),
        prefix=prefix,
        key_hash=key_hash,
        scopes=",".join(cleaned),
        active=True,
    )
    db.add(record)
    db.flush()
    return record, key


def lookup_api_key(db: Session, raw_key: str) -> ApiKey | None:
    if not raw_key:
        return None
    now = datetime.now(timezone.utc)
    return db.scalar(
        select(ApiKey).where(
            ApiKey.key_hash == hash_token(raw_key),
            ApiKey.active.is_(True),
            (ApiKey.expires_at.is_(None)) | (ApiKey.expires_at > now),
        )
    )


def rotate_api_key(
    db: Session,
    key: ApiKey,
    *,
    new_name: str | None = None,
    new_scopes: list[str] | None = None,
    new_expires_at: datetime | None = None,
) -> tuple[ApiKey, str]:
    """Rotate an API key: revoke the old one and issue a fresh key."""

    revoke_api_key(db, key)

    cleaned = [scope for scope in (new_scopes or key.scope_list) if scope in API_SCOPES]
    if not cleaned:
        raise ValueError("Choose at least one permission for this key.")

    new_key, prefix, key_hash = generate_api_key()
    record = ApiKey(
        name=(new_name or key.name).strip(),
        prefix=prefix,
        key_hash=key_hash,
        scopes=",".join(cleaned),
        active=True,
        expires_at=new_expires_at,
    )
    db.add(record)
    db.flush()
    return record, new_key


def set_api_key_expiry(
    db: Session, key: ApiKey, expires_at: datetime | None
) -> None:
    """Set or clear the expiry date on an API key."""
    key.expires_at = expires_at
    db.flush()


def revoke_api_key(db: Session, key: ApiKey) -> None:
    key.active = False
    key.revoked_at = datetime.now(timezone.utc)
    db.flush()
