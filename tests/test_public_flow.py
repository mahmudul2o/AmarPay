from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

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
    assert "Choose mobile banking" in response.text
    assert "bKash" in response.text
    assert account.account_number not in response.text


def test_pay_page_shows_account_and_form(client, invoice_bundle):
    invoice, account = invoice_bundle
    response = client.get(f"/i/{invoice.public_token}/pay/{account.id}")

    assert response.status_code == 200
    assert account.account_number in response.text
    assert "Transaction ID" in response.text
    assert "Confirm payment" in response.text
    assert 'name="sender_number"' not in response.text
    assert "সেন্ড মানি" in response.text
    assert "বিকাশ পেমেন্ট" not in response.text
    assert account.account_holder not in response.text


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


def test_customer_can_submit_with_only_a_transaction_id(client, db, invoice_bundle):
    invoice, account = invoice_bundle
    response = client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"transaction_id": "ONLYTRX123"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    db.expire_all()
    submission = db.scalar(select(PaymentSubmission))
    assert submission is not None
    assert submission.sender_number == ""
    assert submission.transaction_id == "ONLYTRX123"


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


def test_invoice_status_endpoint(client, invoice_bundle):
    invoice, _account = invoice_bundle

    response = client.get(f"/i/{invoice.public_token}/status")

    assert response.status_code == 200
    assert response.json() == {"status": InvoiceStatus.DRAFT.value}
    assert response.headers["cache-control"] == "no-store"


def test_invoice_status_endpoint_hides_unknown_tokens(client):
    response = client.get("/i/does-not-exist/status")

    assert response.status_code == 404
    assert response.json() == {"status": "not_found"}


