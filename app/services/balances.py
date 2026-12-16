from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PaymentAccount, PaymentSubmission, SmsEvent
from app.models.enums import SmsParseStatus


@dataclass(frozen=True)
class BalanceCheck:
    """The result of comparing an SMS's stated balance with the ledger maths."""

    status: str
    note: str
    expected_poisha: int | None = None
    actual_poisha: int | None = None
    previous_poisha: int | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def format_poisha(amount_poisha: int | None) -> str:
    if amount_poisha is None:
        return "unknown"
    return f"৳{amount_poisha / 100:,.2f}"


def parse_balance_poisha(value: str) -> int:
    """Parse a non-negative BDT balance typed by an owner into integer poisha."""

    try:
        amount = Decimal((value or "").replace(",", "").strip())
    except InvalidOperation as exc:
        raise ValueError(
            "Enter the balance in BDT, for example 1500 or 1500.50."
        ) from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError("The balance cannot be negative.")
    if amount.as_tuple().exponent < -2:  # type: ignore[operator]
        raise ValueError("The balance can have at most two decimal places.")
    return int((amount * 100).quantize(Decimal(1)))


def set_account_balance(
    db: Session, account: PaymentAccount, balance_poisha: int
) -> None:
    """Update a wallet account's current tracked balance snapshot."""

    account.last_balance_poisha = balance_poisha
    account.last_balance_at = datetime.now(timezone.utc)
    db.flush()


@dataclass(frozen=True)
class SubmissionBalanceAssessment:
    """Whether manually approving a submission needs a wallet balance decision."""

    needs_prompt: bool
    reason: str | None = None
    current_balance_poisha: int | None = None
    previous_balance_poisha: int | None = None
    sms_balance_poisha: int | None = None
    expected_balance_poisha: int | None = None
    target_balance_poisha: int | None = None
    sms_event: SmsEvent | None = None


def assess_submission_balance(
    db: Session, submission: PaymentSubmission
) -> SubmissionBalanceAssessment:
    """Compare a pending submission and its SMS against the wallet's current balance."""

    account = submission.payment_account
    invoice = submission.invoice
    sms_event = db.scalar(
        select(SmsEvent)
        .where(SmsEvent.transaction_id == submission.transaction_id)
        .order_by(SmsEvent.received_at.desc(), SmsEvent.id.desc())
    )
    credited = (
        sms_event.amount_poisha
        if sms_event is not None and sms_event.amount_poisha is not None
        else (invoice.amount_poisha if invoice is not None else submission.amount_poisha)
    )
    current = account.last_balance_poisha if account is not None else None

    if sms_event is not None and sms_event.balance_poisha is not None and account is not None:
        check = verify_credit(sms_event, account, credited)
        sms_bal = sms_event.balance_poisha
        expected = check.expected_poisha
        if expected is None and current is not None and current != sms_bal:
            expected = current + credited

        if not check.ok or current != sms_bal:
            reason = check.note
            if check.ok and current != sms_bal:
                reason = (
                    f"Wallet current balance is {format_poisha(current)}, "
                    f"but the SMS shows {format_poisha(sms_bal)}."
                )
            return SubmissionBalanceAssessment(
                needs_prompt=True,
                reason=reason,
                current_balance_poisha=current,
                previous_balance_poisha=sms_event.balance_before_poisha,
                sms_balance_poisha=sms_bal,
                expected_balance_poisha=expected,
                target_balance_poisha=sms_bal,
                sms_event=sms_event,
            )

        return SubmissionBalanceAssessment(
            needs_prompt=False,
            current_balance_poisha=current,
            previous_balance_poisha=sms_event.balance_before_poisha,
            sms_balance_poisha=sms_bal,
            expected_balance_poisha=expected,
            target_balance_poisha=sms_bal,
            sms_event=sms_event,
        )

    if account is not None and current is not None:
        target = current + credited
        return SubmissionBalanceAssessment(
            needs_prompt=True,
            reason=(
                f"No balance figure was included in an SMS. Current wallet balance "
                f"is {format_poisha(current)}; adding {format_poisha(credited)} "
                f"gives {format_poisha(target)}."
            ),
            current_balance_poisha=current,
            expected_balance_poisha=target,
            target_balance_poisha=target,
            sms_event=sms_event,
        )

    return SubmissionBalanceAssessment(
        needs_prompt=False,
        current_balance_poisha=current,
        sms_event=sms_event,
    )


def account_for_provider(db: Session, provider: str | None) -> PaymentAccount | None:
    """Return the wallet account an SMS belongs to, when it is unambiguous.

    A provider with two active accounts cannot be attributed from the message
    text alone, so the caller must not guess. That case falls back to a manual
    review instead of a wrong balance.
    """

    if not provider or provider == "unknown":
        return None
    accounts = list(
        db.scalars(
            select(PaymentAccount).where(
                PaymentAccount.provider == provider,
                PaymentAccount.active.is_(True),
            )
        )
    )
    return accounts[0] if len(accounts) == 1 else None


def capture_balance(db: Session, event: SmsEvent) -> None:
    """Record the balance before this SMS and move the account snapshot forward.

    Called once at ingest, before matching, so ``balance_before_poisha`` is a
    stable fact even if the customer submits their TrxID minutes later. Both
    credits and debits carry a balance, and both must advance the snapshot or
    the next comparison would be wrong.
    """

    account = account_for_provider(db, event.provider)
    if account is None:
        return

    if event.balance_poisha is None:
        return

    received_at = _as_utc(event.received_at)
    if account.last_balance_at is not None:
        previous_at = _as_utc(account.last_balance_at)
        if received_at < previous_at:
            # An older SMS (usually an inbox backfill) cannot rewind the wallet.
            return
        event.balance_before_poisha = account.last_balance_poisha

    account.last_balance_poisha = event.balance_poisha
    account.last_balance_at = received_at


def verify_credit(
    event: SmsEvent,
    account: PaymentAccount,
    amount_poisha: int,
) -> BalanceCheck:
    """Check that the wallet balance moved by exactly the credited amount."""

    actual = event.balance_poisha
    previous = event.balance_before_poisha

    if event.parse_status != SmsParseStatus.PARSED.value:
        return BalanceCheck("unparsed", "This wallet message could not be parsed.")

    if actual is None:
        return BalanceCheck(
            "missing",
            "This wallet message does not include a balance, so the credit "
            "could not be verified. Approve it by hand after checking the wallet.",
        )

    if previous is None:
        return BalanceCheck(
            "no_baseline",
            f"No previous balance is on record for this wallet, so the new "
            f"balance {format_poisha(actual)} cannot be verified. "
            "Approve this one by hand; the next payment will be checked.",
            actual_poisha=actual,
        )

    expected = previous + amount_poisha
    if actual != expected:
        return BalanceCheck(
            "mismatch",
            f"Balance check failed: {format_poisha(previous)} "
            f"+ {format_poisha(amount_poisha)} should be {format_poisha(expected)}, "
            f"but the SMS says {format_poisha(actual)}. "
            "A wallet SMS may be missing, or this is not the right account.",
            expected_poisha=expected,
            actual_poisha=actual,
            previous_poisha=previous,
        )

    return BalanceCheck(
        "ok",
        f"Balance verified: {format_poisha(previous)} + "
        f"{format_poisha(amount_poisha)} = {format_poisha(actual)}.",
        expected_poisha=expected,
        actual_poisha=actual,
        previous_poisha=previous,
    )
