from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import (
    DeviceStatus,
    InvoiceStatus,
    SmsMatchStatus,
    SmsParseStatus,
    SubmissionStatus,
)
from app.models.webhook_delivery import WebhookDelivery


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint("amount_poisha > 0", name="ck_invoice_amount_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    invoice_number: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    external_id: Mapped[str | None] = mapped_column(
        String(120), nullable=True, unique=True, index=True
    )
    client_name: Mapped[str] = mapped_column(String(120))
    client_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    description: Mapped[str] = mapped_column(String(500))
    amount_poisha: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3), default="BDT")
    status: Mapped[str] = mapped_column(
        String(32), default=InvoiceStatus.DRAFT.value, index=True
    )
    issue_date: Mapped[date] = mapped_column(Date, default=date.today)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    redirect_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    payment_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    submissions: Mapped[list[PaymentSubmission]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="PaymentSubmission.id"
    )
    ledger_entries: Mapped[list[LedgerEntry]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    webhook_deliveries: Mapped[list[WebhookDelivery]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="WebhookDelivery.id.desc()"
    )


class PaymentAccount(Base):
    __tablename__ = "payment_accounts"
    __table_args__ = (
        UniqueConstraint("provider", "account_number", name="uq_account_provider_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), index=True)
    label: Mapped[str] = mapped_column(String(80))
    account_number: Mapped[str] = mapped_column(String(64))
    account_holder: Mapped[str] = mapped_column(String(120))
    account_type: Mapped[str] = mapped_column(String(32), default="personal")
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    last_balance_poisha: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_balance_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    submissions: Mapped[list[PaymentSubmission]] = relationship(back_populates="payment_account")


class PaymentSubmission(Base):
    __tablename__ = "payment_submissions"
    __table_args__ = (
        UniqueConstraint("transaction_id", name="uq_submission_trx"),
        CheckConstraint("amount_poisha > 0", name="ck_submission_amount_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    payment_account_id: Mapped[int] = mapped_column(
        ForeignKey("payment_accounts.id"), index=True
    )
    sender_number: Mapped[str] = mapped_column(String(32))
    transaction_id: Mapped[str] = mapped_column(String(80))
    amount_poisha: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(
        String(32), default=SubmissionStatus.PENDING.value, index=True
    )
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    invoice: Mapped[Invoice] = relationship(back_populates="submissions")
    payment_account: Mapped[PaymentAccount] = relationship(back_populates="submissions")
    ledger_entries: Mapped[list[LedgerEntry]] = relationship(back_populates="submission")


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    platform: Mapped[str] = mapped_column(String(40), default="android")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(
        String(32), default=DeviceStatus.ACTIVE.value, index=True
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    sms_events: Mapped[list[SmsEvent]] = relationship(back_populates="device")
    pairing_codes: Mapped[list[DevicePairingCode]] = relationship(
        back_populates="device", cascade="all, delete-orphan"
    )


class DevicePairingCode(Base):
    """Short-lived, one-time code exchanged for a device token by the app."""

    __tablename__ = "device_pairing_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    device: Mapped[Device] = relationship(back_populates="pairing_codes")


class SmsEvent(Base):
    __tablename__ = "sms_events"
    __table_args__ = (
        CheckConstraint(
            "amount_poisha IS NULL OR amount_poisha > 0",
            name="ck_sms_amount_positive",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), index=True)
    provider: Mapped[str] = mapped_column(String(32), default="unknown", index=True)
    sender_id: Mapped[str] = mapped_column(String(80))
    message_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    transaction_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    amount_poisha: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    balance_poisha: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    balance_before_poisha: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sender_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    parse_status: Mapped[str] = mapped_column(
        String(32), default=SmsParseStatus.FAILED.value, index=True
    )
    parse_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    match_status: Mapped[str] = mapped_column(
        String(32), default=SmsMatchStatus.NOT_APPLICABLE.value, index=True
    )
    match_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    matched_submission_id: Mapped[int | None] = mapped_column(
        ForeignKey("payment_submissions.id"), nullable=True, index=True
    )
    matched_invoice_id: Mapped[int | None] = mapped_column(
        ForeignKey("invoices.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    device: Mapped[Device] = relationship(back_populates="sms_events")
    matched_submission: Mapped[PaymentSubmission | None] = relationship()


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    totp_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    sessions: Mapped[list[AdminSession]] = relationship(
        back_populates="admin_user", cascade="all, delete-orphan"
    )
    recovery_codes: Mapped[list[AdminRecoveryCode]] = relationship(
        back_populates="admin_user", cascade="all, delete-orphan"
    )

    @property
    def mfa_enabled(self) -> bool:
        return bool(self.totp_secret and self.totp_confirmed_at)


class AdminRecoveryCode(Base):
    __tablename__ = "admin_recovery_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin_user_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    admin_user: Mapped[AdminUser] = relationship(back_populates="recovery_codes")


class AdminSession(Base):
    __tablename__ = "admin_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin_user_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    mfa_verified: Mapped[bool] = mapped_column(Boolean, default=True)

    admin_user: Mapped[AdminUser] = relationship(back_populates="sessions")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(80), index=True)
    target_type: Mapped[str] = mapped_column(String(40))
    target_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        UniqueConstraint("submission_id", "entry_type", name="uq_ledger_submission_type"),
        CheckConstraint("amount_poisha > 0", name="ck_ledger_amount_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    submission_id: Mapped[int | None] = mapped_column(
        ForeignKey("payment_submissions.id"), nullable=True, index=True
    )
    entry_type: Mapped[str] = mapped_column(String(32), default="charge")
    amount_poisha: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3), default="BDT")
    description: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    invoice: Mapped[Invoice] = relationship(back_populates="ledger_entries")
    submission: Mapped[PaymentSubmission | None] = relationship(back_populates="ledger_entries")


class ApiKey(Base):
    """A server-to-server credential for the owner's other websites.

    The full key is shown once at creation; only its SHA-256 hash is stored.
    Scopes are comma-separated, for example ``invoices:read,invoices:write``.
    """

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    prefix: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    scopes: Mapped[str] = mapped_column(String(255), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    @property
    def scope_list(self) -> list[str]:
        return [item.strip() for item in (self.scopes or "").split(",") if item.strip()]

    def has_scope(self, scope: str | None) -> bool:
        if not scope:
            return True
        return scope in self.scope_list


class IdempotencyKey(Base):
    """Persisted idempotency key for POST /api/v1/invoices.

    Prevents duplicate invoice creation when Poricroma retries the same request.
    """

    __tablename__ = "idempotency_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class RateLimitEntry(Base):
    """Fixed-window rate limit counter per API key prefix."""

    __tablename__ = "rate_limit_entries"

    __table_args__ = (
        UniqueConstraint("key_prefix", "window_start", name="uq_rate_limit_prefix_window"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key_prefix: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    request_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class LoginAttempt(Base):
    """Records failed admin login attempts for brute-force protection."""

    __tablename__ = "login_attempts"

    __table_args__ = (
        Index("ix_login_attempts_email_window", "email", "window_start"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
