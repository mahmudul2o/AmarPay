from __future__ import annotations

import ipaddress
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth import require_api_key
from app.core.config import get_settings
from app.db.session import get_db
from app.models import (
    ApiKey,
    Device,
    IdempotencyKey,
    Invoice,
    RateLimitEntry,
)
from app.models.enums import DeviceStatus, InvoiceStatus
from app.schemas.api import (
    DeviceCreateRequest,
    InvoiceCreateRequest,
    PairingExchangeRequest,
)
from app.services.invoices import (
    create_device,
    create_invoice,
    create_pairing_code,
    exchange_pairing_code,
    parse_amount,
    start_payment_window,
)
from app.services.review import record_audit

router = APIRouter(prefix="/api/v1", tags=["public-api"])

_IDEMPOTENCY_HEADER = "idempotency-key"


def _idempotency_get(db: Session, key: str) -> tuple[int, str] | None:
    entry = db.scalar(select(IdempotencyKey).where(IdempotencyKey.key == key))
    if entry is None:
        return None
    now = time.time()
    if entry.expires_at.timestamp() <= now:
        db.delete(entry)
        db.flush()
        return None
    return entry.status_code, entry.body


def _idempotency_set(
    db: Session,
    key: str,
    status_code: int,
    body: str,
    ttl_seconds: int,
) -> None:
    existing = db.scalar(select(IdempotencyKey).where(IdempotencyKey.key == key))
    if existing is not None:
        existing.status_code = status_code
        existing.body = body
        existing.expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=ttl_seconds
        )
        db.add(existing)
        return
    db.add(
        IdempotencyKey(
            key=key,
            status_code=status_code,
            body=body,
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds),
        )
    )


def _rate_limit_check(
    db: Session,
    key_prefix: str,
    max_requests: int,
    window_seconds: int,
) -> None:
    now = datetime.now(timezone.utc)
    window_start = now.replace(
        second=0, microsecond=0
    ) - timedelta(seconds=now.second % window_seconds)
    entry = db.scalar(
        select(RateLimitEntry).where(
            RateLimitEntry.key_prefix == key_prefix,
            RateLimitEntry.window_start == window_start,
        )
    )
    if entry is None:
        db.add(
            RateLimitEntry(
                key_prefix=key_prefix,
                window_start=window_start,
                request_count=1,
            )
        )
        return
    if entry.request_count >= max_requests:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Max {max_requests} requests per {window_seconds} seconds.",
        )
    entry.request_count += 1
    db.add(entry)


def _check_ip_allowlist(
    request: Request,
    allowed_ips_str: str | None,
) -> None:
    if not allowed_ips_str:
        return
    client_host = request.client.host if request.client else ""
    if not client_host:
        return
    try:
        client_ip = ipaddress.ip_address(client_host)
    except ValueError:
        return
    for raw in allowed_ips_str.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            network = ipaddress.ip_network(raw, strict=False)
            if client_ip in network:
                return
        except ValueError:
            try:
                single_ip = ipaddress.ip_address(raw)
                if client_ip == single_ip:
                    return
            except ValueError:
                continue
    raise HTTPException(
        status_code=403,
        detail="Your IP address is not allowed to call this endpoint.",
    )


def _validate_amount_caps(
    amount_poisha: int,
    min_amount_poisha: int,
    max_amount_poisha: int,
) -> None:
    if amount_poisha < min_amount_poisha:
        raise HTTPException(
            status_code=422,
            detail=f"Amount must be at least {min_amount_poisha} poisha.",
        )
    if amount_poisha > max_amount_poisha:
        raise HTTPException(
            status_code=422,
            detail=f"Amount must be at most {max_amount_poisha} poisha.",
        )


def _base_url() -> str:
    return get_settings().base_url.rstrip("/")


