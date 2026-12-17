from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import WebhookDelivery
from app.models.enums import InvoiceStatus
from app.services.settings_store import (
    webhook_max_attempts,
    webhook_secret,
    webhook_timeout_seconds,
)

if TYPE_CHECKING:
    from app.models import Invoice

WEBHOOK_USER_AGENT = "AmarPay-Webhook/1.0"

WEBHOOK_EVENT_INVOICE_PAID = "invoice.paid"
WEBHOOK_EVENT_INVOICE_REJECTED = "invoice.rejected"

TERMINAL_STATUSES = {InvoiceStatus.PAID.value, InvoiceStatus.CANCELLED.value}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _sign_payload(secret: str, payload: str) -> str:
    return hmac.new(
        secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _invoice_payload(invoice: Invoice, event_type: str) -> dict:
    return {
        "event": event_type,
        "invoice_number": invoice.invoice_number,
        "external_id": invoice.external_id,
        "status": invoice.status,
        "amount_poisha": invoice.amount_poisha,
        "amount_bdt": f"{invoice.amount_poisha / 100:.2f}",
        "currency": invoice.currency,
        "client_name": invoice.client_name,
        "client_email": invoice.client_email,
        "client_phone": invoice.client_phone,
        "description": invoice.description,
        "issued_at": invoice.issue_date.isoformat(),
        "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
        "paid_at": None,
        "redirect_url": invoice.redirect_url,
        "occurred_at": _utcnow().isoformat(),
    }


def schedule_webhook(
    db: Session,
    invoice: Invoice,
    *,
    merchant: str,
    url: str | None = None,
) -> WebhookDelivery | None:
    """Schedule an outbound webhook delivery for a merchant.

    Creates a pending WebhookDelivery record and attempts immediate delivery.
    Returns the delivery record, or None if no webhook secret is configured.
    """

    secret = webhook_secret(db)
    if not secret:
        # No secret configured: webhooks are disabled. Record as skipped.
        return None

    target_url = url or invoice.redirect_url or get_settings().webhook_base_url
    if not target_url:
        return None

    if invoice.status not in TERMINAL_STATUSES:
        return None

    event_type = (
        WEBHOOK_EVENT_INVOICE_PAID
        if invoice.status == InvoiceStatus.PAID.value
        else "invoice.cancelled"
    )

    payload_dict = _invoice_payload(invoice, event_type)
    payload_str = json.dumps(payload_dict, separators=(",", ":"), sort_keys=True)
    signature = _sign_payload(secret, payload_str)

    delivery = WebhookDelivery(
        invoice_id=invoice.id,
        merchant=merchant,
        event_type=event_type,
        url=target_url,
        payload=payload_str,
        signature=signature,
        status="pending",
        max_attempts=webhook_max_attempts(db),
        next_attempt_at=_utcnow(),
    )
    db.add(delivery)
    db.flush()

    _attempt_delivery(db, delivery, secret, timeout_seconds=webhook_timeout_seconds(db))
    return delivery


def _attempt_delivery(
    db: Session,
    delivery: WebhookDelivery,
    secret: str,
    *,
    timeout_seconds: int,
) -> None:
    """Attempt one HTTP delivery of the webhook and update the record."""

    delivery.attempt_count += 1
    headers = {
        "Content-Type": "application/json",
        "User-Agent": WEBHOOK_USER_AGENT,
        "X-AmarPay-Signature": delivery.signature or "",
        "X-AmarPay-Event": delivery.event_type,
        "X-AmarPay-Delivery": str(delivery.id),
        "X-AmarPay-Timestamp": str(int(_utcnow().timestamp())),
    }

    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            response = client.post(delivery.url, content=delivery.payload, headers=headers)
        delivery.response_status = response.status_code
        delivery.response_body = (response.text or "")[:2000]

        if 200 <= response.status_code < 300:
            delivery.status = "sent"
            delivery.sent_at = _utcnow()
        else:
            delivery.status = "pending"
            _schedule_retry(delivery)
    except (httpx.RequestError, httpx.HTTPStatusError) as exc:
        delivery.response_status = None
        delivery.response_body = str(exc)[:2000]
        delivery.status = "pending"
        _schedule_retry(delivery)

    db.add(delivery)


def _schedule_retry(delivery: WebhookDelivery) -> None:
    """Exponential backoff: 1m, 5m, 30m, 2h, 12h."""

    backoff_minutes = [1, 5, 30, 120, 720]
    index = min(delivery.attempt_count - 1, len(backoff_minutes) - 1)
    delivery.next_attempt_at = datetime.now(timezone.utc) + timedelta(
        minutes=backoff_minutes[index]
    )


def retry_pending_webhooks(db: Session) -> int:
    """Attempt all pending webhook deliveries that are due for retry.

    Returns the number of deliveries processed.
    """

    now = _utcnow()
    due = list(
        db.scalars(
            select(WebhookDelivery).where(
                WebhookDelivery.status == "pending",
                WebhookDelivery.next_attempt_at <= now,
            )
        )
    )

    secret = webhook_secret(db)
    if not secret:
        return 0

    timeout_seconds = webhook_timeout_seconds(db)
    for delivery in due:
        _attempt_delivery(db, delivery, secret, timeout_seconds=timeout_seconds)

    db.flush()
    return len(due)


def mark_delivery_sent(db: Session, delivery_id: int, response_status: int, response_body: str = "") -> WebhookDelivery | None:
    delivery = db.get(WebhookDelivery, delivery_id)
    if delivery is None:
        return None
    delivery.status = "sent"
    delivery.response_status = response_status
    delivery.response_body = (response_body or "")[:2000]
    delivery.sent_at = _utcnow()
    db.add(delivery)
    return delivery


def mark_delivery_failed(db: Session, delivery_id: int, error: str) -> WebhookDelivery | None:
    delivery = db.get(WebhookDelivery, delivery_id)
    if delivery is None:
        return None
    delivery.status = "failed"
    delivery.response_status = None
    delivery.response_body = (error or "")[:2000]
    db.add(delivery)
    return delivery