def test_receipt_requires_a_paid_invoice(client, invoice_bundle):
    invoice, _account = invoice_bundle

    response = client.get(
        f"/i/{invoice.public_token}/receipt",
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == f"/i/{invoice.public_token}"


def test_receipt_shows_the_payment(client, db, invoice_bundle):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.PAID.value
    db.add(
        LedgerEntry(
            invoice_id=invoice.id,
            submission_id=None,
            entry_type="charge",
            amount_poisha=invoice.amount_poisha,
            currency="BDT",
            description="Payment for the invoice",
        )
    )
    db.commit()

    response = client.get(f"/i/{invoice.public_token}/receipt")

    assert response.status_code == 200
    assert "Payment receipt" in response.text
    assert "Amount" in response.text
    assert "৳1,500.00" in response.text
    assert "Manual payment" in response.text


def test_invoice_page_defaults_to_bangla_with_timer_and_language_toggle(
    client, invoice_bundle
):
    invoice, _account = invoice_bundle

    response = client.get(f"/i/{invoice.public_token}")

    assert response.status_code == 200
    assert '<html lang="bn">' in response.text
    assert 'id="countdownTimer"' in response.text
    assert 'id="langToggleBtn"' in response.text
    assert "মোবাইল ব্যাংকিং বেছে নিন" in response.text
    assert "invoice.js?v=" in response.text
    assert "invoice.css?v=" in response.text


def _as_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def test_invoice_first_view_starts_15_minute_window(client, db, invoice_bundle):
    invoice, _account = invoice_bundle

    response = client.get(f"/i/{invoice.public_token}")

    assert response.status_code == 200
    assert 'data-remaining-seconds="' in response.text
    db.expire_all()
    refreshed = db.get(Invoice, invoice.id)
    assert refreshed.status == InvoiceStatus.AWAITING_PAYMENT.value
    assert refreshed.payment_expires_at is not None
    remaining = (
        _as_utc(refreshed.payment_expires_at) - datetime.now(timezone.utc)
    ).total_seconds()
    assert 14 * 60 < remaining <= 15 * 60


def test_expired_unpaid_invoice_is_cancelled_and_redirected(client, db, invoice_bundle):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
    invoice.payment_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    invoice.redirect_url = "https://example.com/result?order=42"
    db.commit()

    response = client.get(f"/i/{invoice.public_token}", follow_redirects=False)

    assert response.status_code == 303
    location = response.headers["location"]
    parts = urlsplit(location)
    assert parts.scheme == "https" and parts.netloc == "example.com"
    assert parts.path == "/result"
    query = parse_qs(parts.query)
    assert query["order"] == ["42"]
    assert query["status"] == ["cancelled"]
    assert query["invoice"] == [invoice.invoice_number]

    db.expire_all()
    refreshed = db.get(Invoice, invoice.id)
    assert refreshed.status == InvoiceStatus.CANCELLED.value


def test_expired_unpaid_status_endpoint_returns_redirect(client, db, invoice_bundle):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
    invoice.payment_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    invoice.redirect_url = "https://example.com/result"
    db.commit()

    response = client.get(f"/i/{invoice.public_token}/status")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == InvoiceStatus.CANCELLED.value
    assert "status=cancelled" in body["redirect_url"]
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.CANCELLED.value


def test_submitted_payment_is_not_cancelled_and_hides_timer(client, db, invoice_bundle):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.PAYMENT_SUBMITTED.value
    invoice.payment_expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db.commit()

    response = client.get(f"/i/{invoice.public_token}")

    assert response.status_code == 200
    assert 'id="countdownTimer"' not in response.text
    assert 'id="langToggleBtn"' in response.text
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.PAYMENT_SUBMITTED.value


def test_paid_invoice_redirects_with_paid_status(client, db, invoice_bundle):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.PAID.value
    invoice.redirect_url = "https://example.com/result"
    db.commit()

    response = client.get(f"/i/{invoice.public_token}", follow_redirects=False)

    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("https://example.com/result?")
    query = parse_qs(urlsplit(location).query)
    assert query["status"] == ["paid"]
    assert query["invoice"] == [invoice.invoice_number]

    status_response = client.get(f"/i/{invoice.public_token}/status")
    assert status_response.json()["redirect_url"] == location


def test_submitting_after_the_window_is_rejected(client, db, invoice_bundle):
    invoice, account = invoice_bundle
    invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
    invoice.payment_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    invoice.redirect_url = "https://example.com/result"
    db.commit()

    response = client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"transaction_id": "LATE12345"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].startswith("https://example.com/result?")
    assert "status=cancelled" in response.headers["location"]
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.CANCELLED.value
    assert db.scalar(select(PaymentSubmission)) is None

def test_duplicate_transaction_id_is_rejected_across_invoices_and_wallets(
    client, db, invoice_bundle
):
    invoice, account = invoice_bundle
    first = client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"transaction_id": "Reused-Trx-123"},
        follow_redirects=False,
    )
    assert first.status_code == 303
    db.expire_all()
    first_submission = db.scalar(select(PaymentSubmission))
    assert first_submission is not None
    assert first_submission.transaction_id == "REUSEDTRX123"

    from app.services.invoices import add_payment_account, create_invoice

    second_invoice = create_invoice(
        db,
        client_name="Second Client",
        description="Another job",
        amount_poisha=150000,
    )
    second_account = add_payment_account(
        db,
        provider="nagad",
        label="Nagad personal",
        account_number="01800000000",
        account_holder="Test Owner",
        sort_order=2,
    )
    db.commit()

    duplicate = client.post(
        f"/i/{second_invoice.public_token}/pay/{second_account.id}",
        data={"transaction_id": "reused trx 123"},
    )

    assert duplicate.status_code == 400
    assert "already been submitted" in duplicate.text
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(PaymentSubmission)) == 1
    assert db.get(Invoice, second_invoice.id).status != InvoiceStatus.PAYMENT_SUBMITTED.value
    from app.models import AuditLog

    audit = db.scalar(
        select(AuditLog).where(AuditLog.action == "submission.duplicate_rejected")
    )
    assert audit is not None
    assert "REUSEDTRX123" in (audit.detail or "")
