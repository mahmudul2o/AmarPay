from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.core.security import format_bdt, mask_transaction_id
from app.models.enums import PROVIDER_LABELS

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@lru_cache(maxsize=64)
def static_url(path: str) -> str:
    """Return a cache-busted URL so CDN/browser caches pick up new assets."""

    clean = path.lstrip("/")
    try:
        digest = hashlib.sha256((STATIC_DIR / clean).read_bytes()).hexdigest()[:12]
    except OSError:
        return f"/static/{clean}"
    return f"/static/{clean}?v={digest}"


def _status_label(value: str) -> str:
    return (value or "").replace("_", " ").title()


def _provider_label(value) -> str:
    key = getattr(value, "provider", value) or ""
    key = str(key).lower()
    return PROVIDER_LABELS.get(key, key.title() or "Wallet")


def _format_dt(value) -> str:
    if value is None:
        return "—"
    return f"{value:%d %b %Y, %H:%M} UTC"


templates.env.filters["bdt"] = format_bdt
templates.env.filters["status_label"] = _status_label
templates.env.filters["provider_label"] = _provider_label
templates.env.filters["mask_trx"] = mask_transaction_id
templates.env.filters["dt"] = _format_dt
templates.env.globals["static_url"] = static_url
