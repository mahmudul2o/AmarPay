from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Invoice, LedgerEntry, PaymentSubmission, SmsEvent
from app.models.enums import (
    InvoiceStatus,
    SmsMatchStatus,
    SmsParseStatus,
    SubmissionStatus,
)
from app.services.balances import format_poisha, verify_credit
from app.services.email import send_email
from app.services.settings_store import (
    amount_tolerance_poisha,
    auto_approve_enabled,
    balance_verify_enabled,
)

settings = get_settings()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _phone_matches(submission_number: str | None, sms_number: str | None) -> bool:
    if not submission_number or not sms_number:
        return True
    return submission_number == sms_number


def _evaluate(
    db: Session, submission: PaymentSubmission, sms_event: SmsEvent
) -> tuple[str, str]:
    invoice = db.get(Invoice, submission.invoice_id)
    account = submission.payment_account
    if invoice is None or account is None:
        return SmsMatchStatus.UNMATCHED.value, "Invoice or payment account is missing."

    if sms_event.amount_poisha is None:
        return SmsMatchStatus.UNMATCHED.value, "SMS has no amount."

    if invoice.status == InvoiceStatus.PAID.value:
        return "already_paid", "This invoice is already paid."

    if invoice.status not in {
        InvoiceStatus.AWAITING_PAYMENT.value,
        InvoiceStatus.PAYMENT_SUBMITTED.value,
        InvoiceStatus.PENDING_REVIEW.value,
    }:
        return SmsMatchStatus.UNMATCHED.value, "Invoice is not awaiting payment."

    if sms_event.transaction_id != submission.transaction_id:
        return SmsMatchStatus.UNMATCHED.value, "Transaction IDs do not match."

    tolerance = amount_tolerance_poisha(db)
    submitted_delta = sms_event.amount_poisha - submission.amount_poisha
    invoice_delta = sms_event.amount_poisha - invoice.amount_poisha
    if abs(submitted_delta) > tolerance:
        return SmsMatchStatus.UNMATCHED.value, "SMS amount does not match the submitted amount."
    if abs(invoice_delta) > tolerance:
        return SmsMatchStatus.UNMATCHED.value, "SMS amount does not match the invoice amount."

    if submitted_delta != 0 or invoice_delta != 0:
        # The tolerance is a review window, never an approval rule: a different
        # amount has to be checked by the owner before the invoice is paid.
        return "pending_review", (
            f"Amount differs: wallet SMS says {format_poisha(sms_event.amount_poisha)}, "
            f"invoice is {format_poisha(invoice.amount_poisha)} "
            f"(difference {format_poisha(abs(invoice_delta))}). "
            "Approve by hand only after checking the wallet statement."
        )

    if sms_event.provider != account.provider:
        return SmsMatchStatus.UNMATCHED.value, "Wallet provider does not match."

    if not _phone_matches(submission.sender_number, sms_event.sender_number):
        return SmsMatchStatus.UNMATCHED.value, "Sender number does not match."

    if sms_event.received_at:
        age = datetime.now(timezone.utc) - _as_utc(sms_event.received_at)
        if age > timedelta(minutes=settings.sms_max_age_minutes):
            return SmsMatchStatus.UNMATCHED.value, "SMS is older than the allowed window."

    match_note = "Transaction ID, amount, wallet, and sender matched."

    # The wallet's own balance is the strongest signal we have: a real credit
    # must move the balance by the invoice amount. It is opt-in because
    # it needs complete wallet SMS forwarding.
    if balance_verify_enabled(db):
        check = verify_credit(sms_event, account, invoice.amount_poisha)
        if not check.ok:
            return "pending_review", check.note
        match_note = "Transaction ID, amount, wallet, sender, and balance matched."

    if not auto_approve_enabled(db):
        return "pending_review", "Auto-approval is disabled."

    # The transaction ID is unique per payment account, so an approved duplicate
    # cannot silently pay a second invoice.
    existing_ledger = db.scalar(
        select(LedgerEntry).where(
            LedgerEntry.submission_id == submission.id,
            LedgerEntry.entry_type == "charge",
        )
    )
    if existing_ledger is None:
        db.add(
            LedgerEntry(
                invoice_id=invoice.id,
                submission_id=submission.id,
                entry_type="charge",
                amount_poisha=invoice.amount_poisha,
                currency=invoice.currency,
                description=f"Payment for {invoice.invoice_number}",
            )
        )

    submission.status = SubmissionStatus.APPROVED.value
    submission.review_note = f"Auto-approved. {match_note}"
    submission.reviewed_at = datetime.now(timezone.utc)
    invoice.status = InvoiceStatus.PAID.value
    sms_event.match_status = SmsMatchStatus.MATCHED.value
    sms_event.match_note = match_note
    sms_event.matched_submission_id = submission.id
    sms_event.matched_invoice_id = invoice.id
    return SmsMatchStatus.MATCHED.value, sms_event.match_note


