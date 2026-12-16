from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth import require_api_key
from app.db.session import get_db
from app.models import Invoice, WebhookDelivery
from app.models.enums import InvoiceStatus
from app.services.settings_store import webhook_secret
from app.services.webhook_delivery import (
    retry_pending_webhooks,
    schedule_webhook,
)

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


def _delivery_payload(delivery: WebhookDelivery) -> dict:
    return {
        "id": delivery.id,
        "invoice_id": delivery.invoice_id,
        "invoice_number": delivery.invoice.invoice_number if delivery.invoice else None,
        "merchant": delivery.merchant,
        "event_type": delivery.event_type,
        "url": delivery.url,
        "status": delivery.status,
        "response_status": delivery.response_status,
        "response_body": delivery.response_body,
        "attempt_count": delivery.attempt_count,
        "max_attempts": delivery.max_attempts,
        "next_attempt_at": delivery.next_attempt_at.isoformat() if delivery.next_attempt_at else None,
        "sent_at": delivery.sent_at.isoformat() if delivery.sent_at else None,
        "created_at": delivery.created_at.isoformat() if delivery.created_at else None,
    }


@router.get("")
def list_webhook_deliveries(
    merchant: str = "poricroma",
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    key=Depends(require_api_key("invoices:read")),
    db: Session = Depends(get_db),
) -> dict:
    query = select(WebhookDelivery).where(WebhookDelivery.merchant == merchant)
    if status:
        query = query.where(WebhookDelivery.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    deliveries = list(
        db.scalars(
            query.order_by(WebhookDelivery.created_at.desc()).limit(limit).offset(offset)
        )
    )
    return {
        "count": total,
        "limit": limit,
        "offset": offset,
        "items": [_delivery_payload(d) for d in deliveries],
    }


@router.post("/retry-pending")
def retry_pending(
    merchant: str = "poricroma",
    key=Depends(require_api_key("invoices:write")),
    db: Session = Depends(get_db),
) -> dict:
    processed = retry_pending_webhooks(db)
    db.commit()
    return {"processed": processed, "merchant": merchant}


@router.post("/invoices/{reference}/notify")
def notify_invoice(
    reference: str,
    merchant: str = "poricroma",
    key=Depends(require_api_key("invoices:write")),
    db: Session = Depends(get_db),
) -> dict:
    """Manually trigger a webhook notification for an invoice (test/debug)."""

    invoice = db.scalar(
        select(Invoice).where(
            (Invoice.invoice_number == reference) | (Invoice.external_id == reference)
        )
    )
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    if invoice.status not in {InvoiceStatus.PAID.value, InvoiceStatus.CANCELLED.value}:
        raise HTTPException(
            status_code=409,
            detail=f"Invoice is {invoice.status}; webhooks only fire for paid or cancelled invoices.",
        )

    secret_value = webhook_secret(db)
    if not secret_value:
        raise HTTPException(
            status_code=400,
            detail="Webhook secret is not configured. Set WEBHOOK_SECRET first.",
        )

    delivery = schedule_webhook(db, invoice, merchant=merchant)
    if delivery is None:
        raise HTTPException(
            status_code=400,
            detail="Could not schedule webhook. Check that a webhook URL is configured on the invoice or via WEBHOOK_BASE_URL.",
        )

    db.commit()
    db.refresh(delivery)
    return _delivery_payload(delivery)