def _invoice_payload(invoice: Invoice) -> dict:
    base = _base_url()
    return {
        "invoice_number": invoice.invoice_number,
        "external_id": invoice.external_id,
        "status": invoice.status,
        "amount_poisha": invoice.amount_poisha,
        "amount_bdt": f"{invoice.amount_poisha / 100:.2f}",
        "currency": invoice.currency,
        "client_name": invoice.client_name,
        "client_email": invoice.client_email,
        "client_phone": invoice.client_phone,
        "description": invoice.description,
        "notes": invoice.notes,
        "issue_date": invoice.issue_date.isoformat(),
        "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
        "redirect_url": invoice.redirect_url,
        "payment_expires_at": (
            invoice.payment_expires_at.isoformat()
            if invoice.payment_expires_at
            else None
        ),
        "pay_url": f"{base}/i/{invoice.public_token}",
        "receipt_url": f"{base}/i/{invoice.public_token}/receipt",
        "created_at": invoice.created_at.isoformat() if invoice.created_at else None,
        "updated_at": invoice.updated_at.isoformat() if invoice.updated_at else None,
    }


def _device_payload(device: Device) -> dict:
    return {
        "id": device.id,
        "name": device.name,
        "platform": device.platform,
        "status": device.status,
        "created_at": device.created_at.isoformat() if device.created_at else None,
        "last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None,
    }


def _find_invoice(db: Session, reference: str) -> Invoice | None:
    return db.scalar(
        select(Invoice).where(
            or_(Invoice.invoice_number == reference, Invoice.external_id == reference)
        )
    )


@router.get("/ping")
def ping(key: ApiKey = Depends(require_api_key())) -> dict:
    return {
        "status": "ok",
        "service": "amarpay",
        "key": key.name,
        "prefix": key.prefix,
        "scopes": key.scope_list,
    }


@router.post("/invoices", status_code=201)
def create_invoice_endpoint(
    request: Request,
    payload: InvoiceCreateRequest,
    key: ApiKey = Depends(require_api_key("invoices:write")),
    db: Session = Depends(get_db),
):
    settings = get_settings()

    # --- IP allowlisting ---
    _check_ip_allowlist(request, settings.allowed_api_ips)

    # --- Idempotency key ---
    idempotency_key = request.headers.get(_IDEMPOTENCY_HEADER) or payload.idempotency_key
    if idempotency_key:
        cached = _idempotency_get(db, idempotency_key)
        if cached is not None:
            status_code, body = cached
            return JSONResponse(content=body, status_code=status_code)

    # --- Rate limiting per API key ---
    _rate_limit_check(
        db=db,
        key_prefix=key.prefix,
        max_requests=settings.rate_limit_requests_per_minute,
        window_seconds=settings.rate_limit_window_seconds,
    )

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

    # --- Invoice amount caps ---
    _validate_amount_caps(
        amount_poisha,
        settings.min_amount_poisha,
        settings.max_amount_poisha,
    )

    external_id = payload.external_id.strip() if payload.external_id else None
    if external_id:
        existing = db.scalar(select(Invoice).where(Invoice.external_id == external_id))
        if existing is not None:
            response = JSONResponse(_invoice_payload(existing), status_code=200)
            if idempotency_key:
                _idempotency_set(
                    db,
                    idempotency_key,
                    200,
                    bytes(response.body).decode(),
                    settings.idempotency_key_ttl_minutes * 60,
                )
                db.commit()
            return response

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
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    invoice.external_id = external_id

    record_audit(
        db,
        actor=f"api:{key.prefix}",
        action="invoice.created_via_api",
        target_type="invoice",
        target_id=invoice.id,
        detail=f"{invoice.invoice_number} · {invoice.amount_poisha} poisha · {key.name}",
    )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if external_id:
            existing = db.scalar(select(Invoice).where(Invoice.external_id == external_id))
            if existing is not None:
                response = JSONResponse(_invoice_payload(existing), status_code=200)
                if idempotency_key:
                    _idempotency_set(
                        db,
                        idempotency_key,
                        200,
                        bytes(response.body).decode(),
                        settings.idempotency_key_ttl_minutes * 60,
                    )
                    db.commit()
                return response
        raise

    db.refresh(invoice)
    start_payment_window(invoice)
    response = JSONResponse(_invoice_payload(invoice), status_code=201)
    if idempotency_key:
        _idempotency_set(
            db,
            idempotency_key,
            201,
            bytes(response.body).decode(),
            settings.idempotency_key_ttl_minutes * 60,
        )
        db.commit()
    return response


