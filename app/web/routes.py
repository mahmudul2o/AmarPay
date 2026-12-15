from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import (
    format_bdt,
    mask_transaction_id,
    normalize_bd_phone,
    normalize_transaction_id,
)
from app.db.session import get_db
from app.models import PaymentAccount, PaymentSubmission
from app.models.enums import PROVIDER_LABELS, InvoiceStatus, SubmissionStatus
from app.services.invoices import (
    get_active_accounts,
    get_invoice_by_token,
    get_latest_submission,
)
from app.services.matching import match_submission

BASE_DIR = Path(__file__).resolve().parent.parent
router = APIRouter(tags=["web"])
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _status_label(value: str) -> str:
    return (value or "").replace("_", " ").title()


def _provider_label(value: str) -> str:
    return PROVIDER_LABELS.get((value or "").lower(), (value or "Wallet").title())


templates.env.filters["bdt"] = format_bdt
templates.env.filters["status_label"] = _status_label
templates.env.filters["provider_label"] = _provider_label
templates.env.filters["mask_trx"] = mask_transaction_id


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
    sender_number: str = Form(...),
    transaction_id: str = Form(...),
    db: Session = Depends(get_db),
):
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
        sender = normalize_bd_phone(sender_number)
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
