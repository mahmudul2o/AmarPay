from sqlalchemy import func, select

from app.models import Invoice, LedgerEntry, PaymentSubmission, SmsEvent
from app.models.enums import InvoiceStatus, SubmissionStatus


def test_landing_and_stylesheet_load(client):
    assert client.get("/").status_code == 200
    assert client.get("/static/app.css").status_code == 200


def test_invoice_page_lists_payment_methods(client, invoice_bundle):
    invoice, account = invoice_bundle
    response = client.get(f"/i/{invoice.public_token}")

    assert response.status_code == 200
    assert "Choose a payment method" in response.text
    assert "bKash" in response.text
    assert account.account_number not in response.text


def test_pay_page_shows_account_and_form(client, invoice_bundle):
    invoice, account = invoice_bundle
    response = client.get(f"/i/{invoice.public_token}/pay/{account.id}")

    assert response.status_code == 200
    assert account.account_number in response.text
    assert "Transaction ID" in response.text
    assert "Confirm your payment" in response.text


def test_customer_submission_creates_pending_payment(client, db, invoice_bundle):
    invoice, account = invoice_bundle
    response = client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"sender_number": "01712345678", "transaction_id": "TRX123456"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    db.expire_all()
    refreshed = db.get(Invoice, invoice.id)
    assert refreshed.status == InvoiceStatus.PAYMENT_SUBMITTED.value

    submission = db.scalar(select(PaymentSubmission))
    assert submission is not None
    assert submission.transaction_id == "TRX123456"
    assert submission.sender_number == "01712345678"
    assert submission.status == SubmissionStatus.PENDING.value


def test_invalid_phone_is_rejected(client, invoice_bundle):
    invoice, account = invoice_bundle
    response = client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"sender_number": "123", "transaction_id": "TRX123456"},
    )

    assert response.status_code == 400
    assert "valid Bangladeshi mobile number" in response.text


def test_sms_exact_match_auto_approves_invoice(client, db, invoice_bundle, device_token):
    invoice, account = invoice_bundle
    client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"sender_number": "01712345678", "transaction_id": "TRX123456"},
        follow_redirects=False,
    )

    response = client.post(
        "/api/v1/sms/events",
        headers={"Authorization": f"Bearer {device_token}"},
        json={
            "sender_id": "bKash",
            "message": (
                "You have received Tk 1,500.00 from 01712345678. "
                "TrxID TRX123456. Your new balance is Tk 2,000.00."
            ),
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "matched"

    db.expire_all()
    refreshed = db.get(Invoice, invoice.id)
    assert refreshed.status == InvoiceStatus.PAID.value

    submission = db.scalar(select(PaymentSubmission))
    assert submission.status == SubmissionStatus.APPROVED.value

    ledger = db.scalar(select(LedgerEntry))
    assert ledger is not None
    assert ledger.amount_poisha == 150000


def test_sms_amount_mismatch_stays_pending(client, db, invoice_bundle, device_token):
    invoice, account = invoice_bundle
    client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"sender_number": "01712345678", "transaction_id": "TRX123456"},
        follow_redirects=False,
    )

    response = client.post(
        "/api/v1/sms/events",
        headers={"Authorization": f"Bearer {device_token}"},
        json={
            "sender_id": "bKash",
            "message": (
                "You have received Tk 1,400.00 from 01712345678. "
                "TrxID TRX123456. Your new balance is Tk 2,000.00."
            ),
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "pending_review"

    db.expire_all()
    refreshed = db.get(Invoice, invoice.id)
    assert refreshed.status == InvoiceStatus.PENDING_REVIEW.value
    assert db.scalar(select(LedgerEntry)) is None


def test_duplicate_sms_is_not_processed_twice(client, db, invoice_bundle, device_token):
    invoice, account = invoice_bundle
    client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"sender_number": "01712345678", "transaction_id": "TRX123456"},
        follow_redirects=False,
    )
    payload = {
        "sender_id": "bKash",
        "message": (
            "You have received Tk 1,500.00 from 01712345678. "
            "TrxID TRX123456. Your new balance is Tk 2,000.00."
        ),
    }

    first = client.post(
        "/api/v1/sms/events",
        headers={"Authorization": f"Bearer {device_token}"},
        json=payload,
    )
    second = client.post(
        "/api/v1/sms/events",
        headers={"Authorization": f"Bearer {device_token}"},
        json=payload,
    )

    assert first.json()["status"] == "matched"
    assert second.json()["status"] == "duplicate"
    assert db.scalar(select(func.count()).select_from(SmsEvent)) == 1
    assert db.scalar(select(func.count()).select_from(LedgerEntry)) == 1


def test_sms_requires_a_device_token(client):
    response = client.post(
        "/api/v1/sms/events",
        json={"sender_id": "bKash", "message": "You have received Tk 1.00 from 01712345678. TrxID ABC123."},
    )
    assert response.status_code == 401
