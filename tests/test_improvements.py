import re
from datetime import date, timedelta

from sqlalchemy import select

from app.core.security import hash_password
from app.models import AdminUser, Invoice, LedgerEntry, PaymentSubmission
from app.models.enums import InvoiceStatus, SubmissionStatus
from app.services.invoices import create_invoice, mark_overdue_invoices
from app.services.settings_store import set_setting
from scripts.backup_db import backup

PASSWORD = "test-password-123"


def _make_admin(db) -> AdminUser:
    user = AdminUser(
        email="owner@example.com",
        display_name="Test Owner",
        password_hash=hash_password(PASSWORD),
        active=True,
    )
    db.add(user)
    db.commit()
    return user


def _form_token(client, path="/admin/login", field="form_token") -> str:
    response = client.get(path)
    assert response.status_code == 200
    match = re.search(rf'name="{field}" value="([^"]+)"', response.text)
    assert match is not None
    return match.group(1)


def _login(client):
    token = _form_token(client)
    return client.post(
        "/admin/login",
        data={
            "email": "owner@example.com",
            "password": PASSWORD,
            "next": "/admin",
            "form_token": token,
        },
        follow_redirects=False,
    )


def _csrf(client) -> str:
    return _form_token(client, path="/admin", field="csrf_token")


def _submit(client, invoice, account, transaction_id="TRX123456"):
    return client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"sender_number": "01712345678", "transaction_id": transaction_id},
        follow_redirects=False,
    )


def _sms(
    client,
    device_token,
    *,
    amount="1,500.00",
    balance="2,000.00",
    transaction_id="TRX123456",
):
    response = client.post(
        "/api/v1/sms/events",
        headers={"Authorization": f"Bearer {device_token}"},
        json={
            "sender_id": "bKash",
            "message": (
                f"You have received Tk {amount} from 01712345678. "
                f"TrxID {transaction_id}. Your new balance is Tk {balance}."
            ),
        },
    )
    assert response.status_code == 200, response.text
    return response


