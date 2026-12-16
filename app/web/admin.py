from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import (
    AdminSession,
    AdminUser,
    AuditLog,
    Device,
    Invoice,
    LedgerEntry,
    PaymentSubmission,
    SmsEvent,
)
from app.models.enums import InvoiceStatus, SmsMatchStatus, SubmissionStatus
from app.services.review import approve_submission, record_audit, reject_submission
from app.services.settings_store import (
    AUTO_APPROVE_KEY,
    auto_approve_enabled,
    auto_approve_source,
    set_setting,
)
from app.web.auth import (
    SESSION_COOKIE,
    authenticate,
    check_login_token,
    clear_login_failures,
    clear_session_cookie,
    create_session,
    issue_login_token,
    login_locked,
    record_login_failure,
    require_admin,
    resolve_session,
    set_session_cookie,
    verify_csrf,
)
from app.web.templating import templates

router = APIRouter(prefix="/admin", tags=["admin"])

OPEN_STATUSES = [
    InvoiceStatus.AWAITING_PAYMENT.value,
    InvoiceStatus.PAYMENT_SUBMITTED.value,
    InvoiceStatus.PENDING_REVIEW.value,
    InvoiceStatus.OVERDUE.value,
]


def _safe_next(value: str | None) -> str:
    if value and value.startswith("/admin") and not value.startswith("//"):
        return value
    return "/admin"


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _render_login(
    request: Request,
    *,
    error: str | None = None,
    next_url: str = "/admin",
    status_code: int = 200,
):
    return templates.TemplateResponse(
        request=request,
        name="admin/login.html",
        context={
            "request": request,
            "error": error,
            "next_url": next_url,
            "form_token": issue_login_token(),
        },
        status_code=status_code,
    )


@router.get("/login")
def login_page(request: Request, next: str = "/admin", db: Session = Depends(get_db)):
    if resolve_session(db, request.cookies.get(SESSION_COOKIE)) is not None:
        return RedirectResponse(url=_safe_next(next), status_code=303)
    return _render_login(request, next_url=_safe_next(next))


@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    next: str = Form("/admin"),
    form_token: str = Form(""),
    db: Session = Depends(get_db),
):
    next_url = _safe_next(next)
    ip = _client_ip(request)

    if not check_login_token(form_token):
        return _render_login(
            request, error="This sign-in form expired. Please try again.", next_url=next_url
        )
    if login_locked(email, ip):
        return _render_login(
            request,
            error="Too many failed attempts. Wait 15 minutes and try again.",
            next_url=next_url,
            status_code=429,
        )

    user = authenticate(db, email, password)
    if user is None:
        record_login_failure(email, ip)
        return _render_login(
            request,
            error="Email or password is incorrect.",
            next_url=next_url,
            status_code=400,
        )

    clear_login_failures(email, ip)
    _session, raw_token = create_session(db, user, request)
    record_audit(
        db,
        actor=user.email,
        action="admin.login",
        target_type="admin_user",
        target_id=user.id,
        ip=ip,
    )
    db.commit()

    response = RedirectResponse(url=next_url, status_code=303)
    set_session_cookie(response, request, raw_token)
    return response


@router.post("/logout")
def logout(
    request: Request,
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    session: AdminSession | None = getattr(request.state, "admin_session", None)
    if session is not None:
        session.revoked = True
        record_audit(
            db,
            actor=admin.email,
            action="admin.logout",
            target_type="admin_session",
            target_id=session.id,
            ip=_client_ip(request),
        )
        db.commit()
    response = RedirectResponse(url="/admin/login", status_code=303)
    clear_session_cookie(response)
    return response


@router.get("")
def dashboard(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    outstanding = db.scalar(
        select(func.coalesce(func.sum(Invoice.amount_poisha), 0)).where(
            Invoice.status.in_(OPEN_STATUSES)
        )
    )
    paid_total = db.scalar(
        select(func.coalesce(func.sum(Invoice.amount_poisha), 0)).where(
            Invoice.status == InvoiceStatus.PAID.value
        )
    )
    paid_count = db.scalar(
        select(func.count())
        .select_from(Invoice)
        .where(Invoice.status == InvoiceStatus.PAID.value)
    )
    review_count = db.scalar(
        select(func.count())
        .select_from(PaymentSubmission)
        .where(PaymentSubmission.status == SubmissionStatus.PENDING_REVIEW.value)
    )
    invoice_count = db.scalar(select(func.count()).select_from(Invoice))
    sms_today = db.scalar(
        select(func.count())
        .select_from(SmsEvent)
        .where(func.date(SmsEvent.created_at) == date.today())
    )
    unmatched_sms = db.scalar(
        select(func.count())
        .select_from(SmsEvent)
        .where(SmsEvent.match_status == SmsMatchStatus.UNMATCHED.value)
    )

    recent_invoices = list(
        db.scalars(select(Invoice).order_by(Invoice.id.desc()).limit(8))
    )
    recent_events = list(
        db.scalars(select(SmsEvent).order_by(SmsEvent.id.desc()).limit(6))
    )
    device = db.scalar(select(Device).order_by(Device.id.desc()).limit(1))

    return templates.TemplateResponse(
        request=request,
        name="admin/dashboard.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "outstanding": outstanding,
            "paid_total": paid_total,
            "paid_count": paid_count,
            "review_count": review_count,
            "invoice_count": invoice_count,
            "sms_today": sms_today,
            "unmatched_sms": unmatched_sms,
            "recent_invoices": recent_invoices,
            "recent_events": recent_events,
            "device": device,
            "auto_approve": auto_approve_enabled(db),
            "auto_approve_source": auto_approve_source(db),
            "active_nav": "dashboard",
        },
    )


@router.get("/invoices")
def invoice_list(
    request: Request,
    status: str = "",
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = select(Invoice).order_by(Invoice.id.desc()).limit(100)
    if status:
        query = query.where(Invoice.status == status)
    invoices = list(db.scalars(query))
    return templates.TemplateResponse(
        request=request,
        name="admin/invoices.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "invoices": invoices,
            "status_filter": status,
            "statuses": [item.value for item in InvoiceStatus],
            "active_nav": "invoices",
        },
    )


@router.get("/invoices/{invoice_id}")
def invoice_detail(
    request: Request,
    invoice_id: int,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        return templates.TemplateResponse(
            request=request,
            name="404.html",
            context={"request": request},
            status_code=404,
        )

    submissions = list(
        db.scalars(
            select(PaymentSubmission)
            .where(PaymentSubmission.invoice_id == invoice.id)
            .order_by(PaymentSubmission.id.desc())
        )
    )
    transaction_ids = [item.transaction_id for item in submissions]
    sms_events = []
    if transaction_ids:
        sms_events = list(
            db.scalars(
                select(SmsEvent)
                .where(SmsEvent.transaction_id.in_(transaction_ids))
                .order_by(SmsEvent.id.desc())
            )
        )
    ledger_entries = list(
        db.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.invoice_id == invoice.id)
            .order_by(LedgerEntry.id.desc())
        )
    )

    return templates.TemplateResponse(
        request=request,
        name="admin/invoice_detail.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "invoice": invoice,
            "submissions": submissions,
            "sms_events": sms_events,
            "ledger_entries": ledger_entries,
            "active_nav": "invoices",
        },
    )


