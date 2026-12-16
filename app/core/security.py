import hashlib
import re
import secrets
from decimal import Decimal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_device_token() -> str:
    return secrets.token_urlsafe(32)


def generate_api_key() -> tuple[str, str, str]:
    """Return ``(key, prefix, hash)`` for a new server-to-server API key.

    The full key is shown once. Only the hash is stored.
    """

    key = f"amp_{secrets.token_urlsafe(32)}"
    return key, key[:12], hash_token(key)


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def normalize_bd_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("88") and len(digits) == 13:
        digits = digits[2:]
    if len(digits) == 11 and re.fullmatch(r"01[3-9]\d{8}", digits):
        return digits
    raise ValueError("Enter a valid Bangladeshi mobile number, for example 01712345678.")


def normalize_transaction_id(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]", "", value or "").upper()
    if not 6 <= len(cleaned) <= 40:
        raise ValueError("Enter the transaction ID exactly as shown in the wallet message.")
    return cleaned


def format_bdt(poisha: int) -> str:
    value = Decimal(poisha) / Decimal(100)
    return f"৳{value:,.2f}"


def mask_transaction_id(value: str) -> str:
    if len(value) <= 6:
        return value
    return f"{value[:3]}…{value[-3:]}"
