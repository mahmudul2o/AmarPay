from __future__ import annotations

import secrets
import time
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import generate_session_token, hash_token, verify_password
from app.db.session import get_db
from app.models import AdminSession, AdminUser, LoginAttempt

SESSION_COOKIE = "amarpay_admin"
SESSION_HOURS = 12
LAST_SEEN_REFRESH = timedelta(minutes=5)

LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60
MFA_PENDING_MINUTES = 10

_mfa_failures: dict[int, list[float]] = {}

_settings = get_settings()
_login_serializer = URLSafeTimedSerializer(_settings.secret_key, salt="amarpay-login-form")


class AdminAuthRequired(Exception):
    """Raised when an admin route is opened without a valid session."""


class AdminMfaRequired(Exception):
    """Raised when a signed-in admin has not finished the second step."""


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def issue_login_token() -> str:
    return _login_serializer.dumps("login")


def check_login_token(token: str | None) -> bool:
    if not token:
        return False
    try:
        _login_serializer.loads(token, max_age=60 * 60)
    except (BadSignature, SignatureExpired):
        return False
    return True


def _failure_window_start(now: datetime) -> datetime:
    """Align to a 15-minute fixed window."""
    return now.replace(
        minute=(now.minute // 15) * 15, second=0, microsecond=0
    )


def login_locked(db: Session, email: str, ip: str | None) -> bool:
    now = datetime.now(timezone.utc)
    window_start = _failure_window_start(now)
    cutoff = now - timedelta(seconds=LOGIN_WINDOW_SECONDS)
    entry = db.scalar(
        select(LoginAttempt).where(
            LoginAttempt.email == email.strip().lower(),
            LoginAttempt.ip == ip,
            LoginAttempt.window_start == window_start,
        )
    )
    if entry is None:
        return False
    if _as_utc(entry.last_attempt_at) < cutoff:
        return False
    return entry.attempt_count >= LOGIN_MAX_FAILURES


def record_login_failure(db: Session, email: str, ip: str | None) -> None:
    now = datetime.now(timezone.utc)
    window_start = _failure_window_start(now)
    entry = db.scalar(
        select(LoginAttempt).where(
            LoginAttempt.email == email.strip().lower(),
            LoginAttempt.ip == ip,
            LoginAttempt.window_start == window_start,
        )
    )
    if entry is None:
        db.add(
            LoginAttempt(
                email=email.strip().lower(),
                ip=ip,
                window_start=window_start,
                attempt_count=1,
                last_attempt_at=now,
            )
        )
    else:
        entry.attempt_count += 1
        entry.last_attempt_at = now
        db.add(entry)
    db.commit()


def clear_login_failures(db: Session, email: str, ip: str | None) -> None:
    now = datetime.now(timezone.utc)
    window_start = _failure_window_start(now)
    entry = db.scalar(
        select(LoginAttempt).where(
            LoginAttempt.email == email.strip().lower(),
            LoginAttempt.ip == ip,
            LoginAttempt.window_start == window_start,
        )
    )
    if entry is not None:
        db.delete(entry)
        db.commit()


def authenticate(db: Session, email: str, password: str) -> AdminUser | None:
    user = db.scalar(select(AdminUser).where(AdminUser.email == email.strip().lower()))
    if user is None or not user.active:
        return None
    if not verify_password(user.password_hash, password):
        return None
    return user


def create_session(
    db: Session,
    user: AdminUser,
    request: Request,
    *,
    mfa_verified: bool = True,
) -> tuple[AdminSession, str]:
    raw_token = generate_session_token()
    now = _now()
    session = AdminSession(
        admin_user_id=user.id,
        token_hash=hash_token(raw_token),
        csrf_token=secrets.token_urlsafe(32),
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(hours=SESSION_HOURS),
        ip=request.client.host if request.client else None,
        user_agent=(request.headers.get("user-agent") or "")[:255] or None,
        mfa_verified=mfa_verified,
    )
    user.last_login_at = now
    db.add(session)
    db.flush()
    return session, raw_token


def resolve_session(db: Session, raw_token: str | None) -> AdminSession | None:
    if not raw_token:
        return None
    session = db.scalar(
        select(AdminSession).where(
            AdminSession.token_hash == hash_token(raw_token),
            AdminSession.revoked.is_(False),
        )
    )
    if session is None:
        return None
    if _as_utc(session.expires_at) <= _now():
        return None
    if session.admin_user is None or not session.admin_user.active:
        return None
    if not session.mfa_verified:
        # A half-finished login must not sit around forever.
        age = _now() - _as_utc(session.created_at)
        if age > timedelta(minutes=MFA_PENDING_MINUTES):
            return None
    if _now() - _as_utc(session.last_seen_at) > LAST_SEEN_REFRESH:
        session.last_seen_at = _now()
        db.commit()
    return session


def require_admin(request: Request, db: Session = Depends(get_db)) -> AdminUser:
    session = resolve_session(db, request.cookies.get(SESSION_COOKIE))
    if session is None:
        raise AdminAuthRequired()
    request.state.admin_session = session
    if not session.mfa_verified:
        raise AdminMfaRequired()
    return session.admin_user


def mfa_attempts_key(session: AdminSession) -> int:
    return session.id


def mfa_locked(session: AdminSession) -> bool:
    now = time.time()
    attempts = [
        stamp
        for stamp in _mfa_failures.get(mfa_attempts_key(session), [])
        if now - stamp < LOGIN_WINDOW_SECONDS
    ]
    _mfa_failures[mfa_attempts_key(session)] = attempts
    return len(attempts) >= LOGIN_MAX_FAILURES


def record_mfa_failure(session: AdminSession) -> None:
    _mfa_failures.setdefault(mfa_attempts_key(session), []).append(time.time())


def clear_mfa_failures(session: AdminSession) -> None:
    _mfa_failures.pop(mfa_attempts_key(session), None)


def verify_csrf(request: Request, token: str | None) -> bool:
    session = getattr(request.state, "admin_session", None)
    if session is None or not token:
        return False
    return secrets.compare_digest(session.csrf_token, token)


def set_session_cookie(response, request: Request, raw_token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        raw_token,
        max_age=SESSION_HOURS * 3600,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/admin",
    )


def clear_session_cookie(response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/admin")
