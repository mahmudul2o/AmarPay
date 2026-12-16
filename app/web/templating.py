from __future__ import annotations

from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.core.security import format_bdt, mask_transaction_id
from app.models.enums import PROVIDER_LABELS

BASE_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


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
