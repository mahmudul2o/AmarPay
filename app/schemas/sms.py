from datetime import datetime

from pydantic import BaseModel, Field


class SmsIngestRequest(BaseModel):
    sender_id: str = Field(min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=2000)
    received_at: datetime | None = None
    provider: str | None = Field(default=None, max_length=32)
