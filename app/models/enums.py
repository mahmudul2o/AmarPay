from enum import StrEnum


class InvoiceStatus(StrEnum):
    DRAFT = "draft"
    SENT = "sent"
    AWAITING_PAYMENT = "awaiting_payment"
    PAYMENT_SUBMITTED = "payment_submitted"
    PENDING_REVIEW = "pending_review"
    PAID = "paid"
    OVERDUE = "overdue"
    CANCELLED = "cancelled"


class SubmissionStatus(StrEnum):
    PENDING = "pending"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class SmsParseStatus(StrEnum):
    PARSED = "parsed"
    IGNORED = "ignored"
    FAILED = "failed"


class SmsMatchStatus(StrEnum):
    UNMATCHED = "unmatched"
    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    NOT_APPLICABLE = "not_applicable"


class DeviceStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"


PROVIDER_LABELS = {
    "bkash": "bKash",
    "nagad": "Nagad",
    "rocket": "Rocket",
    "upay": "Upay",
    "other": "Other wallet",
}