def _mark_review(
    db: Session, submission: PaymentSubmission, sms_event: SmsEvent, note: str
) -> tuple[str, str]:
    submission.status = SubmissionStatus.PENDING_REVIEW.value
    submission.review_note = note
    invoice = db.get(Invoice, submission.invoice_id)
    if invoice and invoice.status != InvoiceStatus.PAID.value:
        invoice.status = InvoiceStatus.PENDING_REVIEW.value
    sms_event.match_status = SmsMatchStatus.UNMATCHED.value
    sms_event.match_note = note[:255]
    sms_event.matched_submission_id = None
    _notify_review_needed(invoice, submission, note)
    return "pending_review", note


def _notify_review_needed(
    invoice: Invoice | None, submission: PaymentSubmission, note: str
) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    if not settings.admin_email or not invoice:
        return
    send_email(
        settings.admin_email,
        f"AmarPay: payment needs review ({invoice.invoice_number})",
        (
            f"A payment for invoice {invoice.invoice_number} "
            f"({format_poisha(submission.amount_poisha)}) needs your review.\n"
            f"Reason: {note}\n"
            f"Review it at {settings.base_url}/admin/reviews\n"
        ),
    )


def evaluate_submission(
    db: Session, submission: PaymentSubmission, sms_event: SmsEvent
) -> tuple[str, str]:
    result, note = _evaluate(db, submission, sms_event)
    if result == SmsMatchStatus.MATCHED.value or result == "already_paid":
        return result, note
    if result == "pending_review":
        return _mark_review(db, submission, sms_event, note)
    return _mark_review(db, submission, sms_event, note)


def match_sms_event(db: Session, sms_event: SmsEvent) -> tuple[str, str]:
    if sms_event.match_status == SmsMatchStatus.MATCHED.value:
        return "matched", "SMS is already matched."
    if (
        sms_event.parse_status != SmsParseStatus.PARSED.value
        or not sms_event.transaction_id
        or not sms_event.amount_poisha
    ):
        return SmsMatchStatus.NOT_APPLICABLE.value, "SMS is not an incoming transaction."

    submissions = list(
        db.scalars(
            select(PaymentSubmission)
            .where(
                PaymentSubmission.transaction_id == sms_event.transaction_id,
                PaymentSubmission.status.in_(
                    [
                        SubmissionStatus.PENDING.value,
                        SubmissionStatus.PENDING_REVIEW.value,
                    ]
                ),
            )
            .with_for_update()
        )
    )

    if not submissions:
        sms_event.match_status = SmsMatchStatus.UNMATCHED.value
        sms_event.match_note = "No customer submission matches this transaction yet."
        return SmsMatchStatus.UNMATCHED.value, sms_event.match_note

    if len(submissions) > 1:
        sms_event.match_status = SmsMatchStatus.AMBIGUOUS.value
        sms_event.match_note = "More than one submission uses this transaction ID."
        return SmsMatchStatus.AMBIGUOUS.value, sms_event.match_note

    return evaluate_submission(db, submissions[0], sms_event)


def match_submission(db: Session, submission: PaymentSubmission) -> tuple[str, str]:
    events = list(
        db.scalars(
            select(SmsEvent)
            .where(
                SmsEvent.transaction_id == submission.transaction_id,
                SmsEvent.parse_status == SmsParseStatus.PARSED.value,
            )
            .order_by(SmsEvent.id.desc())
            .with_for_update()
        )
    )

    candidates = [event for event in events if event.match_status != SmsMatchStatus.MATCHED.value]
    if not candidates:
        invoice = db.get(Invoice, submission.invoice_id)
        if invoice and invoice.status == InvoiceStatus.AWAITING_PAYMENT.value:
            invoice.status = InvoiceStatus.PAYMENT_SUBMITTED.value
        return "pending", "Waiting for the wallet SMS."

    if len(candidates) > 1:
        submission.status = SubmissionStatus.PENDING_REVIEW.value
        submission.review_note = "Multiple SMS events match this transaction ID."
        invoice = db.get(Invoice, submission.invoice_id)
        if invoice and invoice.status != InvoiceStatus.PAID.value:
            invoice.status = InvoiceStatus.PENDING_REVIEW.value
        return "pending_review", submission.review_note

    return evaluate_submission(db, submission, candidates[0])