@router.post("/invoices/{invoice_id}/cancel")
def cancel_invoice(
    request: Request,
    invoice_id: int,
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if invoice.status == InvoiceStatus.PAID.value:
        raise HTTPException(status_code=400, detail="A paid invoice cannot be cancelled.")
    invoice.status = InvoiceStatus.CANCELLED.value
    record_audit(
        db,
        actor=admin.email,
        action="invoice.cancelled",
        target_type="invoice",
        target_id=invoice.id,
        detail=invoice.invoice_number,
        ip=_client_ip(request),
    )
    db.commit()
    return RedirectResponse(url=f"/admin/invoices/{invoice.id}", status_code=303)


@router.get("/reviews")
def review_queue(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    submissions = list(
        db.scalars(
            select(PaymentSubmission)
            .where(PaymentSubmission.status == SubmissionStatus.PENDING_REVIEW.value)
            .order_by(PaymentSubmission.id.asc())
        )
    )
    return templates.TemplateResponse(
        request=request,
        name="admin/reviews.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "submissions": submissions,
            "active_nav": "reviews",
        },
    )


def _submission_for_review(
    db: Session, submission_id: int
) -> PaymentSubmission:
    submission = db.get(PaymentSubmission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="Submission not found.")
    return submission


@router.post("/submissions/{submission_id}/approve")
def approve_submission_action(
    request: Request,
    submission_id: int,
    note: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    submission = _submission_for_review(db, submission_id)
    try:
        approve_submission(
            db,
            submission,
            actor=admin.email,
            note=note.strip() or None,
            ip=_client_ip(request),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return RedirectResponse(
        url=f"/admin/invoices/{submission.invoice_id}#submission-{submission.id}",
        status_code=303,
    )


@router.post("/submissions/{submission_id}/reject")
def reject_submission_action(
    request: Request,
    submission_id: int,
    note: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    submission = _submission_for_review(db, submission_id)
    try:
        reject_submission(
            db,
            submission,
            actor=admin.email,
            note=note.strip() or None,
            ip=_client_ip(request),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return RedirectResponse(
        url=f"/admin/invoices/{submission.invoice_id}#submission-{submission.id}",
        status_code=303,
    )


@router.get("/sms")
def sms_events(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    events = list(db.scalars(select(SmsEvent).order_by(SmsEvent.id.desc()).limit(100)))
    return templates.TemplateResponse(
        request=request,
        name="admin/sms.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "events": events,
            "active_nav": "sms",
        },
    )


@router.get("/audit")
def audit_log(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    entries = list(db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(200)))
    return templates.TemplateResponse(
        request=request,
        name="admin/audit.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "entries": entries,
            "active_nav": "audit",
        },
    )


@router.post("/settings/auto-approve")
def toggle_auto_approve(
    request: Request,
    enabled: str = Form("false"),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    value = "true" if enabled.strip().lower() in {"true", "on", "1", "yes"} else "false"
    set_setting(db, AUTO_APPROVE_KEY, value)
    record_audit(
        db,
        actor=admin.email,
        action="settings.auto_approve",
        target_type="app_setting",
        target_id=AUTO_APPROVE_KEY,
        detail=f"auto_approve={value}",
        ip=_client_ip(request),
    )
    db.commit()
    return RedirectResponse(url="/admin", status_code=303)
