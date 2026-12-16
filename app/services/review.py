from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AuditLog,
    Invoice,
    LedgerEntry,
    PaymentSubmission,
    SmsEvent,
)
from app.models.enums import InvoiceStatus, SubmissionStatus
from app.services.balances import (
    _as_utc,
    assess_submission_balance,
    format_poisha,
    set_account_balance,
)
from app.services.webhook_delivery import schedule_webhook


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
    sync_balance: bool | None = None,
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

    balance_detail = ""
    if sync_balance is not None and submission.payment_account is not None:
        account = submission.payment_account
        assessment = assess_submission_balance(db, submission)
        if sync_balance and assessment.target_balance_poisha is not None:
            set_account_balance(db, account, assessment.target_balance_poisha)
            balance_detail = f" · balance matched to {format_poisha(account.last_balance_poisha)}"
        elif not sync_balance and assessment.sms_event is not None:
            sms = assessment.sms_event
            if (
                sms.balance_poisha is not None
                and sms.balance_before_poisha is not None
                and account.last_balance_poisha == sms.balance_poisha
                and account.last_balance_at is not None
                and _as_utc(account.last_balance_at) == _as_utc(sms.received_at)
            ):
                set_account_balance(db, account, sms.balance_before_poisha)
                balance_detail = (
                    f" · balance kept at {format_poisha(account.last_balance_poisha)}"
                )

    submission.status = SubmissionStatus.APPROVED.value
    submission.reviewed_at = datetime.now(timezone.utc)
    submission.review_note = (note or "Approved manually by the owner.") + (
        f" ({balance_detail.lstrip(' ·')})" if balance_detail else ""
    )
    invoice.status = InvoiceStatus.PAID.value

    record_audit(
        db,
        actor=actor,
        action="submission.approved",
        target_type="payment_submission",
        target_id=submission.id,
        detail=f"{invoice.invoice_number} · {submission.transaction_id} · {invoice.amount_poisha} poisha{balance_detail}",
        ip=ip,
    )
    db.flush()

    schedule_webhook(db, invoice, merchant="poricroma")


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
        from app.services.invoices import PAYMENT_WINDOW

        invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
        invoice.payment_expires_at = datetime.now(timezone.utc) + PAYMENT_WINDOW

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


def record_manual_payment(
    db: Session,
    invoice: Invoice,
    *,
    actor: str,
    amount_poisha: int,
    method: str,
    reference: str | None = None,
    note: str | None = None,
    ip: str | None = None,
) -> LedgerEntry:
    """Settle an invoice when the money arrived without a usable SMS.

    This is the owner's escape hatch for cash, bank transfers, or a wallet
    notification that never reached the phone. It writes the same kind of
    ledger entry as an approved submission so reports stay consistent.
    """

    if invoice.status == InvoiceStatus.PAID.value:
        raise ValueError("This invoice is already paid.")
    if invoice.status == InvoiceStatus.CANCELLED.value:
        raise ValueError("This invoice is cancelled.")
    if amount_poisha != invoice.amount_poisha:
        raise ValueError("The recorded amount must match the invoice total.")

    now = datetime.now(timezone.utc)

    # A manual settlement supersedes any submission still waiting for a
    # decision, so the review queue does not keep an invoice that is paid.
    for submission in invoice.submissions:
        if submission.status in {
            SubmissionStatus.PENDING.value,
            SubmissionStatus.PENDING_REVIEW.value,
        }:
            submission.status = SubmissionStatus.REJECTED.value
            submission.reviewed_at = now
            submission.review_note = "Invoice settled manually by the owner."

    description = f"Manual payment for {invoice.invoice_number} ({method})"
    if reference:
        description += f" · ref {reference}"
    if note:
        description += f" · {note}"

    entry = LedgerEntry(
        invoice_id=invoice.id,
        submission_id=None,
        entry_type="charge",
        amount_poisha=invoice.amount_poisha,
        currency=invoice.currency,
        description=description[:255],
    )
    db.add(entry)
    invoice.status = InvoiceStatus.PAID.value

    # A wallet SMS that arrived before the invoice was settled by hand stays
    # "unmatched" forever otherwise, and the owner keeps chasing money that is
    # already in the bank. Link it with the reference when it is a TrxID.
    if reference:
        link = db.scalar(
            select(SmsEvent).where(
                func.upper(SmsEvent.transaction_id) == reference.strip().upper(),
                SmsEvent.match_status != "matched",
            )
        )
        if link is not None:
            link.matched_invoice_id = invoice.id
            link.matched_submission_id = None
            link.match_status = "matched"
            link.match_note = f"Linked to {invoice.invoice_number} by manual payment."

    record_audit(
        db,
        actor=actor,
        action="invoice.paid_manually",
        target_type="invoice",
        target_id=invoice.id,
        detail=f"{invoice.invoice_number} · {method} · {invoice.amount_poisha} poisha",
        ip=ip,
    )
    db.flush()
    schedule_webhook(db, invoice, merchant="poricroma")
    return entry
