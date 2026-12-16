from __future__ import annotations

from sqlalchemy import select

from app.models import PaymentAccount, PaymentSubmission, SmsEvent
from app.models.enums import InvoiceStatus, SubmissionStatus
from app.services.invoices import create_invoice
from app.services.settings_store import set_setting


def _enable_balance_check(db) -> None:
    set_setting(db, "balance_verify", "true")
    db.commit()


def _sms(client, token: str, message: str, sender_id: str = "bKash"):
    return client.post(
        "/api/v1/sms/events",
        headers={"Authorization": f"Bearer {token}"},
        json={"sender_id": sender_id, "message": message},
    )


def _submit(client, invoice, account, transaction_id: str = "TRX123456"):
    return client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"sender_number": "01712345678", "transaction_id": transaction_id},
        follow_redirects=False,
    )


def test_ingest_stores_balance_and_previous_balance(client, db, device_token, invoice_bundle):
    _account_bundle = invoice_bundle

    _sms(
        client,
        device_token,
        "You have received Tk 5.00 from 01900000000. TrxID BASE0001. "
        "Your new balance is Tk 100.00.",
    )
    _sms(
        client,
        device_token,
        "You have received Tk 10.00 from 01700000000. TrxID PAY0002. "
        "Your new balance is Tk 110.00.",
    )

    first, second = db.scalars(select(SmsEvent).order_by(SmsEvent.id)).all()
    assert first.balance_poisha == 10000
    assert first.balance_before_poisha is None
    assert second.balance_poisha == 11000
    assert second.balance_before_poisha == 10000


def test_outgoing_sms_moves_the_balance_snapshot(client, db, device_token, invoice_bundle):
    account = invoice_bundle[1]

    _sms(
        client,
        device_token,
        "You have sent Tk 20.00 to 01700000000. TrxID OUT0001. "
        "Your new balance is Tk 80.00.",
    )

    db.refresh(account)
    assert account.last_balance_poisha == 8000


def test_balance_match_allows_auto_approval(client, db, device_token, invoice_bundle):
    _invoice_fixture = invoice_bundle
    _enable_balance_check(db)

    account = invoice_bundle[1]
    invoice = create_invoice(
        db, client_name="Balance Client", description="Balance test", amount_poisha=1000
    )
    db.commit()

    _sms(
        client,
        device_token,
        "You have received Tk 5.00 from 01900000000. TrxID BASE0001. "
        "Your new balance is Tk 100.00.",
    )
    _sms(
        client,
        device_token,
        "You have received Tk 10.00 from 01712345678. TrxID TRX123456. "
        "Your new balance is Tk 110.00.",
    )
    _submit(client, invoice, account)

    db.refresh(invoice)
    assert invoice.status == InvoiceStatus.PAID.value
    submission = db.scalar(
        select(PaymentSubmission).where(PaymentSubmission.invoice_id == invoice.id)
    )
    assert submission.status == SubmissionStatus.APPROVED.value
    assert "balance matched" in submission.review_note


def test_balance_mismatch_holds_the_payment_for_review(
    client, db, device_token, invoice_bundle
):
    _enable_balance_check(db)
    account = invoice_bundle[1]
    invoice = create_invoice(
        db, client_name="Balance Client", description="Wrong balance", amount_poisha=1000
    )
    db.commit()

    _sms(
        client,
        device_token,
        "You have received Tk 5.00 from 01900000000. TrxID BASE0001. "
        "Your new balance is Tk 100.00.",
    )
    _sms(
        client,
        device_token,
        "You have received Tk 10.00 from 01712345678. TrxID TRX123456. "
        "Your new balance is Tk 105.00.",
    )
    _submit(client, invoice, account)

    db.refresh(invoice)
    assert invoice.status == InvoiceStatus.PENDING_REVIEW.value
    submission = db.scalar(
        select(PaymentSubmission).where(PaymentSubmission.invoice_id == invoice.id)
    )
    assert submission.status == SubmissionStatus.PENDING_REVIEW.value
    assert "Balance check failed" in submission.review_note
    assert "105.00" in submission.review_note


def test_first_sms_has_no_baseline_so_it_waits_for_review(
    client, db, device_token, invoice_bundle
):
    _enable_balance_check(db)
    account = invoice_bundle[1]
    invoice = create_invoice(
        db, client_name="Balance Client", description="No baseline", amount_poisha=1000
    )
    db.commit()

    _sms(
        client,
        device_token,
        "You have received Tk 10.00 from 01712345678. TrxID TRX123456. "
        "Your new balance is Tk 110.00.",
    )
    _submit(client, invoice, account)

    db.refresh(invoice)
    assert invoice.status == InvoiceStatus.PENDING_REVIEW.value
    submission = db.scalar(
        select(PaymentSubmission).where(PaymentSubmission.invoice_id == invoice.id)
    )
    assert "No previous balance" in submission.review_note


def test_missing_balance_in_sms_waits_for_review(
    client, db, device_token, invoice_bundle
):
    _enable_balance_check(db)
    account = invoice_bundle[1]
    invoice = create_invoice(
        db, client_name="Balance Client", description="No balance in SMS", amount_poisha=1000
    )
    db.commit()

    _sms(
        client,
        device_token,
        "You have received Tk 10.00 from 01712345678. TrxID TRX123456.",
    )
    _submit(client, invoice, account)

    db.refresh(invoice)
    assert invoice.status == InvoiceStatus.PENDING_REVIEW.value
    submission = db.scalar(
        select(PaymentSubmission).where(PaymentSubmission.invoice_id == invoice.id)
    )
    assert "does not include a balance" in submission.review_note


def test_balance_check_off_keeps_previous_behaviour(
    client, db, device_token, invoice_bundle
):
    account = invoice_bundle[1]
    invoice = create_invoice(
        db, client_name="Balance Client", description="Check disabled", amount_poisha=1000
    )
    db.commit()

    _sms(
        client,
        device_token,
        "You have received Tk 10.00 from 01712345678. TrxID TRX123456. "
        "Your new balance is Tk 105.00.",
    )
    _submit(client, invoice, account)

    db.refresh(invoice)
    assert invoice.status == InvoiceStatus.PAID.value


def test_two_accounts_for_one_wallet_force_a_review(
    client, db, device_token, invoice_bundle
):
    from app.services.invoices import add_payment_account

    _enable_balance_check(db)
    account = invoice_bundle[1]
    add_payment_account(
        db,
        provider="bkash",
        label="bKash second",
        account_number="01800000000",
        account_holder="Test Owner",
        sort_order=2,
    )
    invoice = create_invoice(
        db, client_name="Balance Client", description="Ambiguous wallet", amount_poisha=1000
    )
    db.commit()

    _sms(
        client,
        device_token,
        "You have received Tk 10.00 from 01712345678. TrxID TRX123456. "
        "Your new balance is Tk 110.00.",
    )
    _submit(client, invoice, account)

    db.refresh(invoice)
    assert invoice.status == InvoiceStatus.PENDING_REVIEW.value


def test_account_snapshot_is_visible(client, db, device_token, invoice_bundle):
    account: PaymentAccount = invoice_bundle[1]
    _sms(
        client,
        device_token,
        "You have received Tk 5.00 from 01900000000. TrxID BASE0001. "
        "Your new balance is Tk 100.00.",
    )

    db.refresh(account)
    assert account.last_balance_poisha == 10000
    assert account.last_balance_at is not None
