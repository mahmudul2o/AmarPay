from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field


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


class DeviceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    platform: str = Field(default="android", max_length=40)


class PairingExchangeRequest(BaseModel):
    code: str = Field(min_length=8, max_length=200)
