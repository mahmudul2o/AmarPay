from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

PROVIDER_MARKERS = {
    "bkash": ("bkash", "bikash"),
    "nagad": ("nagad",),
    "rocket": ("rocket", "dbbl"),
    "upay": ("upay",),
}

TRX_RE = re.compile(
    r"\b(?:trx\s*id|txn\s*id|trxid|txnid|transaction\s*id|transaction\s*no)\s*[:\-]?\s*"
    r"([A-Za-z0-9]{6,40})\b",
    re.IGNORECASE,
)
AMOUNT_RE = re.compile(
    r"(?:tk\.?|bdt|৳)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)
AMOUNT_AFTER_RE = re.compile(
    r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(?:tk\.?|bdt|৳)",
    re.IGNORECASE,
)
AMOUNT_LABEL_RE = re.compile(
    r"\b(?:amount|received\s+amount|credit\s+amount)\s*[:\-]\s*"
    r"(?:tk\.?|bdt|৳)?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)
PHONE_RE = re.compile(r"(?:\+?88[\-\s]?)?01[3-9](?:[\-\s]?\d){8}")
BALANCE_RE = re.compile(
    r"\bbalance\b\s*(?:is|was|now|:|-)?\s*(?:tk\.?|bdt|৳)?\s*"
    r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)
SENDER_LABEL_RE = re.compile(
    r"\bsender(?:\s+number)?\s*[:\-]\s*((?:\+?88[\-\s]?)?01[3-9](?:[\-\s]?\d){8})",
    re.IGNORECASE,
)
INCOMING_RE = re.compile(
    r"\b(received|credited|deposited|you have got|money received)\b", re.IGNORECASE
)
OUTGOING_RE = re.compile(
    r"\b(sent|paid|payment successful|withdrawn|cash out|transfer successful|debited)\b",
    re.IGNORECASE,
)
SENSITIVE_RE = re.compile(r"\b(otp|one[- ]time password|verification code|pin)\b", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedSms:
    provider: str | None
    transaction_id: str | None
    amount_poisha: int | None
    sender_number: str | None
    is_incoming_credit: bool
    error: str | None = None
    balance_poisha: int | None = None

    @property
    def is_complete(self) -> bool:
        return bool(self.transaction_id and self.amount_poisha and not self.error)


def infer_provider(sender_id: str, message: str, provider_hint: str | None = None) -> str | None:
    blob = f"{sender_id} {message}".lower()
    for provider, markers in PROVIDER_MARKERS.items():
        if any(marker in blob for marker in markers):
            return provider

    hint = (provider_hint or "").strip().lower()
    if hint in PROVIDER_MARKERS:
        return hint
    return None


def _normalise_phone(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    if digits.startswith("88") and len(digits) == 13:
        digits = digits[2:]
    if len(digits) == 11 and re.fullmatch(r"01[3-9]\d{8}", digits):
        return digits
    return None


def _amount_to_poisha(raw: str) -> int:
    cleaned = raw.replace(",", "")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError("Could not read the amount from the wallet message.") from exc

    if amount <= 0:
        raise ValueError("The wallet message amount is not positive.")
    if amount.as_tuple().exponent < -2:  # type: ignore[operator]
        raise ValueError("The wallet message amount has more than two decimal places.")
    return int((amount * 100).quantize(Decimal(1)))


def _balance_to_poisha(raw: str) -> int:
    """A wallet balance can legitimately be zero, unlike a transaction amount."""

    cleaned = raw.replace(",", "")
    try:
        balance = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError("Could not read the balance from the wallet message.") from exc

    if balance < 0:
        raise ValueError("The wallet balance cannot be negative.")
    if balance.as_tuple().exponent < -2:  # type: ignore[operator]
        raise ValueError("The wallet balance has more than two decimal places.")
    return int((balance * 100).quantize(Decimal(1)))


def parse_sms(sender_id: str, message: str, provider_hint: str | None = None) -> ParsedSms:
    body = " ".join((message or "").split())
    provider = infer_provider(sender_id, body, provider_hint)

    if not body:
        return ParsedSms(provider, None, None, None, False, "Empty SMS body.")

    if SENSITIVE_RE.search(body):
        return ParsedSms(
            provider,
            None,
            None,
            None,
            False,
            "Ignored a message that appears to contain an OTP or PIN.",
        )

    trx_match = TRX_RE.search(body)
    transaction_id = trx_match.group(1).upper() if trx_match else None

    amount_match = (
        AMOUNT_LABEL_RE.search(body) or AMOUNT_RE.search(body) or AMOUNT_AFTER_RE.search(body)
    )
    amount_poisha = None
    amount_error = None
    if amount_match:
        try:
            amount_poisha = _amount_to_poisha(amount_match.group(1))
        except ValueError as exc:
            amount_error = str(exc)
    else:
        amount_error = "Could not find an amount in the wallet message."

    sender_match = SENDER_LABEL_RE.search(body)
    if sender_match:
        sender_number = _normalise_phone(sender_match.group(1))
    else:
        phone_match = PHONE_RE.search(body)
        sender_number = _normalise_phone(phone_match.group(0) if phone_match else None)

    balance_poisha = None
    balance_match = BALANCE_RE.search(body)
    if balance_match:
        try:
            balance_poisha = _balance_to_poisha(balance_match.group(1))
        except ValueError:
            balance_poisha = None

    is_outgoing = bool(OUTGOING_RE.search(body))
    is_incoming = bool(INCOMING_RE.search(body)) and not is_outgoing

    # Some wallets use a labelled credit receipt ("Amount:", "Sender:", "TxnID:")
    # without the words "received" or "credited".
    if (
        not is_incoming
        and not is_outgoing
        and sender_match
        and AMOUNT_LABEL_RE.search(body)
        and trx_match
    ):
        is_incoming = True

    error = amount_error
    if not transaction_id:
        error = "Could not find a transaction ID in the wallet message."

    return ParsedSms(
        provider=provider,
        transaction_id=transaction_id,
        amount_poisha=amount_poisha,
        sender_number=sender_number,
        is_incoming_credit=is_incoming,
        error=error,
        balance_poisha=balance_poisha,
    )
