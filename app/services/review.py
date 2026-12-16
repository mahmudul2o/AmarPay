from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, Invoice, LedgerEntry, PaymentSubmission
from app.models.enums import InvoiceStatus, SubmissionStatus


def record_audit(
    db: Session,
    *,
    actor: str,
    action: str,
    target_type: str,
    target_id: str | int | None = None,
    detail: str | None = None,
    ip: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor=actor,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        detail=detail,
        ip=ip,
    )
    db.add(entry)
    return entry


def approve_submission(
    db: Session,
    submission: PaymentSubmission,
    *,
    actor: str,
    note: str | None = None,
    ip: str | None = None,
) -> None:
    invoice = db.get(Invoice, submission.invoice_id)
    if invoice is None:
        raise ValueError("The invoice for this submission no longer exists.")
    if invoice.status == InvoiceStatus.PAID.value:
        raise ValueError("This invoice is already paid.")
    if invoice.status == InvoiceStatus.CANCELLED.value:
        raise ValueError("This invoice is cancelled.")
    if submission.status not in {
        SubmissionStatus.PENDING.value,
        SubmissionStatus.PENDING_REVIEW.value,
    }:
        raise ValueError("This submission is not waiting for a decision.")

    existing = db.scalar(
        select(LedgerEntry).where(
            LedgerEntry.submission_id == submission.id,
            LedgerEntry.entry_type == "charge",
        )
    )
    if existing is None:
        db.add(
            LedgerEntry(
                invoice_id=invoice.id,
                submission_id=submission.id,
                entry_type="charge",
                amount_poisha=invoice.amount_poisha,
                currency=invoice.currency,
                description=f"Payment for {invoice.invoice_number} (manual approval)",
            )
        )

    submission.status = SubmissionStatus.APPROVED.value
    submission.reviewed_at = datetime.now(timezone.utc)
    submission.review_note = note or "Approved manually by the owner."
    invoice.status = InvoiceStatus.PAID.value

    record_audit(
        db,
        actor=actor,
        action="submission.approved",
        target_type="payment_submission",
        target_id=submission.id,
        detail=f"{invoice.invoice_number} · {submission.transaction_id} · {invoice.amount_poisha} poisha",
        ip=ip,
    )
    db.flush()


def reject_submission(
    db: Session,
    submission: PaymentSubmission,
    *,
    actor: str,
    note: str | None = None,
    ip: str | None = None,
) -> None:
    invoice = db.get(Invoice, submission.invoice_id)
    if invoice is None:
        raise ValueError("The invoice for this submission no longer exists.")
    if submission.status not in {
        SubmissionStatus.PENDING.value,
        SubmissionStatus.PENDING_REVIEW.value,
    }:
        raise ValueError("This submission is not waiting for a decision.")

    submission.status = SubmissionStatus.REJECTED.value
    submission.reviewed_at = datetime.now(timezone.utc)
    submission.review_note = note or "Rejected by the owner."

    if invoice.status not in {InvoiceStatus.PAID.value, InvoiceStatus.CANCELLED.value}:
        invoice.status = InvoiceStatus.AWAITING_PAYMENT.value

    record_audit(
        db,
        actor=actor,
        action="submission.rejected",
        target_type="payment_submission",
        target_id=submission.id,
        detail=f"{invoice.invoice_number} · {submission.transaction_id}",
        ip=ip,
    )
    db.flush()
