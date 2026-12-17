from __future__ import annotations

import re
from datetime import date, datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_token, verify_password
from app.db.session import get_db
from app.models import (
    AdminRecoveryCode,
    AdminSession,
    AdminUser,
    ApiKey,
    AuditLog,
    Device,
    Invoice,
    LedgerEntry,
    PaymentAccount,
    PaymentSubmission,
    SmsEvent,
)
from app.models.enums import (
    PROVIDER_LABELS,
    DeviceStatus,
    InvoiceStatus,
    SmsMatchStatus,
    SubmissionStatus,
)
from app.services.api_keys import (
    API_SCOPES,
    create_api_key,
    revoke_api_key,
)
from app.services.balances import assess_submission_balance, parse_balance_poisha
from app.services.invoices import (
    add_payment_account,
    create_device,
    create_invoice,
    create_pairing_code,
    expire_stale_invoices,
    parse_amount,
)
from app.services.qr import qr_svg
from app.services.review import (
    approve_submission,
    record_audit,
    record_manual_payment,
    reject_submission,
)
from app.services.settings_store import (
    AMOUNT_TOLERANCE_KEY,
    AUTO_APPROVE_KEY,
    BALANCE_VERIFY_KEY,
    amount_tolerance_poisha,
    amount_tolerance_source,
    auto_approve_enabled,
    auto_approve_source,
    balance_verify_enabled,
    balance_verify_source,
    set_setting,
)
from app.services.totp import (
    new_recovery_codes,
    new_secret,
    normalize_recovery_code,
    provisioning_uri,
    verify_totp,
)
from app.web.auth import (
    SESSION_COOKIE,
    authenticate,
    check_login_token,
    clear_login_failures,
    clear_mfa_failures,
    clear_session_cookie,
    create_session,
    issue_login_token,
    login_locked,
    mfa_locked,
    record_login_failure,
    record_mfa_failure,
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


ACCOUNT_TYPES = ("personal", "business", "agent")

PAYMENT_METHODS = (
    ("cash", "Cash"),
    ("bank", "Bank transfer"),
    ("bkash", "bKash"),
    ("nagad", "Nagad"),
    ("rocket", "Rocket"),
    ("upay", "Upay"),
    ("other", "Other"),
)
PAYMENT_METHOD_KEYS = {key for key, _ in PAYMENT_METHODS}


def _clean_account_number(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("88") and len(digits) == 13:
        digits = digits[2:]
    return digits


def _validate_account_form(form: dict) -> str | None:
    if form.get("provider") not in PROVIDER_LABELS:
        return "Choose a wallet provider."
    if not form.get("label", "").strip():
        return "Give this wallet a short label."
    number = form.get("number", "")
    if not number.isdigit() or not 10 <= len(number) <= 20:
        return "Enter the wallet account number using digits only."
    if not form.get("holder", "").strip():
        return "Enter the account holder name."
    if form.get("account_type") not in ACCOUNT_TYPES:
        return "Choose the account type."
    return None


def _account_form_values(
    *,
    provider: str,
    label: str,
    number: str,
    holder: str,
    account_type: str,
    instructions: str,
    sort_order: str,
    active: str,
) -> dict:
    return {
        "provider": provider,
        "label": label,
        "number": _clean_account_number(number),
        "holder": holder,
        "account_type": account_type,
        "instructions": instructions,
        "sort_order": sort_order,
        "active": active,
    }


def _render_account_form(
    request: Request,
    admin: AdminUser,
    form: dict,
    *,
    account: PaymentAccount | None = None,
    error: str | None = None,
    status_code: int = 200,
):
    return templates.TemplateResponse(
        request=request,
        name="admin/account_form.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "form": form,
            "account": account,
            "error": error,
            "providers": list(PROVIDER_LABELS.items()),
            "account_types": ACCOUNT_TYPES,
            "active_nav": "accounts",
        },
        status_code=status_code,
    )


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
    if login_locked(db, email, ip):
        return _render_login(
            request,
            error="Too many failed attempts. Wait 15 minutes and try again.",
            next_url=next_url,
            status_code=429,
        )

    user = authenticate(db, email, password)
    if user is None:
        record_login_failure(db, email, ip)
        return _render_login(
            request,
            error="Email or password is incorrect.",
            next_url=next_url,
            status_code=400,
        )

    clear_login_failures(db, email, ip)
    _session, raw_token = create_session(
        db, user, request, mfa_verified=not user.mfa_enabled
    )
    record_audit(
        db,
        actor=user.email,
        action="admin.login",
        target_type="admin_user",
        target_id=user.id,
        ip=ip,
        detail="second step required" if user.mfa_enabled else None,
    )
    db.commit()

    target = f"/admin/mfa?next={quote(next_url)}" if user.mfa_enabled else next_url
    response = RedirectResponse(url=target, status_code=303)
    set_session_cookie(response, request, raw_token)
    return response


def _pending_session(request: Request, db: Session) -> AdminSession | None:
    session = resolve_session(db, request.cookies.get(SESSION_COOKIE))
    if session is not None:
        # The verification form checks its CSRF token against this session.
        request.state.admin_session = session
    return session


@router.get("/mfa")
def mfa_page(request: Request, next: str = "/admin", db: Session = Depends(get_db)):
    session = _pending_session(request, db)
    if session is None:
        return RedirectResponse(url="/admin/login", status_code=303)
    if session.mfa_verified:
        return RedirectResponse(url=_safe_next(next), status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="admin/mfa.html",
        context={
            "request": request,
            "session": session,
            "next_url": _safe_next(next),
            "error": None,
        },
    )


@router.post("/mfa")
def mfa_submit(
    request: Request,
    code: str = Form(""),
    next: str = Form("/admin"),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    session = _pending_session(request, db)
    if session is None:
        return RedirectResponse(url="/admin/login", status_code=303)
    if session.mfa_verified:
        return RedirectResponse(url=_safe_next(next), status_code=303)

    next_url = _safe_next(next)
    user = session.admin_user

    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    if mfa_locked(session):
        session.revoked = True
        db.commit()
        return RedirectResponse(url="/admin/login?mfa=locked", status_code=303)

    ok = verify_totp(user.totp_secret, code) if user.mfa_enabled else False
    if not ok:
        ok = _consume_recovery_code(db, user, code)

    if not ok:
        record_mfa_failure(session)
        record_audit(
            db,
            actor=user.email,
            action="admin.mfa_failed",
            target_type="admin_session",
            target_id=session.id,
            ip=_client_ip(request),
        )
        db.commit()
        return templates.TemplateResponse(
            request=request,
            name="admin/mfa.html",
            context={
                "request": request,
                "session": session,
                "next_url": next_url,
                "error": "That code is not valid. Try the current code from your app.",
            },
            status_code=400,
        )

    clear_mfa_failures(session)
    session.mfa_verified = True
    record_audit(
        db,
        actor=user.email,
        action="admin.mfa_ok",
        target_type="admin_session",
        target_id=session.id,
        ip=_client_ip(request),
    )
    db.commit()
    return RedirectResponse(url=next_url, status_code=303)


def _consume_recovery_code(db: Session, user: AdminUser, code: str) -> bool:
    normalized = normalize_recovery_code(code)
    if not normalized:
        return False
    row = db.scalar(
        select(AdminRecoveryCode).where(
            AdminRecoveryCode.admin_user_id == user.id,
            AdminRecoveryCode.code_hash == hash_token(normalized),
            AdminRecoveryCode.used_at.is_(None),
        )
    )
    if row is None:
        return False
    row.used_at = datetime.now(timezone.utc)
    return True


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


@router.get("/accounts")
def account_list(
    request: Request,
    error: str = "",
    updated: str = "",
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    accounts = list(
        db.scalars(
            select(PaymentAccount).order_by(PaymentAccount.sort_order, PaymentAccount.id)
        )
    )
    return templates.TemplateResponse(
        request=request,
        name="admin/accounts.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "accounts": accounts,
            "error": error or None,
            "updated": bool(updated),
            "active_nav": "accounts",
        },
    )


@router.get("/accounts/new")
def new_account_form(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return _render_account_form(
        request,
        admin,
        {
            "provider": "bkash",
            "label": "",
            "number": "",
            "holder": "",
            "account_type": "personal",
            "instructions": "Send the exact invoice amount using Send Money, then submit the transaction ID.",
            "sort_order": "0",
            "active": "on",
        },
    )


@router.post("/accounts/new")
def create_account_action(
    request: Request,
    provider: str = Form(...),
    label: str = Form(...),
    number: str = Form(...),
    holder: str = Form(...),
    account_type: str = Form("personal"),
    instructions: str = Form(""),
    sort_order: str = Form("0"),
    active: str = Form("off"),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")

    form = _account_form_values(
        provider=provider.strip().lower(),
        label=label.strip(),
        number=number,
        holder=holder.strip(),
        account_type=account_type,
        instructions=instructions.strip(),
        sort_order=sort_order,
        active=active,
    )
    error = _validate_account_form(form)
    if error:
        return _render_account_form(request, admin, form, error=error, status_code=400)

    try:
        sort_order_value = int(form["sort_order"] or 0)
    except ValueError:
        return _render_account_form(
            request, admin, form, error="Sort order must be a whole number.", status_code=400
        )

    try:
        account = add_payment_account(
            db,
            provider=form["provider"],
            label=form["label"],
            account_number=form["number"],
            account_holder=form["holder"],
            account_type=form["account_type"],
            instructions=form["instructions"] or None,
            sort_order=sort_order_value,
            active=form["active"] == "on",
        )
        record_audit(
            db,
            actor=admin.email,
            action="payment_account.created",
            target_type="payment_account",
            target_id=account.id,
            detail=f"{account.provider} · {account.label}",
            ip=_client_ip(request),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        return _render_account_form(
            request,
            admin,
            form,
            error="That wallet number is already configured for this provider.",
            status_code=400,
        )

    return RedirectResponse(url="/admin/accounts", status_code=303)


@router.get("/accounts/{account_id}/edit")
def edit_account_form(
    request: Request,
    account_id: int,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    account = db.get(PaymentAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Payment account not found.")
    return _render_account_form(
        request,
        admin,
        {
            "provider": account.provider,
            "label": account.label,
            "number": account.account_number,
            "holder": account.account_holder,
            "account_type": account.account_type,
            "instructions": account.instructions or "",
            "sort_order": str(account.sort_order),
            "active": "on" if account.active else "off",
        },
        account=account,
    )


@router.post("/accounts/{account_id}/edit")
def edit_account_action(
    request: Request,
    account_id: int,
    provider: str = Form(...),
    label: str = Form(...),
    number: str = Form(...),
    holder: str = Form(...),
    account_type: str = Form("personal"),
    instructions: str = Form(""),
    sort_order: str = Form("0"),
    active: str = Form("off"),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")

    account = db.get(PaymentAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Payment account not found.")

    form = _account_form_values(
        provider=provider.strip().lower(),
        label=label.strip(),
        number=number,
        holder=holder.strip(),
        account_type=account_type,
        instructions=instructions.strip(),
        sort_order=sort_order,
        active=active,
    )
    error = _validate_account_form(form)
    if error:
        return _render_account_form(
            request, admin, form, account=account, error=error, status_code=400
        )

    try:
        sort_order_value = int(form["sort_order"] or 0)
    except ValueError:
        return _render_account_form(
            request,
            admin,
            form,
            account=account,
            error="Sort order must be a whole number.",
            status_code=400,
        )

    account.provider = form["provider"]
    account.label = form["label"]
    account.account_number = form["number"]
    account.account_holder = form["holder"]
    account.account_type = form["account_type"]
    account.instructions = form["instructions"] or None
    account.sort_order = sort_order_value
    account.active = form["active"] == "on"

    try:
        record_audit(
            db,
            actor=admin.email,
            action="payment_account.updated",
            target_type="payment_account",
            target_id=account.id,
            detail=f"{account.provider} · {account.label}",
            ip=_client_ip(request),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        return _render_account_form(
            request,
            admin,
            form,
            account=account,
            error="That wallet number is already configured for this provider.",
            status_code=400,
        )

    return RedirectResponse(url="/admin/accounts", status_code=303)


@router.post("/accounts/{account_id}/toggle")
def toggle_account_action(
    request: Request,
    account_id: int,
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    account = db.get(PaymentAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Payment account not found.")

    account.active = not account.active
    record_audit(
        db,
        actor=admin.email,
        action="payment_account.toggled",
        target_type="payment_account",
        target_id=account.id,
        detail=f"{account.provider} · {account.label} · {'active' if account.active else 'paused'}",
        ip=_client_ip(request),
    )
    db.commit()
    return RedirectResponse(url="/admin/accounts", status_code=303)


@router.get("/api-keys")
def api_key_list(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    keys = list(db.scalars(select(ApiKey).order_by(ApiKey.id.desc())))
    return templates.TemplateResponse(
        request=request,
        name="admin/api_keys.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "api_keys": keys,
            "active_nav": "api-keys",
        },
    )


@router.get("/api-keys/new")
def api_key_new_form(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return templates.TemplateResponse(
        request=request,
        name="admin/api_key_form.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "scopes": API_SCOPES,
            "form": {"name": "", "scopes": ["invoices:read"]},
            "error": None,
            "active_nav": "api-keys",
        },
    )


@router.post("/api-keys/new")
def api_key_create_action(
    request: Request,
    name: str = Form(...),
    scopes: list[str] = Form(default=[]),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")

    form = {"name": name.strip(), "scopes": scopes}

    def render_error(message: str):
        return templates.TemplateResponse(
            request=request,
            name="admin/api_key_form.html",
            context={
                "request": request,
                "admin": admin,
                "session": request.state.admin_session,
                "scopes": API_SCOPES,
                "form": form,
                "error": message,
                "active_nav": "api-keys",
            },
            status_code=400,
        )

    if not form["name"]:
        return render_error("Give this key a name, for example the website using it.")

    try:
        record, raw_key = create_api_key(db, name=name.strip(), scopes=scopes)
    except ValueError as exc:
        return render_error(str(exc))

    record_audit(
        db,
        actor=admin.email,
        action="api_key.created",
        target_type="api_key",
        target_id=record.id,
        detail=f"{record.name} · {record.scopes}",
        ip=_client_ip(request),
    )
    db.commit()
    db.refresh(record)

    return templates.TemplateResponse(
        request=request,
        name="admin/api_key_created.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "api_key": record,
            "raw_key": raw_key,
            "active_nav": "api-keys",
        },
    )


@router.get("/devices")
def devices_list(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    devices = list(db.scalars(select(Device).order_by(Device.id.desc())))
    default_server = str(request.base_url).rstrip("/")
    return templates.TemplateResponse(
        request=request,
        name="admin/devices.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "devices": devices,
            "form": {"name": "", "server_url": default_server},
            "error": None,
            "active_nav": "devices",
        },
    )


@router.post("/devices")
def devices_create(
    request: Request,
    name: str = Form(...),
    server_url: str = Form(...),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")

    cleaned_name = name.strip()
    cleaned_server = server_url.strip().rstrip("/")
    devices = list(db.scalars(select(Device).order_by(Device.id.desc())))

    def render_error(message: str):
        return templates.TemplateResponse(
            request=request,
            name="admin/devices.html",
            context={
                "request": request,
                "admin": admin,
                "session": request.state.admin_session,
                "devices": devices,
                "form": {"name": cleaned_name, "server_url": cleaned_server},
                "error": message,
                "active_nav": "devices",
            },
            status_code=400,
        )

    if not cleaned_name:
        return render_error("Enter a name for the phone.")
    if not cleaned_server.startswith(("https://", "http://")):
        return render_error("Enter a full http:// or https:// server URL.")

    device, _token = create_device(db, name=cleaned_name, platform="android")
    record_audit(
        db,
        actor=admin.email,
        action="device.created",
        target_type="device",
        target_id=device.id,
        detail=f"{device.name} · {cleaned_server}",
        ip=_client_ip(request),
    )
    db.commit()
    db.refresh(device)

    return _render_device_qr(request, admin, device, cleaned_server, db)


def _render_device_qr(
    request: Request,
    admin: AdminUser,
    device: Device,
    server_url: str,
    db: Session,
):
    try:
        code = create_pairing_code(db, device)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    db.commit()
    pairing_uri = (
        f"amarpay://pair?server={quote(server_url, safe='')}"
        f"&code={quote(code, safe='')}"
    )
    return templates.TemplateResponse(
        request=request,
        name="admin/device_created.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "device": device,
            "server_url": server_url,
            "pairing_uri": pairing_uri,
            "qr_svg": qr_svg(pairing_uri),
            "active_nav": "devices",
        },
    )


@router.get("/devices/{device_id}/pair")
def device_pair_form(
    device_id: int,
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found.")
    return templates.TemplateResponse(
        request=request,
        name="admin/device_pair.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "device": device,
            "server_url": str(request.base_url).rstrip("/"),
            "active_nav": "devices",
        },
    )


@router.post("/devices/{device_id}/pair")
def device_pair_again(
    device_id: int,
    request: Request,
    server_url: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")

    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found.")

    cleaned_server = server_url.strip().rstrip("/") or str(request.base_url).rstrip("/")
    if not cleaned_server.startswith(("https://", "http://")):
        raise HTTPException(status_code=400, detail="Enter a full server URL.")

    if device.status != DeviceStatus.ACTIVE.value:
        raise HTTPException(status_code=409, detail="Only an active phone can be paired again.")

    record_audit(
        db,
        actor=admin.email,
        action="device.pairing_code_created",
        target_type="device",
        target_id=device.id,
        detail=f"{device.name} · {cleaned_server}",
        ip=_client_ip(request),
    )
    db.commit()
    db.refresh(device)
    return _render_device_qr(request, admin, device, cleaned_server, db)


@router.post("/devices/{device_id}/revoke")
def devices_revoke(
    device_id: int,
    request: Request,
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")

    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found.")

    if device.status != DeviceStatus.REVOKED.value:
        device.status = DeviceStatus.REVOKED.value
        record_audit(
            db,
            actor=admin.email,
            action="device.revoked",
            target_type="device",
            target_id=device.id,
            detail=device.name,
            ip=_client_ip(request),
        )
        db.commit()

    return RedirectResponse(url="/admin/devices", status_code=303)


@router.post("/api-keys/{key_id}/revoke")
def api_key_revoke_action(
    request: Request,
    key_id: int,
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")

    record = db.get(ApiKey, key_id)
    if record is None:
        raise HTTPException(status_code=404, detail="API key not found.")

    revoke_api_key(db, record)
    record_audit(
        db,
        actor=admin.email,
        action="api_key.revoked",
        target_type="api_key",
        target_id=record.id,
        detail=f"{record.name} · {record.prefix}",
        ip=_client_ip(request),
    )
    db.commit()
    return RedirectResponse(url="/admin/api-keys", status_code=303)


@router.get("")
def dashboard(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if expire_stale_invoices(db):
        db.commit()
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
    accounts = list(
        db.scalars(
            select(PaymentAccount).order_by(PaymentAccount.sort_order, PaymentAccount.id)
        )
    )
    active_account_count = sum(1 for account in accounts if account.active)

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
            "accounts": accounts,
            "active_account_count": active_account_count,
            "auto_approve": auto_approve_enabled(db),
            "auto_approve_source": auto_approve_source(db),
            "balance_verify": balance_verify_enabled(db),
            "balance_verify_source": balance_verify_source(db),
            "amount_tolerance_poisha": amount_tolerance_poisha(db),
            "amount_tolerance_source": amount_tolerance_source(db),
            "active_nav": "dashboard",
        },
    )


@router.get("/controls")
def controls_page(
    request: Request,
    error: str = "",
    updated: str = "",
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return templates.TemplateResponse(
        request=request,
        name="admin/controls.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "auto_approve": auto_approve_enabled(db),
            "auto_approve_source": auto_approve_source(db),
            "balance_verify": balance_verify_enabled(db),
            "balance_verify_source": balance_verify_source(db),
            "amount_tolerance_poisha": amount_tolerance_poisha(db),
            "amount_tolerance_source": amount_tolerance_source(db),
            "error": error or None,
            "updated": bool(updated),
            "active_nav": "controls",
        },
    )


@router.get("/invoices")
def invoice_list(
    request: Request,
    status: str = "",
    limit: int = 50,
    offset: int = 0,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = select(Invoice).order_by(Invoice.id.desc())
    if status:
        query = query.where(Invoice.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    invoices = list(
        db.scalars(query.limit(limit).offset(offset))
    )
    has_more = offset + limit < total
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
            "limit": limit,
            "offset": offset,
            "total": int(total),
            "has_more": has_more,
            "next_offset": offset + limit,
            "prev_offset": max(0, offset - limit),
        },
    )


@router.get("/reconciliation")
def reconciliation(
    request: Request,
    view_date: str = "",
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    report_date = None
    if view_date:
        try:
            report_date = date.fromisoformat(view_date)
        except ValueError:
            report_date = date.today()
    else:
        report_date = date.today()

    start = datetime(report_date.year, report_date.month, report_date.day, 0, 0, 0, tzinfo=timezone.utc)
    end = datetime(report_date.year, report_date.month, report_date.day, 23, 59, 59, 999999, tzinfo=timezone.utc)

    day_invoices = list(
        db.scalars(
            select(Invoice).where(
                Invoice.created_at >= start, Invoice.created_at <= end
            ).order_by(Invoice.id.desc())
        )
    )
    day_ledger = list(
        db.scalars(
            select(LedgerEntry).where(
                LedgerEntry.created_at >= start, LedgerEntry.created_at <= end
            )
        )
    )
    collected = sum(entry.amount_poisha for entry in day_ledger)

    # Per-wallet breakdown for the day
    wallet_totals: dict[str, int] = {}
    for entry in day_ledger:
        if entry.submission and entry.submission.payment_account:
            provider = entry.submission.payment_account.provider
            wallet_totals[provider] = wallet_totals.get(provider, 0) + entry.amount_poisha

    return templates.TemplateResponse(
        request=request,
        name="admin/reconciliation.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "report_date": report_date.isoformat(),
            "day_invoices": day_invoices,
            "day_ledger": day_ledger,
            "collected_poisha": collected,
            "collected_bdt": f"{collected / 100:.2f}",
            "invoice_count": len(day_invoices),
            "wallet_totals": wallet_totals,
            "active_nav": "reconciliation",
        },
    )


@router.get("/invoices/new")
def new_invoice_form(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return templates.TemplateResponse(
        request=request,
        name="admin/new_invoice.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "form": {},
            "error": None,
            "active_nav": "invoices",
        },
    )


@router.post("/invoices/new")
def create_invoice_action(
    request: Request,
    client_name: str = Form(..., min_length=1, max_length=120),
    description: str = Form(..., min_length=1, max_length=500),
    amount: str = Form(...),
    client_email: str = Form(""),
    client_phone: str = Form(""),
    due_date: str = Form(""),
    notes: str = Form(""),
    redirect_url: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")

    form = {
        "client_name": client_name,
        "description": description,
        "amount": amount,
        "client_email": client_email,
        "client_phone": client_phone,
        "due_date": due_date,
        "notes": notes,
        "redirect_url": redirect_url,
    }

    def render_error(message: str):
        return templates.TemplateResponse(
            request=request,
            name="admin/new_invoice.html",
            context={
                "request": request,
                "admin": admin,
                "session": request.state.admin_session,
                "form": form,
                "error": message,
                "active_nav": "invoices",
            },
            status_code=400,
        )

    try:
        amount_poisha = parse_amount(amount)
    except ValueError as exc:
        return render_error(str(exc))

    parsed_due_date = None
    if due_date.strip():
        try:
            parsed_due_date = date.fromisoformat(due_date.strip())
        except ValueError:
            return render_error("Use YYYY-MM-DD for the due date.")

    try:
        invoice = create_invoice(
            db,
            client_name=client_name,
            description=description,
            amount_poisha=amount_poisha,
            client_email=client_email.strip() or None,
            client_phone=client_phone.strip() or None,
            due_date=parsed_due_date,
            notes=notes.strip() or None,
            redirect_url=redirect_url.strip() or None,
        )
    except ValueError as exc:
        return render_error(str(exc))
    record_audit(
        db,
        actor=admin.email,
        action="invoice.created",
        target_type="invoice",
        target_id=invoice.id,
        detail=f"{invoice.invoice_number} · {invoice.amount_poisha} poisha",
        ip=_client_ip(request),
    )
    db.commit()
    return RedirectResponse(url=f"/admin/invoices/{invoice.id}", status_code=303)


@router.get("/invoices/{invoice_id}")
def invoice_detail(
    request: Request,
    invoice_id: int,
    error: str | None = None,
    recorded: int = 0,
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
    active_account_count = db.scalar(
        select(func.count())
        .select_from(PaymentAccount)
        .where(PaymentAccount.active.is_(True))
    )

    balance_assessments = {
        item.id: assess_submission_balance(db, item)
        for item in submissions
        if item.status in {SubmissionStatus.PENDING.value, SubmissionStatus.PENDING_REVIEW.value}
    }

    return templates.TemplateResponse(
        request=request,
        name="admin/invoice_detail.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "invoice": invoice,
            "submissions": submissions,
            "balance_assessments": balance_assessments,
            "sms_events": sms_events,
            "ledger_entries": ledger_entries,
            "active_account_count": active_account_count,
            "payment_methods": PAYMENT_METHODS,
            "error": error,
            "recorded": bool(recorded),
            "active_nav": "invoices",
        },
    )


@router.post("/invoices/{invoice_id}/record-payment")
def record_payment_action(
    request: Request,
    invoice_id: int,
    amount: str = Form(...),
    method: str = Form("cash"),
    reference: str = Form(""),
    note: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    def redirect_error(message: str) -> RedirectResponse:
        return RedirectResponse(
            url=f"/admin/invoices/{invoice.id}?error={quote(message)}",
            status_code=303,
        )

    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")

    try:
        amount_poisha = parse_amount(amount)
    except ValueError as exc:
        return redirect_error(str(exc))

    if method not in PAYMENT_METHOD_KEYS:
        return redirect_error("Choose a valid payment method.")

    try:
        record_manual_payment(
            db,
            invoice,
            actor=admin.email,
            amount_poisha=amount_poisha,
            method=method,
            reference=reference.strip() or None,
            note=note.strip() or None,
            ip=_client_ip(request),
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        return redirect_error(str(exc))

    return RedirectResponse(
        url=f"/admin/invoices/{invoice.id}?recorded=1",
        status_code=303,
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
    balance_assessments = {
        item.id: assess_submission_balance(db, item) for item in submissions
    }
    return templates.TemplateResponse(
        request=request,
        name="admin/reviews.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "submissions": submissions,
            "balance_assessments": balance_assessments,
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
    sync_balance: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    submission = _submission_for_review(db, submission_id)
    sync_flag: bool | None = None
    cleaned_sync = sync_balance.strip().lower()
    if cleaned_sync == "true":
        sync_flag = True
    elif cleaned_sync == "false":
        sync_flag = False
    try:
        approve_submission(
            db,
            submission,
            actor=admin.email,
            note=note.strip() or None,
            ip=_client_ip(request),
            sync_balance=sync_flag,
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
    return RedirectResponse(url="/admin/controls?updated=1", status_code=303)


@router.post("/settings/balance-verify")
def toggle_balance_verify(
    request: Request,
    enabled: str = Form("false"),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    value = "true" if enabled.strip().lower() in {"true", "on", "1", "yes"} else "false"
    set_setting(db, BALANCE_VERIFY_KEY, value)
    record_audit(
        db,
        actor=admin.email,
        action="settings.balance_verify",
        target_type="app_setting",
        target_id=BALANCE_VERIFY_KEY,
        detail=f"balance_verify={value}",
        ip=_client_ip(request),
    )
    db.commit()
    return RedirectResponse(url="/admin/controls?updated=1", status_code=303)


@router.post("/settings/amount-tolerance")
def update_amount_tolerance(
    request: Request,
    action: str = Form("set"),
    amount: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")

    current = amount_tolerance_poisha(db)
    step = 100  # 1 BDT
    cleaned_action = action.strip().lower()
    if cleaned_action == "increase":
        new_value = current + step
    elif cleaned_action == "decrease":
        new_value = max(0, current - step)
    elif cleaned_action == "off":
        new_value = 0
    elif cleaned_action == "on":
        new_value = 500
    else:
        try:
            new_value = parse_balance_poisha(amount)
        except ValueError as exc:
            return RedirectResponse(
                url=f"/admin/controls?error={quote(str(exc))}",
                status_code=303,
            )

    set_setting(db, AMOUNT_TOLERANCE_KEY, str(new_value))
    record_audit(
        db,
        actor=admin.email,
        action="settings.amount_tolerance",
        target_type="app_setting",
        target_id=AMOUNT_TOLERANCE_KEY,
        detail=f"amount_tolerance_poisha={new_value}",
        ip=_client_ip(request),
    )
    db.commit()
    return RedirectResponse(url="/admin/controls?updated=1", status_code=303)


def _render_security(
    request: Request,
    admin: AdminUser,
    db: Session,
    *,
    new_codes: list[str] | None = None,
    error: str | None = None,
    status_code: int = 200,
):
    pending_secret = admin.totp_secret if admin.totp_secret and not admin.mfa_enabled else None
    return templates.TemplateResponse(
        request=request,
        name="admin/security.html",
        context={
            "request": request,
            "admin": admin,
            "session": request.state.admin_session,
            "mfa_enabled": admin.mfa_enabled,
            "pending_secret": pending_secret,
            "otpauth_uri": (
                provisioning_uri(pending_secret, admin.email) if pending_secret else None
            ),
            "recovery_left": sum(
                1 for code in admin.recovery_codes if code.used_at is None
            ),
            "new_codes": new_codes,
            "error": error,
            "active_nav": "security",
        },
        status_code=status_code,
    )


@router.get("/security")
def security_page(
    request: Request,
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return _render_security(request, admin, db)


@router.post("/security/enable")
def security_enable(
    request: Request,
    password: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    if not verify_password(admin.password_hash, password):
        return _render_security(
            request, admin, db, error="That password is not correct.", status_code=400
        )
    if admin.mfa_enabled:
        return RedirectResponse(url="/admin/security", status_code=303)

    admin.totp_secret = new_secret()
    admin.totp_confirmed_at = None
    record_audit(
        db,
        actor=admin.email,
        action="admin.mfa_setup_started",
        target_type="admin_user",
        target_id=admin.id,
        ip=_client_ip(request),
    )
    db.commit()
    return RedirectResponse(url="/admin/security", status_code=303)


@router.post("/security/confirm")
def security_confirm(
    request: Request,
    code: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    if not admin.totp_secret:
        return RedirectResponse(url="/admin/security", status_code=303)
    if not verify_totp(admin.totp_secret, code):
        return _render_security(
            request,
            admin,
            db,
            error="That code is not valid. Check the phone clock and try again.",
            status_code=400,
        )

    admin.totp_confirmed_at = datetime.now(timezone.utc)
    for existing in list(admin.recovery_codes):
        db.delete(existing)
    codes = new_recovery_codes(10)
    for item in codes:
        db.add(
            AdminRecoveryCode(
                admin_user_id=admin.id,
                code_hash=hash_token(normalize_recovery_code(item)),
            )
        )
    record_audit(
        db,
        actor=admin.email,
        action="admin.mfa_enabled",
        target_type="admin_user",
        target_id=admin.id,
        ip=_client_ip(request),
    )
    db.commit()
    return _render_security(request, admin, db, new_codes=codes)


@router.post("/security/disable")
def security_disable(
    request: Request,
    password: str = Form(""),
    code: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    if not verify_password(admin.password_hash, password):
        return _render_security(
            request, admin, db, error="That password is not correct.", status_code=400
        )
    if not (verify_totp(admin.totp_secret, code) or _consume_recovery_code(db, admin, code)):
        return _render_security(
            request,
            admin,
            db,
            error="Enter a current authenticator code to turn MFA off.",
            status_code=400,
        )

    admin.totp_secret = None
    admin.totp_confirmed_at = None
    for existing in list(admin.recovery_codes):
        db.delete(existing)
    record_audit(
        db,
        actor=admin.email,
        action="admin.mfa_disabled",
        target_type="admin_user",
        target_id=admin.id,
        ip=_client_ip(request),
    )
    db.commit()
    return RedirectResponse(url="/admin/security", status_code=303)


@router.post("/security/recovery-codes")
def security_new_recovery_codes(
    request: Request,
    code: str = Form(""),
    csrf_token: str = Form(""),
    admin: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=400, detail="Invalid form token.")
    if not admin.mfa_enabled or not verify_totp(admin.totp_secret, code):
        return _render_security(
            request,
            admin,
            db,
            error="Enter a current authenticator code to create new recovery codes.",
            status_code=400,
        )

    for existing in list(admin.recovery_codes):
        db.delete(existing)
    codes = new_recovery_codes(10)
    for item in codes:
        db.add(
            AdminRecoveryCode(
                admin_user_id=admin.id,
                code_hash=hash_token(normalize_recovery_code(item)),
            )
        )
    record_audit(
        db,
        actor=admin.email,
        action="admin.recovery_codes_rotated",
        target_type="admin_user",
        target_id=admin.id,
        ip=_client_ip(request),
    )
    db.commit()
    return _render_security(request, admin, db, new_codes=codes)
