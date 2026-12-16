from __future__ import annotations

from datetime import date, datetime, time, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.auth import require_device
from app.core.config import get_settings
from app.db.session import get_db
from app.models import (
    Device,
    Invoice,
    LedgerEntry,
    PaymentSubmission,
    SmsEvent,
)
from app.models.enums import (
    PROVIDER_LABELS,
    InvoiceStatus,
    SmsMatchStatus,
    SubmissionStatus,
)
from app.schemas.api import InvoiceCreateRequest
from app.services.balances import assess_submission_balance
from app.services.invoices import create_invoice, parse_amount
from app.services.review import (
    approve_submission,
    record_audit,
    record_manual_payment,
    reject_submission,
)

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

UNMATCHED_STATUSES = {
    SmsMatchStatus.UNMATCHED.value,
    SmsMatchStatus.AMBIGUOUS.value,
}

MANUAL_METHODS = {"cash", "bank", "wallet", "other"}


class ReviewDecision(BaseModel):
    note: str | None = Field(default=None, max_length=500)
    sync_balance: bool | None = None


class ManualPayment(BaseModel):
    method: str = Field(default="cash", max_length=20)
    reference: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=300)


def _base_url() -> str:
    return get_settings().base_url.rstrip("/")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _invoice_item(invoice: Invoice) -> dict:
    return {
        "invoice_number": invoice.invoice_number,
        "client_name": invoice.client_name,
        "description": invoice.description,
        "status": invoice.status,
        "amount_poisha": invoice.amount_poisha,
        "amount_bdt": f"{invoice.amount_poisha / 100:.2f}",
        "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
        "notes": invoice.notes,
        "redirect_url": invoice.redirect_url,
        "payment_expires_at": _iso(invoice.payment_expires_at),
        "updated_at": _iso(invoice.updated_at),
        "pay_url": f"{_base_url()}/i/{invoice.public_token}",
    }


def _event_item(event: SmsEvent) -> dict:
    return {
        "event_id": event.id,
        "provider": event.provider,
        "provider_label": PROVIDER_LABELS.get(event.provider, "Wallet"),
        "sender_id": event.sender_id,
        "transaction_id": event.transaction_id,
        "amount_poisha": event.amount_poisha,
        "amount_bdt": (
            f"{event.amount_poisha / 100:.2f}" if event.amount_poisha is not None else None
        ),
        "balance_poisha": event.balance_poisha,
        "balance_bdt": (
            f"{event.balance_poisha / 100:.2f}" if event.balance_poisha is not None else None
        ),
        "balance_before_poisha": event.balance_before_poisha,
        "balance_before_bdt": (
            f"{event.balance_before_poisha / 100:.2f}"
            if event.balance_before_poisha is not None
            else None
        ),
        "sender_number": event.sender_number,
        "received_at": _iso(event.received_at),
        "parse_status": event.parse_status,
        "match_status": event.match_status,
        "match_note": event.match_note,
        "matched_submission_id": event.matched_submission_id,
    }


def _evidence(
    db: Session, submission: PaymentSubmission, invoice: Invoice | None
) -> dict:
    """The server-side facts behind a submission, for the review card."""

    events = list(
        db.scalars(
            select(SmsEvent)
            .where(SmsEvent.transaction_id == submission.transaction_id)
            .order_by(SmsEvent.received_at.desc(), SmsEvent.id.desc())
        )
    )
    latest = events[0] if events else None
    difference = (
        submission.amount_poisha - invoice.amount_poisha if invoice is not None else None
    )
    assessment = assess_submission_balance(db, submission)
    return {
        "sms_found": latest is not None,
        "sms": _event_item(latest) if latest else None,
        "sms_count": len(events),
        "submitted_amount_poisha": submission.amount_poisha,
        "invoice_amount_poisha": invoice.amount_poisha if invoice is not None else None,
        "amount_difference_poisha": difference,
        "amount_difference_bdt": (
            f"{difference / 100:.2f}" if difference not in (None, 0) else None
        ),
        "sender_matches": (
            None
            if latest is None
            or not latest.sender_number
            or not submission.sender_number
            else latest.sender_number == submission.sender_number
        ),
        "balance_mismatch": assessment.needs_prompt,
        "balance_reason": assessment.reason,
        "current_balance_bdt": (
            f"{assessment.current_balance_poisha / 100:.2f}"
            if assessment.current_balance_poisha is not None
            else None
        ),
        "target_balance_bdt": (
            f"{assessment.target_balance_poisha / 100:.2f}"
            if assessment.target_balance_poisha is not None
            else None
        ),
    }


def _review_item(db: Session, submission: PaymentSubmission) -> dict:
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
        "submitted_at": _iso(submission.created_at),
        "evidence": _evidence(db, submission, invoice),
    }


def _invoice_filter(status: str | None) -> tuple[str, ...] | None:
    if not status or status == "all":
        return None
    if status == "open":
        return tuple(OPEN_STATUSES)
    allowed = {member.value for member in InvoiceStatus}
    if status not in allowed:
        raise HTTPException(status_code=400, detail="Unknown invoice status filter.")
    return (status,)


