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
    return db.scalar(
        select(ApiKey).where(
            ApiKey.key_hash == hash_token(raw_key),
            ApiKey.active.is_(True),
        )
    )


def revoke_api_key(db: Session, key: ApiKey) -> None:
    key.active = False
    key.revoked_at = datetime.now(timezone.utc)
    db.flush()