@router.get("/invoices")
def list_invoices(
    status: InvoiceStatus | None = None,
    external_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    key: ApiKey = Depends(require_api_key("invoices:read")),
    db: Session = Depends(get_db),
) -> dict:
    query = select(Invoice)
    if status is not None:
        query = query.where(Invoice.status == status.value)
    if external_id:
        query = query.where(Invoice.external_id == external_id)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    invoices = list(
        db.scalars(query.order_by(Invoice.id.desc()).limit(limit).offset(offset))
    )
    return {
        "count": total,
        "limit": limit,
        "offset": offset,
        "items": [_invoice_payload(invoice) for invoice in invoices],
    }


@router.get("/invoices/{reference}")
def get_invoice(
    reference: str,
    key: ApiKey = Depends(require_api_key("invoices:read")),
    db: Session = Depends(get_db),
) -> dict:
    invoice = _find_invoice(db, reference)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return _invoice_payload(invoice)


@router.post("/invoices/{reference}/cancel")
def cancel_invoice(
    reference: str,
    key: ApiKey = Depends(require_api_key("invoices:write")),
    db: Session = Depends(get_db),
) -> dict:
    invoice = _find_invoice(db, reference)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if invoice.status == InvoiceStatus.PAID.value:
        raise HTTPException(status_code=409, detail="A paid invoice cannot be cancelled.")

    if invoice.status != InvoiceStatus.CANCELLED.value:
        invoice.status = InvoiceStatus.CANCELLED.value
        record_audit(
            db,
            actor=f"api:{key.prefix}",
            action="invoice.cancelled_via_api",
            target_type="invoice",
            target_id=invoice.id,
            detail=f"{invoice.invoice_number} · {key.name}",
        )
        db.commit()
        db.refresh(invoice)

    return _invoice_payload(invoice)


@router.get("/devices")
def list_devices(
    key: ApiKey = Depends(require_api_key("devices:read")),
    db: Session = Depends(get_db),
) -> dict:
    devices = list(db.scalars(select(Device).order_by(Device.id.desc())))
    return {"count": len(devices), "items": [_device_payload(item) for item in devices]}


@router.post("/devices", status_code=201)
def register_device(
    payload: DeviceCreateRequest,
    key: ApiKey = Depends(require_api_key("devices:write")),
    db: Session = Depends(get_db),
) -> dict:
    device, token = create_device(db, name=payload.name, platform=payload.platform)
    record_audit(
        db,
        actor=f"api:{key.prefix}",
        action="device.created_via_api",
        target_type="device",
        target_id=device.id,
        detail=f"{device.name} · {device.platform} · {key.name}",
    )
    code = create_pairing_code(db, device)
    db.commit()
    db.refresh(device)
    pairing_uri = (
        f"amarpay://pair?server={quote(_base_url(), safe='')}"
        f"&code={quote(code, safe='')}"
    )
    return {
        "device": _device_payload(device),
        "token": token,
        "pairing_uri": pairing_uri,
        "pairing_code_expires_in": 600,
        "message": (
            "The pairing QR code is single-use and expires in 10 minutes. The token is "
            "for manual setup and is shown only once."
        ),
    }


@router.post("/pair")
def exchange_pairing(
    payload: PairingExchangeRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Exchange a one-time QR pairing code for a device token."""

    try:
        device, token = exchange_pairing_code(db, payload.code)
        record_audit(
            db,
            actor=f"device:{device.name}"[:255],
            action="device.paired",
            target_type="device",
            target_id=device.id,
            detail=device.name,
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.refresh(device)
    return {
        "device": _device_payload(device),
        "token": token,
        "message": "Store this token in the companion app. It is shown only once.",
    }


@router.post("/devices/{device_id}/revoke")
def revoke_device(
    device_id: int,
    key: ApiKey = Depends(require_api_key("devices:write")),
    db: Session = Depends(get_db),
) -> dict:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found.")

    if device.status != DeviceStatus.REVOKED.value:
        device.status = DeviceStatus.REVOKED.value
        record_audit(
            db,
            actor=f"api:{key.prefix}",
            action="device.revoked_via_api",
            target_type="device",
            target_id=device.id,
            detail=f"{device.name} · {key.name}",
        )
        db.commit()
        db.refresh(device)

    return _device_payload(device)