def _unmatched_events(db: Session, limit: int) -> list[SmsEvent]:
    """Wallet credits that matched nothing and are not already accounted for."""

    # A manual approval or a queued submission explains the SMS; only genuinely
    # unexplained money should stay on the owner's radar.
    handled = (
        select(PaymentSubmission.id)
        .where(
            PaymentSubmission.transaction_id == SmsEvent.transaction_id,
            PaymentSubmission.status.in_(
                [
                    SubmissionStatus.APPROVED.value,
                    SubmissionStatus.PENDING.value,
                    SubmissionStatus.PENDING_REVIEW.value,
                ]
            ),
        )
        .exists()
    )
    return list(
        db.scalars(
            select(SmsEvent)
            .where(
                SmsEvent.match_status.in_(tuple(UNMATCHED_STATUSES)),
                SmsEvent.transaction_id.is_not(None),
                SmsEvent.matched_invoice_id.is_(None),
                ~handled,
            )
            .order_by(SmsEvent.received_at.desc(), SmsEvent.id.desc())
            .limit(limit)
        )
    )


def _today_bounds() -> tuple[datetime, datetime]:
    today = date.today()
    start = datetime.combine(today, time.min, tzinfo=timezone.utc)
    return start, start.replace(hour=23, minute=59, second=59, microsecond=999999)


def _summary(db: Session) -> dict:
    start, end = _today_bounds()
    collected_today = db.scalar(
        select(func.coalesce(func.sum(LedgerEntry.amount_poisha), 0)).where(
            LedgerEntry.entry_type == "charge",
            LedgerEntry.created_at >= start,
            LedgerEntry.created_at <= end,
        )
    ) or 0
    awaiting = db.scalar(
        select(func.count())
        .select_from(Invoice)
        .where(Invoice.status.in_(tuple(OPEN_STATUSES)))
    ) or 0
    return {
        "collected_today_poisha": int(collected_today),
        "collected_today_bdt": f"{int(collected_today) / 100:.2f}",
        "awaiting_count": int(awaiting),
        "unmatched_count": len(_unmatched_events(db, 50)),
    }


def _invoice_search_filter(query: str | None):
    cleaned = (query or "").strip().lower()
    if not cleaned:
        return None
    escaped = cleaned.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    return or_(
        func.lower(Invoice.invoice_number).like(pattern, escape="\\"),
        func.lower(Invoice.client_name).like(pattern, escape="\\"),
        func.lower(Invoice.description).like(pattern, escape="\\"),
    )


@router.get("/overview")
def overview(
    status: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    before_id: int | None = Query(default=None, ge=1),
    device: Device = Depends(require_device),
    db: Session = Depends(get_db),
) -> dict:
    device.last_seen_at = datetime.now(timezone.utc)

    count_rows = db.execute(
        select(Invoice.status, func.count()).group_by(Invoice.status)
    ).all()
    counts = {status_: count for status_, count in count_rows}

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

    statuses = _invoice_filter(status)
    search_filter = _invoice_search_filter(q)
    filters = []
    if statuses is not None:
        filters.append(Invoice.status.in_(statuses))
    if search_filter is not None:
        filters.append(search_filter)

    invoice_query = select(Invoice).order_by(Invoice.id.desc())
    for clause in filters:
        invoice_query = invoice_query.where(clause)
    if before_id is not None:
        invoice_query = invoice_query.where(Invoice.id < before_id)
    invoices = list(db.scalars(invoice_query.limit(limit)))
    more = False
    if len(invoices) == limit:
        count_query = select(func.count()).select_from(Invoice)
        for clause in filters:
            count_query = count_query.where(clause)
        count_query = count_query.where(Invoice.id < invoices[-1].id)
        more = (db.scalar(count_query) or 0) > 0

    unmatched = _unmatched_events(db, 10)

    db.commit()

    return {
        "server_time": datetime.now(timezone.utc).isoformat(),
        "counts": counts,
        "outstanding_poisha": int(outstanding),
        "outstanding_bdt": f"{int(outstanding) / 100:.2f}",
        "summary": _summary(db),
        "reviews": [_review_item(db, item) for item in reviews],
        "unmatched": [_event_item(item) for item in unmatched],
        "invoices": [_invoice_item(item) for item in invoices],
        "has_more": more,
        "next_before_id": invoices[-1].id if invoices and more else None,
    }


