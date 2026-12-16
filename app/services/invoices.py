from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import generate_device_token, hash_token
from app.models import Device, DevicePairingCode, Invoice, PaymentAccount, PaymentSubmission
from app.models.enums import DeviceStatus, InvoiceStatus

PAYMENT_WINDOW = timedelta(minutes=15)
PAIRING_CODE_TTL = timedelta(minutes=10)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def normalize_redirect_url(value: str | None) -> str | None:
    """Accept only absolute http(s) URLs as a customer redirect target."""

    raw = (value or "").strip()
    if not raw:
        return None
    if len(raw) > 500:
        raise ValueError("Redirect URL is too long (maximum 500 characters).")
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("Redirect URL must start with http:// or https://.")
    return raw


def build_redirect_url(invoice: Invoice, status: str | None = None) -> str | None:
    """Return the invoice redirect target with the payment status appended."""

    if not invoice.redirect_url:
        return None
    parts = urlsplit(invoice.redirect_url)
    query = [
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if key not in {"status", "invoice"}
    ]
    query.append(("status", status or invoice.status))
    query.append(("invoice", invoice.invoice_number))
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
    )


def start_payment_window(invoice: Invoice, *, now: datetime | None = None) -> None:
    if invoice.payment_expires_at is None:
        invoice.payment_expires_at = (now or datetime.now(timezone.utc)) + PAYMENT_WINDOW


def expire_invoice_if_due(
    db: Session, invoice: Invoice, *, now: datetime | None = None
) -> bool:
    """Cancel an unpaid invoice once its 15-minute payment window has elapsed.

    Invoices with a submitted payment (payment_submitted / pending_review) are
    never touched: the customer has done their part and the SMS match is pending.
    """

    from app.services.review import record_audit

    if invoice.status not in {InvoiceStatus.AWAITING_PAYMENT.value, InvoiceStatus.OVERDUE.value}:
        return False
    if invoice.payment_expires_at is None:
        return False
    current = now or datetime.now(timezone.utc)
    if _as_utc(invoice.payment_expires_at) > current:
        return False

    invoice.status = InvoiceStatus.CANCELLED.value
    record_audit(
        db,
        actor="system:expiry",
        action="invoice.expired",
        target_type="invoice",
        target_id=invoice.id,
        detail=f"{invoice.invoice_number} · payment window expired",
    )
    db.flush()
    return True


def expire_stale_invoices(db: Session, *, now: datetime | None = None) -> int:
    """Cancel every awaiting invoice whose payment window has elapsed."""

    current = now or datetime.now(timezone.utc)
    stale = list(
        db.scalars(
            select(Invoice).where(
                Invoice.payment_expires_at.is_not(None),
                Invoice.payment_expires_at <= current,
                Invoice.status.in_(
                    [InvoiceStatus.AWAITING_PAYMENT.value, InvoiceStatus.OVERDUE.value]
                ),
            )
        )
    )
    expired = 0
    for invoice in stale:
        if expire_invoice_if_due(db, invoice, now=current):
            expired += 1
    return expired


def parse_amount(value: str) -> int:
    """Parse a BDT amount typed by a person into integer poisha."""

    try:
        amount = Decimal((value or "").replace(",", "").strip())
    except InvalidOperation as exc:
        raise ValueError(
            "Enter the amount in BDT, for example 1500 or 1500.50."
        ) from exc
    if not amount.is_finite() or amount <= 0:
        raise ValueError("The amount must be greater than zero.")
    if amount.as_tuple().exponent < -2:  # type: ignore[operator]
        raise ValueError("The amount can have at most two decimal places.")
    return int((amount * 100).quantize(Decimal(1)))


def create_invoice(
    db: Session,
    *,
    client_name: str,
    description: str,
    amount_poisha: int,
    client_email: str | None = None,
    client_phone: str | None = None,
    due_date: date | None = None,
    notes: str | None = None,
    redirect_url: str | None = None,
) -> Invoice:
    if amount_poisha <= 0:
        raise ValueError("Invoice amount must be greater than zero.")

    invoice = Invoice(
        public_token=secrets.token_urlsafe(32),
        invoice_number=f"INV-{date.today():%Y%m%d}-{secrets.token_hex(3).upper()}",
        client_name=client_name.strip(),
        client_email=client_email.strip() if client_email else None,
        client_phone=client_phone.strip() if client_phone else None,
        description=description.strip(),
        amount_poisha=amount_poisha,
        currency="BDT",
        status=InvoiceStatus.DRAFT.value,
        issue_date=date.today(),
        due_date=due_date,
        notes=notes.strip() if notes else None,
        redirect_url=normalize_redirect_url(redirect_url),
    )
    db.add(invoice)
    db.flush()
    return invoice


