from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PaymentAccount, SmsEvent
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
