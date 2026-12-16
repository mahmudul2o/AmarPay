"""Small, dependency-free TOTP (RFC 6238) for the owner's admin login."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

DEFAULT_STEP = 30
DEFAULT_DIGITS = 6
RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _key(secret: str) -> bytes:
    cleaned = re.sub(r"\s+", "", secret).upper()
    padding = "=" * (-len(cleaned) % 8)
    return base64.b32decode(cleaned + padding)


def totp_code(
    secret: str,
    at: datetime | None = None,
    *,
    digits: int = DEFAULT_DIGITS,
    step: int = DEFAULT_STEP,
) -> str:
    moment = at or datetime.now(timezone.utc)
    counter = int(moment.timestamp()) // step
    digest = hmac.new(
        _key(secret), struct.pack(">Q", counter), hashlib.sha1
    ).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10**digits)).zfill(digits)


def verify_totp(
    secret: str | None,
    code: str | None,
    at: datetime | None = None,
    *,
    window: int = 1,
    step: int = DEFAULT_STEP,
) -> bool:
    if not secret or not code:
        return False
    cleaned = re.sub(r"\s+", "", code)
    if not cleaned.isdigit() or not 6 <= len(cleaned) <= 8:
        return False

    moment = at or datetime.now(timezone.utc)
    for delta in range(-window, window + 1):
        shifted = moment + timedelta(seconds=delta * step)
        if hmac.compare_digest(
            totp_code(secret, shifted, digits=len(cleaned), step=step), cleaned
        ):
            return True
    return False


def provisioning_uri(secret: str, account: str, issuer: str = "AmarPay") -> str:
    label = quote(f"{issuer}:{account}")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={DEFAULT_DIGITS}&period={DEFAULT_STEP}"
    )


def normalize_recovery_code(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


def _recovery_chunk() -> str:
    return "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(4))


def new_recovery_codes(count: int = 10) -> list[str]:
    return [f"{_recovery_chunk()}-{_recovery_chunk()}" for _ in range(count)]