def add_payment_account(
    db: Session,
    *,
    provider: str,
    label: str,
    account_number: str,
    account_holder: str,
    account_type: str = "personal",
    instructions: str | None = None,
    sort_order: int = 0,
    active: bool = True,
) -> PaymentAccount:
    account = PaymentAccount(
        provider=provider.strip().lower(),
        label=label.strip(),
        account_number=account_number.strip(),
        account_holder=account_holder.strip(),
        account_type=account_type.strip().lower(),
        instructions=instructions.strip() if instructions else None,
        sort_order=sort_order,
        active=active,
    )
    db.add(account)
    db.flush()
    return account


def create_device(db: Session, *, name: str, platform: str = "android") -> tuple[Device, str]:
    token = generate_device_token()
    device = Device(
        name=name.strip(),
        platform=platform.strip().lower(),
        token_hash=hash_token(token),
        status=DeviceStatus.ACTIVE.value,
    )
    db.add(device)
    db.flush()
    return device, token


def create_pairing_code(
    db: Session, device: Device, *, now: datetime | None = None
) -> str:
    """Issue a one-time pairing code that expires in ten minutes."""

    if device.status != DeviceStatus.ACTIVE.value:
        raise ValueError("Only an active phone can be paired.")
    current = now or datetime.now(timezone.utc)
    # Issuing a fresh QR code invalidates any older unused code for this phone.
    previous = db.scalars(
        select(DevicePairingCode).where(
            DevicePairingCode.device_id == device.id,
            DevicePairingCode.used_at.is_(None),
        )
    )
    for record in previous:
        record.used_at = current
    code = secrets.token_urlsafe(24)
    db.add(
        DevicePairingCode(
            device_id=device.id,
            code_hash=hash_token(code),
            expires_at=current + PAIRING_CODE_TTL,
            created_at=current,
        )
    )
    db.flush()
    return code


def exchange_pairing_code(
    db: Session, code: str, *, now: datetime | None = None
) -> tuple[Device, str]:
    """Trade a valid unused pairing code for a fresh device token."""

    raw = (code or "").strip()
    if not raw:
        raise ValueError("Pairing code is invalid or expired.")
    current = now or datetime.now(timezone.utc)
    record = db.scalar(
        select(DevicePairingCode)
        .where(DevicePairingCode.code_hash == hash_token(raw))
        .with_for_update()
    )
    if record is None or record.used_at is not None:
        raise ValueError("Pairing code is invalid or expired.")
    if _as_utc(record.expires_at) <= current:
        raise ValueError("Pairing code is invalid or expired.")
    device = db.get(Device, record.device_id)
    if device is None or device.status != DeviceStatus.ACTIVE.value:
        raise ValueError("Pairing code is invalid or expired.")
    token = rotate_device_token(db, device)
    record.used_at = current
    db.flush()
    return device, token


def rotate_device_token(db: Session, device: Device) -> str:
    """Issue a fresh token for an active phone and invalidate the old one."""

    if device.status != DeviceStatus.ACTIVE.value:
        raise ValueError("Only an active phone can be paired again.")

    token = generate_device_token()
    device.token_hash = hash_token(token)
    db.flush()
    return token


def get_invoice_by_token(db: Session, token: str) -> Invoice | None:
    return db.scalar(select(Invoice).where(Invoice.public_token == token))


def get_active_accounts(db: Session) -> list[PaymentAccount]:
    return list(
        db.scalars(
            select(PaymentAccount)
            .where(PaymentAccount.active.is_(True))
            .order_by(PaymentAccount.sort_order, PaymentAccount.id)
        )
    )


def get_latest_submission(db: Session, invoice_id: int) -> PaymentSubmission | None:
    return db.scalar(
        select(PaymentSubmission)
        .where(PaymentSubmission.invoice_id == invoice_id)
        .order_by(PaymentSubmission.id.desc())
        .limit(1)
    )


def mark_overdue_invoices(db: Session) -> int:
    """Flag past-due unpaid invoices as overdue.

    Money in flight (submitted or awaiting review) is deliberately left alone:
    a payment may already have arrived.
    """

    from app.services.review import record_audit

    overdue = list(
        db.scalars(
            select(Invoice).where(
                Invoice.due_date.is_not(None),
                Invoice.due_date < date.today(),
                Invoice.status.in_(
                    [InvoiceStatus.SENT.value, InvoiceStatus.AWAITING_PAYMENT.value]
                ),
            )
        )
    )
    for invoice in overdue:
        invoice.status = InvoiceStatus.OVERDUE.value
        record_audit(
            db,
            actor="system:overdue",
            action="invoice.overdue",
            target_type="invoice",
            target_id=invoice.id,
            detail=f"{invoice.invoice_number} · due {invoice.due_date}",
        )
    db.flush()
    return len(overdue)
