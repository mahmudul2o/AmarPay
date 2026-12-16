from __future__ import annotations

import time
from datetime import date

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import (
    normalize_bd_phone,
    normalize_transaction_id,
)
from app.db.session import get_db
from app.models import LedgerEntry, PaymentAccount, PaymentSubmission
from app.models.enums import InvoiceStatus, SubmissionStatus
from app.services.invoices import (
    get_active_accounts,
    get_invoice_by_token,
    get_latest_submission,
)
from app.services.matching import match_submission
from app.web.templating import templates

router = APIRouter(tags=["web"])

PAYMENT_RATE_LIMIT = 10
PAYMENT_RATE_WINDOW = 60
_payment_attempts: dict[str, list[float]] = {}


def _payment_rate_limited(client_ip: str | None) -> bool:
    if not client_ip:
        return False
    now = time.time()
    key = f"pay:{client_ip}"
    stamps = [
        s for s in _payment_attempts.get(key, []) if now - s < PAYMENT_RATE_WINDOW
    ]
    _payment_attempts[key] = stamps
    if len(stamps) >= PAYMENT_RATE_LIMIT:
        return True
    stamps.append(now)
    _payment_attempts[key] = stamps
    return False


def _render_not_found(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="404.html",
        context={"request": request},
        status_code=404,
    )


@router.get("/")
def landing(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="landing.html",
        context={"request": request},
    )


@router.get("/i/{token}")
def view_invoice(
    request: Request,
    token: str,
    submitted: int = 0,
    db: Session = Depends(get_db),
):
    invoice = get_invoice_by_token(db, token)
    if invoice is None:
        return _render_not_found(request)

    if invoice.status in {InvoiceStatus.DRAFT.value, InvoiceStatus.SENT.value}:
        invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
        db.commit()

    if (
        invoice.due_date
        and invoice.due_date < date.today()
        and invoice.status == InvoiceStatus.AWAITING_PAYMENT.value
    ):
        invoice.status = InvoiceStatus.OVERDUE.value
        db.commit()

    context = {
        "request": request,
        "invoice": invoice,
        "accounts": get_active_accounts(db),
        "latest_submission": get_latest_submission(db, invoice.id),
        "just_submitted": bool(submitted),
    }
    return templates.TemplateResponse(request=request, name="invoice.html", context=context)


@router.get("/i/{token}/status")
def invoice_status(token: str, db: Session = Depends(get_db)):
    invoice = get_invoice_by_token(db, token)
    if invoice is None:
        return JSONResponse(
            {"status": "not_found"},
            status_code=404,
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(
        {"status": invoice.status},
        headers={"Cache-Control": "no-store"},
    )


@router.get("/i/{token}/receipt")
def view_receipt(
    request: Request,
    token: str,
    db: Session = Depends(get_db),
):
    invoice = get_invoice_by_token(db, token)
    if invoice is None:
        return _render_not_found(request)

    if invoice.status != InvoiceStatus.PAID.value:
        return RedirectResponse(url=f"/i/{invoice.public_token}", status_code=303)

    charge = db.scalar(
        select(LedgerEntry)
        .where(
            LedgerEntry.invoice_id == invoice.id,
            LedgerEntry.entry_type == "charge",
        )
        .order_by(LedgerEntry.id.desc())
        .limit(1)
    )
    submission = (
        db.get(PaymentSubmission, charge.submission_id)
        if charge and charge.submission_id
        else None
    )
    context = {
        "request": request,
        "invoice": invoice,
        "charge": charge,
        "submission": submission,
        "account": submission.payment_account if submission else None,
        "paid_at": charge.created_at if charge else invoice.updated_at,
    }
    return templates.TemplateResponse(request=request, name="receipt.html", context=context)


@router.get("/i/{token}/pay/{account_id}")
def payment_page(
    request: Request,
    token: str,
    account_id: int,
    db: Session = Depends(get_db),
):
    invoice = get_invoice_by_token(db, token)
    if invoice is None:
        return _render_not_found(request)

    account = db.get(PaymentAccount, account_id)
    if account is None or not account.active:
        return _render_not_found(request)

    if invoice.status in {InvoiceStatus.PAID.value, InvoiceStatus.CANCELLED.value}:
        return RedirectResponse(url=f"/i/{invoice.public_token}", status_code=303)

    context = {
        "request": request,
        "invoice": invoice,
        "account": account,
        "form": {"sender_number": "", "transaction_id": ""},
        "error": None,
    }
    return templates.TemplateResponse(request=request, name="pay.html", context=context)


@router.post("/i/{token}/pay/{account_id}")
def submit_payment(
    request: Request,
    token: str,
    account_id: int,
    sender_number: str = Form(""),
    transaction_id: str = Form(...),
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client else None
    if _payment_rate_limited(client_ip):
        return JSONResponse(
            {"detail": "Too many payment attempts. Please try again later."},
            status_code=429,
        )

    invoice = get_invoice_by_token(db, token)
    if invoice is None:
        return _render_not_found(request)

    account = db.get(PaymentAccount, account_id)
    if account is None or not account.active:
        return _render_not_found(request)

    if invoice.status == InvoiceStatus.PAID.value:
        return RedirectResponse(url=f"/i/{invoice.public_token}", status_code=303)

    if invoice.status == InvoiceStatus.CANCELLED.value:
        return templates.TemplateResponse(
            request=request,
            name="pay.html",
            context={
                "request": request,
                "invoice": invoice,
                "account": account,
                "form": {"sender_number": sender_number, "transaction_id": transaction_id},
                "error": "This invoice is cancelled and cannot receive a payment.",
            },
            status_code=400,
        )

    try:
        # The public form only asks for the TrxID. A sender number is still
        # accepted from older clients and the API when it is supplied.
        sender = normalize_bd_phone(sender_number) if sender_number.strip() else ""
        trx = normalize_transaction_id(transaction_id)
    except ValueError as exc:
        return templates.TemplateResponse(
            request=request,
            name="pay.html",
            context={
                "request": request,
                "invoice": invoice,
                "account": account,
                "form": {"sender_number": sender_number, "transaction_id": transaction_id},
                "error": str(exc),
            },
            status_code=400,
        )

    duplicate = db.scalar(
        select(PaymentSubmission).where(
            PaymentSubmission.payment_account_id == account.id,
            PaymentSubmission.transaction_id == trx,
        )
    )
    if duplicate is not None:
        return templates.TemplateResponse(
            request=request,
            name="pay.html",
            context={
                "request": request,
                "invoice": invoice,
                "account": account,
                "form": {"sender_number": sender, "transaction_id": trx},
                "error": "This transaction ID was already submitted for this wallet.",
            },
            status_code=400,
        )

    submission = PaymentSubmission(
        invoice_id=invoice.id,
        payment_account_id=account.id,
        sender_number=sender,
        transaction_id=trx,
        amount_poisha=invoice.amount_poisha,
        status=SubmissionStatus.PENDING.value,
    )
    invoice.status = InvoiceStatus.PAYMENT_SUBMITTED.value
    db.add(submission)
    try:
        db.flush()
        match_submission(db, submission)
        db.commit()
    except IntegrityError:
        db.rollback()
        return templates.TemplateResponse(
            request=request,
            name="pay.html",
            context={
                "request": request,
                "invoice": invoice,
                "account": account,
                "form": {"sender_number": sender, "transaction_id": trx},
                "error": "This transaction ID was already submitted. Please check it and try again.",
            },
            status_code=400,
        )

    return RedirectResponse(
        url=f"/i/{invoice.public_token}?submitted=1",
        status_code=303,
    )