@router.get("/invoices/{invoice_number}")
def invoice_detail(
    invoice_number: str,
    _device: Device = Depends(require_device),
    db: Session = Depends(get_db),
) -> dict:
    invoice = db.scalar(select(Invoice).where(Invoice.invoice_number == invoice_number))
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    submissions = sorted(
        invoice.submissions, key=lambda item: item.created_at, reverse=True
    )
    transaction_ids = [item.transaction_id for item in submissions if item.transaction_id]
    event_filters = [SmsEvent.matched_invoice_id == invoice.id]
    if transaction_ids:
        event_filters.append(SmsEvent.transaction_id.in_(transaction_ids))
    events = list(
        db.scalars(
            select(SmsEvent)
            .where(or_(*event_filters))
            .order_by(SmsEvent.received_at.desc(), SmsEvent.id.desc())
        )
    )

    manual = list(
        db.scalars(
            select(LedgerEntry)
            .where(
                LedgerEntry.invoice_id == invoice.id,
                LedgerEntry.submission_id.is_(None),
            )
            .order_by(LedgerEntry.id.desc())
        )
    )

    return {
        "invoice": {
            **_invoice_item(invoice),
            "client_email": invoice.client_email,
            "client_phone": invoice.client_phone,
            "currency": invoice.currency,
            "created_at": _iso(invoice.created_at),
            "submissions": [
                {
                    "submission_id": item.id,
                    "status": item.status,
                    "transaction_id": item.transaction_id,
                    "sender_number": item.sender_number,
                    "amount_poisha": item.amount_poisha,
                    "amount_bdt": f"{item.amount_poisha / 100:.2f}",
                    "provider": (
                        item.payment_account.provider if item.payment_account else "other"
                    ),
                    "review_note": item.review_note,
                    "created_at": _iso(item.created_at),
                    "reviewed_at": _iso(item.reviewed_at),
                }
                for item in submissions
            ],
            "manual_payments": [
                {
                    "entry_id": entry.id,
                    "amount_poisha": entry.amount_poisha,
                    "description": entry.description,
                    "created_at": _iso(entry.created_at),
                }
                for entry in manual
            ],
        },
        "sms_events": [_event_item(item) for item in events],
    }


@router.post("/invoices/{invoice_number}/cancel")
def cancel_invoice_from_phone(
    invoice_number: str,
    device: Device = Depends(require_device),
    db: Session = Depends(get_db),
) -> dict:
    invoice = db.scalar(select(Invoice).where(Invoice.invoice_number == invoice_number))
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if invoice.status == InvoiceStatus.PAID.value:
        raise HTTPException(status_code=409, detail="A paid invoice cannot be cancelled.")

    if invoice.status != InvoiceStatus.CANCELLED.value:
        invoice.status = InvoiceStatus.CANCELLED.value
        actor = f"device:{device.name}"[:255]
        record_audit(
            db,
            actor=actor,
            action="invoice.cancelled_from_phone",
            target_type="invoice",
            target_id=invoice.id,
            detail=invoice.invoice_number,
        )
        db.commit()
        db.refresh(invoice)

    return {
        "invoice_number": invoice.invoice_number,
        "invoice_status": invoice.status,
    }


@router.post("/invoices/{invoice_number}/manual-payment")
def record_manual_payment_from_phone(
    invoice_number: str,
    payload: ManualPayment,
    device: Device = Depends(require_device),
    db: Session = Depends(get_db),
) -> dict:
    invoice = db.scalar(select(Invoice).where(Invoice.invoice_number == invoice_number))
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    method = payload.method.strip().lower()
    if method not in MANUAL_METHODS:
        raise HTTPException(status_code=400, detail="Unknown payment method.")

    actor = f"device:{device.name}"[:255]
    try:
        record_manual_payment(
            db,
            invoice,
            actor=actor,
            amount_poisha=invoice.amount_poisha,
            method=method,
            reference=(payload.reference or "").strip() or None,
            note=(payload.note or "").strip() or None,
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return {
        "invoice_number": invoice.invoice_number,
        "invoice_status": invoice.status,
        "recorded_by": actor,
    }


@router.post("/invoices", status_code=201)
def create_invoice_from_phone(
    payload: InvoiceCreateRequest,
    device: Device = Depends(require_device),
    db: Session = Depends(get_db),
) -> dict:
    if (payload.amount is None) == (payload.amount_poisha is None):
        raise HTTPException(
            status_code=422,
            detail="Send exactly one of amount (BDT) or amount_poisha.",
        )

    if payload.amount is not None:
        try:
            amount_poisha = parse_amount(payload.amount)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    else:
        assert payload.amount_poisha is not None
        amount_poisha = payload.amount_poisha

    try:
        invoice = create_invoice(
            db,
            client_name=payload.client_name,
            description=payload.description,
            amount_poisha=amount_poisha,
            client_email=payload.client_email.strip() if payload.client_email else None,
            client_phone=payload.client_phone.strip() if payload.client_phone else None,
            due_date=payload.due_date,
            notes=payload.notes.strip() if payload.notes else None,
            redirect_url=payload.redirect_url,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
    actor = f"device:{device.name}"[:255]
    record_audit(
        db,
        actor=actor,
        action="invoice.created_from_phone",
        target_type="invoice",
        target_id=invoice.id,
        detail=f"{invoice.invoice_number} · {invoice.amount_poisha} poisha",
    )
    db.commit()
    db.refresh(invoice)
    return _invoice_item(invoice)


def _decision(
    db: Session,
    device: Device,
    submission_id: int,
    *,
    approve: bool,
    note: str | None,
    sync_balance: bool | None = None,
) -> dict:
    submission = db.get(PaymentSubmission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="Submission not found.")

    actor = f"device:{device.name}"[:255]
    try:
        if approve:
            approve_submission(
                db, submission, actor=actor, note=note, sync_balance=sync_balance
            )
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
        sync_balance=payload.sync_balance if payload else None,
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
