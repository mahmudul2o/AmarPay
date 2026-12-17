import base64
import hashlib
import re
import secrets
from decimal import Decimal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from app.core.config import get_settings

_password_hasher = PasswordHasher()


def _fernet_key() -> bytes:
    settings = get_settings()
    secret = (settings.webhook_secret_encryption_key or settings.secret_key).encode()
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"amarpay-webhook-secret",
        iterations=100000,
    )
    return base64.urlsafe_b64encode(kdf.derive(secret))


def encrypt_value(value: str) -> str:
    fernet = Fernet(_fernet_key())
    return fernet.encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_value(token: str) -> str:
    fernet = Fernet(_fernet_key())
    return fernet.decrypt(token.encode("utf-8")).decode("utf-8")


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
