from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models import Invoice


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WebhookDelivery(Base):
    """Record of an outbound webhook delivery to a merchant site (e.g. Poricroma).

    Each row tracks one attempt to notify a merchant that an invoice
    changed status. Delivery is retried with exponential backoff until it
    succeeds or reaches max_attempts.
    """

    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        CheckConstraint("attempt_count >= 0", name="ck_webhook_attempt_non_negative"),
        CheckConstraint("max_attempts > 0", name="ck_webhook_max_attempts_positive"),
        Index("ix_webhook_deliveries_invoice_status", "invoice_id", "status"),
        Index("ix_webhook_deliveries_next_attempt", "next_attempt_at", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), index=True
    )
    merchant: Mapped[str] = mapped_column(String(80), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    url: Mapped[str] = mapped_column(String(500))
    payload: Mapped[str] = mapped_column(Text)
    signature: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", index=True
    )
    response_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    invoice: Mapped[Invoice] = relationship(back_populates="webhook_deliveries")

    @property
    def is_terminal(self) -> bool:
        return self.status in {"sent", "failed"}

    @property
    def should_retry(self) -> bool:
        return (
            not self.is_terminal
            and self.attempt_count < self.max_attempts
            and self.next_attempt_at <= utcnow()
        )