def test_security_headers_are_present(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_payment_form_is_rate_limited(client, invoice_bundle):
    invoice, account = invoice_bundle

    for index in range(10):
        response = _submit(client, invoice, account, f"TRX{index:06d}")
        assert response.status_code == 303, response.text

    blocked = _submit(client, invoice, account, "TRX999999")

    assert blocked.status_code == 429
    assert "Too many payment attempts" in blocked.text


def test_near_miss_is_held_for_review_not_paid(client, db, invoice_bundle, device_token):
    invoice, account = invoice_bundle
    set_setting(db, "amount_tolerance_poisha", "500")
    db.commit()
    _submit(client, invoice, account)
    _sms(client, device_token, amount="1,499.00")

    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.PENDING_REVIEW.value
    submission = db.scalar(select(PaymentSubmission))
    assert submission.status == SubmissionStatus.PENDING_REVIEW.value
    assert "Amount differs" in submission.review_note
    assert db.scalar(select(LedgerEntry)) is None


def test_amount_beyond_the_window_is_not_paid(client, db, invoice_bundle, device_token):
    invoice, account = invoice_bundle
    set_setting(db, "amount_tolerance_poisha", "500")
    db.commit()
    _submit(client, invoice, account)
    _sms(client, device_token, amount="1,400.00")

    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.PENDING_REVIEW.value
    submission = db.scalar(select(PaymentSubmission))
    assert "does not match the submitted amount" in submission.review_note
    assert db.scalar(select(LedgerEntry)) is None


def test_exact_match_records_the_full_invoice_amount(
    client, db, invoice_bundle, device_token
):
    invoice, account = invoice_bundle
    _submit(client, invoice, account)
    _sms(client, device_token)

    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.PAID.value
    entry = db.scalar(select(LedgerEntry))
    assert entry.amount_poisha == invoice.amount_poisha


def test_mark_overdue_leaves_money_in_flight_alone(db):
    yesterday = date.today() - timedelta(days=1)

    awaiting = create_invoice(
        db, client_name="A", description="Awaiting", amount_poisha=1000, due_date=yesterday
    )
    awaiting.status = InvoiceStatus.AWAITING_PAYMENT.value
    submitted = create_invoice(
        db, client_name="B", description="Submitted", amount_poisha=1000, due_date=yesterday
    )
    submitted.status = InvoiceStatus.PAYMENT_SUBMITTED.value
    reviewing = create_invoice(
        db, client_name="C", description="Review", amount_poisha=1000, due_date=yesterday
    )
    reviewing.status = InvoiceStatus.PENDING_REVIEW.value
    future = create_invoice(
        db,
        client_name="D",
        description="Future",
        amount_poisha=1000,
        due_date=date.today() + timedelta(days=3),
    )
    future.status = InvoiceStatus.AWAITING_PAYMENT.value
    db.commit()

    marked = mark_overdue_invoices(db)
    db.commit()

    assert marked == 1
    db.expire_all()
    assert db.get(Invoice, awaiting.id).status == InvoiceStatus.OVERDUE.value
    assert db.get(Invoice, submitted.id).status == InvoiceStatus.PAYMENT_SUBMITTED.value
    assert db.get(Invoice, reviewing.id).status == InvoiceStatus.PENDING_REVIEW.value
    assert db.get(Invoice, future.id).status == InvoiceStatus.AWAITING_PAYMENT.value


def test_dashboard_does_not_cancel_an_overdue_pending_review(client, db):
    _make_admin(db)
    _login(client)
    invoice = create_invoice(
        db,
        client_name="Paid client",
        description="Waiting for review",
        amount_poisha=1000,
        due_date=date.today() - timedelta(days=2),
    )
    invoice.status = InvoiceStatus.PENDING_REVIEW.value
    db.commit()

    assert client.get("/admin").status_code == 200

    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.PENDING_REVIEW.value


def test_invoice_list_pagination_renders(client, db):
    _make_admin(db)
    _login(client)
    for index in range(2):
        create_invoice(
            db, client_name=f"Client {index}", description="Page", amount_poisha=1000
        )
    db.commit()

    response = client.get("/admin/invoices?limit=1")

    assert response.status_code == 200
    assert "1 to 1 of 2" in response.text
    assert "Next" in response.text


def test_reconciliation_page_renders(client, db):
    _make_admin(db)
    _login(client)

    response = client.get("/admin/reconciliation")

    assert response.status_code == 200
    assert "Daily wallet reconciliation" in response.text


def test_reconciliation_date_filter_is_used(client, db):
    _make_admin(db)
    _login(client)

    response = client.get("/admin/reconciliation?view_date=2026-12-15")

    assert response.status_code == 200
    assert "2026-12-15" in response.text
    assert 'name="view_date"' in response.text


def test_amount_tolerance_is_set_from_the_controls_page(client, db):
    _make_admin(db)
    _login(client)

    response = client.post(
        "/admin/settings/amount-tolerance",
        data={"action": "set", "amount": "2", "csrf_token": _csrf(client)},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/controls?updated=1"
    page = client.get("/admin/controls?updated=1")
    assert "2.00 BDT" in page.text


def test_auto_approve_switch_lives_on_the_controls_page(client, db):
    _make_admin(db)
    _login(client)
    csrf = _csrf(client)

    response = client.post(
        "/admin/settings/auto-approve",
        data={"enabled": "false", "csrf_token": csrf},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/controls?updated=1"
    assert "Automatic approval" not in client.get("/admin").text
    assert "Turn on auto-approval" in client.get("/admin/controls").text


def test_backup_script_copies_a_sqlite_database(tmp_path):
    source = tmp_path / "amarpay.db"
    source.write_bytes(b"pretend-sqlite-content")

    dest = backup(f"sqlite:///{source}", tmp_path / "backups")

    assert dest.exists()
    assert dest.read_bytes() == b"pretend-sqlite-content"
    assert dest.stat().st_mode & 0o777 == 0o600


def test_email_is_a_noop_without_configuration(monkeypatch):
    from app.services import email

    def explode(*args, **kwargs):
        raise AssertionError("SMTP must not be called when admin_email is unset")

    monkeypatch.setattr(email.smtplib, "SMTP", explode)

    email.send_email("owner@example.com", "subject", "body")
