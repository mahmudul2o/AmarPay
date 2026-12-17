from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decrypt_value, encrypt_value
from app.models import AppSetting

AUTO_APPROVE_KEY = "auto_approve"
BALANCE_VERIFY_KEY = "balance_verify"
AMOUNT_TOLERANCE_KEY = "amount_tolerance_poisha"
WEBHOOK_SECRET_KEY = "webhook_secret"
WEBHOOK_MAX_ATTEMPTS_KEY = "webhook_max_attempts"
WEBHOOK_TIMEOUT_SECONDS_KEY = "webhook_timeout_seconds"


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


def balance_verify_enabled(db: Session) -> bool:
    """Require the wallet balance to move by exactly the credited amount."""

    stored = get_setting(db, BALANCE_VERIFY_KEY)
    if stored is None:
        return get_settings().balance_verify
    return stored == "true"


def balance_verify_source(db: Session) -> str:
    return "database" if get_setting(db, BALANCE_VERIFY_KEY) is not None else "environment"


def amount_tolerance_poisha(db: Session) -> int:
    """Allowed +/- difference in poisha for auto-approval (0 disables tolerance)."""

    stored = get_setting(db, AMOUNT_TOLERANCE_KEY)
    if stored is None:
        return max(0, get_settings().amount_tolerance_poisha)
    try:
        return max(0, int(stored))
    except ValueError:
        return max(0, get_settings().amount_tolerance_poisha)


def amount_tolerance_source(db: Session) -> str:
    return "database" if get_setting(db, AMOUNT_TOLERANCE_KEY) is not None else "default"


def webhook_secret(db: Session) -> str:
    """Shared HMAC secret used to sign outbound webhooks to merchant sites."""
    stored = get_setting(db, WEBHOOK_SECRET_KEY)
    if stored:
        try:
            return decrypt_value(stored)
        except (ValueError, TypeError):
            return stored
    return get_settings().webhook_secret


def set_webhook_secret(db: Session, value: str) -> AppSetting:
    """Store the webhook secret encrypted at rest."""
    encrypted = encrypt_value(value)
    return set_setting(db, WEBHOOK_SECRET_KEY, encrypted)


def webhook_max_attempts(db: Session) -> int:
    stored = get_setting(db, WEBHOOK_MAX_ATTEMPTS_KEY)
    if stored is not None:
        try:
            return max(1, int(stored))
        except ValueError:
            pass
    return max(1, get_settings().webhook_max_attempts)


def webhook_timeout_seconds(db: Session) -> int:
    stored = get_setting(db, WEBHOOK_TIMEOUT_SECONDS_KEY)
    if stored is not None:
        try:
            return max(1, int(stored))
        except ValueError:
            pass
    return max(1, get_settings().webhook_timeout_seconds)


def webhook_secret_source(db: Session) -> str:
    return "database" if get_setting(db, WEBHOOK_SECRET_KEY) is not None else "environment"
