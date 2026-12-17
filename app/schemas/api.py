from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel, Field, field_validator


class InvoiceCreateRequest(BaseModel):
    client_name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=500)
    amount: str | None = Field(
        default=None,
        description="Amount in BDT, for example '1500' or '1500.50'.",
    )
    amount_poisha: int | None = Field(
        default=None,
        gt=0,
        description="Amount in poisha. Use either this or amount, not both.",
    )
    client_email: str | None = Field(default=None, max_length=255)
    client_phone: str | None = Field(default=None, max_length=40)
    due_date: date | None = None
    notes: str | None = Field(default=None, max_length=500)
    external_id: str | None = Field(
        default=None,
        max_length=120,
        description="Your own order or invoice ID. Repeating it returns the same invoice.",
    )
    redirect_url: str | None = Field(
        default=None,
        max_length=500,
        description="Absolute http(s) URL to send the customer to after payment or expiry.",
    )
    idempotency_key: str | None = Field(
        default=None,
        max_length=128,
        description="Optional idempotency key. Repeating the same key returns the same invoice response without creating a duplicate.",
    )

    @field_validator("client_name", "description")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("This field must not be empty or whitespace only.")
        return value.strip()

    @field_validator("external_id")
    @classmethod
    def _external_id_alnum(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not re.fullmatch(r"[A-Za-z0-9._\-]+", value):
            raise ValueError(
                "External ID may only contain letters, numbers, dots, dashes, and underscores."
            )
        return value

    @field_validator("client_email")
    @classmethod
    def _email_optional_but_valid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if "@" not in value or " " in value:
            raise ValueError("Enter a valid email address or leave it blank.")
        return value


class DeviceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    platform: str = Field(default="android", max_length=40)


class PairingExchangeRequest(BaseModel):
    code: str = Field(min_length=8, max_length=200)
