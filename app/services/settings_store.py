from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import AppSetting

AUTO_APPROVE_KEY = "auto_approve"


def get_setting(db: Session, key: str) -> str | None:
    row = db.get(AppSetting, key)
    return row.value if row is not None else None


def set_setting(db: Session, key: str, value: str) -> AppSetting:
    row = db.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key, value=value)
        db.add(row)
    else:
        row.value = value
    db.flush()
    return row


def auto_approve_enabled(db: Session) -> bool:
    """Runtime switch stored in MySQL, falling back to the environment default."""

    stored = get_setting(db, AUTO_APPROVE_KEY)
    if stored is None:
        return get_settings().auto_approve
    return stored == "true"


def auto_approve_source(db: Session) -> str:
    return "database" if get_setting(db, AUTO_APPROVE_KEY) is not None else "environment"
