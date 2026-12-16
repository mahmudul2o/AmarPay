from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth import require_device
from app.core.config import get_settings
from app.db.session import get_db
from app.models import Device, Invoice, PaymentSubmission
from app.models.enums import (
    PROVIDER_LABELS,
    InvoiceStatus,
    SubmissionStatus,
)
from app.services.review import approve_submission, reject_submission

router = APIRouter(prefix="/api/v1/app", tags=["companion"])

OPEN_STATUSES = {
    InvoiceStatus.AWAITING_PAYMENT.value,
    InvoiceStatus.PAYMENT_SUBMITTED.value,
    InvoiceStatus.PENDING_REVIEW.value,
    InvoiceStatus.OVERDUE.value,
}

REVIEW_STATUSES = {
    SubmissionStatus.PENDING.value,
    SubmissionStatus.PENDING_REVIEW.value,
}


class ReviewDecision(BaseModel):
    note: str | None = Field(default=None, max_length=500)


def _base_url() -> str:
    return get_settings().base_url.rstrip("/")


def _invoice_item(invoice: Invoice) -> dict:
    return {
        "invoice_number": invoice.invoice_number,
        "client_name": invoice.client_name,
        "description": invoice.description,
        "status": invoice.status,
        "amount_poisha": invoice.amount_poisha,
        "amount_bdt": f"{invoice.amount_poisha / 100:.2f}",
        "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
        "updated_at": invoice.updated_at.isoformat() if invoice.updated_at else None,
        "pay_url": f"{_base_url()}/i/{invoice.public_token}",
    }


def _review_item(submission: PaymentSubmission) -> dict:
    invoice = submission.invoice
    account = submission.payment_account
    return {
        "submission_id": submission.id,
        "invoice_number": invoice.invoice_number if invoice else None,
        "invoice_status": invoice.status if invoice else None,
        "client_name": invoice.client_name if invoice else None,
        "amount_poisha": submission.amount_poisha,
        "amount_bdt": f"{submission.amount_poisha / 100:.2f}",
        "provider": account.provider if account else "other",
        "provider_label": PROVIDER_LABELS.get(
            account.provider if account else "other",
            "Wallet",
        ),
        "sender_number": submission.sender_number,
        "transaction_id": submission.transaction_id,
        "review_note": submission.review_note,
        "submitted_at": (
            submission.created_at.isoformat() if submission.created_at else None
        ),
    }


@router.get("/overview")
def overview(
    device: Device = Depends(require_device),
    db: Session = Depends(get_db),
) -> dict:
    device.last_seen_at = datetime.now(timezone.utc)

    count_rows = db.execute(
        select(Invoice.status, func.count()).group_by(Invoice.status)
    ).all()
    counts = {status: count for status, count in count_rows}

    outstanding = db.scalar(
        select(func.coalesce(func.sum(Invoice.amount_poisha), 0)).where(
            Invoice.status.in_(OPEN_STATUSES)
        )
    ) or 0

    reviews = list(
        db.scalars(
            select(PaymentSubmission)
            .where(PaymentSubmission.status.in_(REVIEW_STATUSES))
            .order_by(PaymentSubmission.created_at.desc())
            .limit(50)
        )
    )
    invoices = list(
        db.scalars(select(Invoice).order_by(Invoice.id.desc()).limit(50))
    )

    db.commit()

    return {
        "server_time": datetime.now(timezone.utc).isoformat(),
        "counts": counts,
        "outstanding_poisha": int(outstanding),
        "outstanding_bdt": f"{int(outstanding) / 100:.2f}",
        "reviews": [_review_item(item) for item in reviews],
        "invoices": [_invoice_item(item) for item in invoices],
    }


def _decision(
    db: Session,
    device: Device,
    submission_id: int,
    *,
    approve: bool,
    note: str | None,
) -> dict:
    submission = db.get(PaymentSubmission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="Submission not found.")

    actor = f"device:{device.name}"[:255]
    try:
        if approve:
            approve_submission(db, submission, actor=actor, note=note)
        else:
            reject_submission(db, submission, actor=actor, note=note)
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    db.refresh(submission)
    invoice = submission.invoice
    return {
        "submission_id": submission.id,
        "submission_status": submission.status,
        "invoice_number": invoice.invoice_number if invoice else None,
        "invoice_status": invoice.status if invoice else None,
    }


@router.post("/reviews/{submission_id}/approve")
def approve_review(
    submission_id: int,
    payload: ReviewDecision | None = None,
    device: Device = Depends(require_device),
    db: Session = Depends(get_db),
) -> dict:
    return _decision(
        db,
        device,
        submission_id,
        approve=True,
        note=payload.note if payload else None,
    )


@router.post("/reviews/{submission_id}/reject")
def reject_review(
    submission_id: int,
    payload: ReviewDecision | None = None,
    device: Device = Depends(require_device),
    db: Session = Depends(get_db),
) -> dict:
    return _decision(
        db,
        device,
        submission_id,
        approve=False,
        note=payload.note if payload else None,
    )
