from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_token
from app.db.session import get_db
from app.models import Device, SmsEvent
from app.models.enums import DeviceStatus, SmsMatchStatus, SmsParseStatus
from app.schemas.sms import SmsIngestRequest
from app.services.matching import match_sms_event
from app.services.sms_parser import parse_sms

router = APIRouter(prefix="/api/v1", tags=["api"])


def _device_from_header(db: Session, authorization: str | None) -> Device:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing device token.")

    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing device token.")

    device = db.scalar(
        select(Device).where(
            Device.token_hash == hash_token(token),
            Device.status == DeviceStatus.ACTIVE.value,
        )
    )
    if device is None:
        raise HTTPException(status_code=401, detail="Invalid or revoked device token.")
    return device


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "amarpay"}


@router.post("/sms/events")
def ingest_sms(
    payload: SmsIngestRequest,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    device = _device_from_header(db, authorization)
    device.last_seen_at = datetime.now(timezone.utc)

    message_hash = hashlib.sha256(
        f"{payload.sender_id.strip()}\n{payload.message.strip()}".encode()
    ).hexdigest()

    existing = db.scalar(select(SmsEvent).where(SmsEvent.message_hash == message_hash))
    if existing is not None:
        return {"status": "duplicate", "message": "This SMS was already received."}

    parsed = parse_sms(payload.sender_id, payload.message, payload.provider)

    parse_status = SmsParseStatus.FAILED.value
    if parsed.is_complete and parsed.is_incoming_credit:
        parse_status = SmsParseStatus.PARSED.value
    elif not parsed.is_incoming_credit and (
        not parsed.error or "OTP" in (parsed.error or "")
    ):
        parse_status = SmsParseStatus.IGNORED.value

    event = SmsEvent(
        device_id=device.id,
        provider=parsed.provider or "unknown",
        sender_id=payload.sender_id.strip(),
        message_hash=message_hash,
        transaction_id=parsed.transaction_id,
        amount_poisha=parsed.amount_poisha,
        sender_number=parsed.sender_number,
        received_at=_as_utc(payload.received_at) if payload.received_at else datetime.now(timezone.utc),
        parse_status=parse_status,
        parse_error=parsed.error,
        match_status=SmsMatchStatus.NOT_APPLICABLE.value,
    )
    db.add(event)
    db.flush()

    result_status = parse_status
    invoice_number = None
    invoice_status = None
    if parse_status == SmsParseStatus.PARSED.value:
        result_status, note = match_sms_event(db, event)
        event.match_note = note[:255]
        if event.matched_submission_id:
            submission = event.matched_submission
            if submission and submission.invoice:
                invoice_number = submission.invoice.invoice_number
                invoice_status = submission.invoice.status

    db.commit()

    return {
        "status": result_status,
        "transaction_id": event.transaction_id,
        "amount_poisha": event.amount_poisha,
        "invoice_number": invoice_number,
        "invoice_status": invoice_status,
        "error": event.parse_error,
    }
