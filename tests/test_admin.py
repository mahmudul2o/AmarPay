import re

from sqlalchemy import select

from app.core.security import hash_password
from app.models import (
    AdminSession,
    AdminUser,
    AuditLog,
    Device,
    DevicePairingCode,
    Invoice,
    LedgerEntry,
    PaymentAccount,
    PaymentSubmission,
)
from app.models.enums import DeviceStatus, InvoiceStatus, SubmissionStatus
from app.services.invoices import add_payment_account, create_invoice


def _form_token(client, path="/admin/login", field="form_token") -> str:
    response = client.get(path)
    assert response.status_code == 200
    match = re.search(rf'name="{field}" value="([^"]+)"', response.text)
    assert match is not None
    return match.group(1)


def _csrf(client) -> str:
    return _form_token(client, path="/admin", field="csrf_token")


def _make_admin(db, email="owner@example.com", password="test-password-123"):
    user = AdminUser(
        email=email,
        display_name="Test Owner",
        password_hash=hash_password(password),
        active=True,
    )
    db.add(user)
    db.commit()
    return user


def _login(client, email="owner@example.com", password="test-password-123"):
    token = _form_token(client)
    return client.post(
        "/admin/login",
        data={"email": email, "password": password, "next": "/admin", "form_token": token},
        follow_redirects=False,
    )


def test_admin_dashboard_requires_login(client):
    response = client.get("/admin", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/admin/login")


def test_admin_login_rejects_wrong_password(client, db):
    _make_admin(db)
    response = _login(client, password="wrong-password-1")

    assert response.status_code == 400
    assert "Email or password is incorrect" in response.text
    assert "amarpay_admin" not in client.cookies


def test_admin_login_and_dashboard(client, db):
    _make_admin(db)
    response = _login(client)

    assert response.status_code == 303
    assert response.headers["location"] == "/admin"
    assert "amarpay_admin" in client.cookies

    dashboard = client.get("/admin")
    assert dashboard.status_code == 200
    assert "Payments at a glance" in dashboard.text
    assert "Automatic approval" not in dashboard.text

    controls = client.get("/admin/controls")
    assert controls.status_code == 200
    assert "Automatic approval" in controls.text
    assert "Wallet balance check" in controls.text
    assert "Near-miss review window" in controls.text


def test_admin_login_is_rate_limited(client, db):
    email = "locked@example.com"
    _make_admin(db, email=email)
    token = _form_token(client)

    for _ in range(5):
        client.post(
            "/admin/login",
            data={
                "email": email,
                "password": "wrong-password-1",
                "next": "/admin",
                "form_token": token,
            },
            follow_redirects=False,
        )

    response = client.post(
        "/admin/login",
        data={
            "email": email,
            "password": "test-password-123",
            "next": "/admin",
            "form_token": token,
        },
        follow_redirects=False,
    )
    assert response.status_code == 429
    assert "Too many failed attempts" in response.text


def test_admin_can_create_an_invoice(client, db):
    _make_admin(db)
    _login(client)

    page = client.get("/admin/invoices/new")
    assert page.status_code == 200
    assert "Create an invoice" in page.text

    response = client.post(
        "/admin/invoices/new",
        data={
            "client_name": "New Client",
            "description": "Landing page",
            "amount": "1,500.50",
            "client_email": "client@example.com",
            "client_phone": "01712345678",
            "due_date": "2027-01-15",
            "notes": "Thanks for your business.",
            "csrf_token": _csrf(client),
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    db.expire_all()
    invoice = db.scalar(select(Invoice))
    assert invoice is not None
    assert invoice.client_name == "New Client"
    assert invoice.amount_poisha == 150050
    assert invoice.due_date.isoformat() == "2027-01-15"
    assert invoice.status == InvoiceStatus.DRAFT.value
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "invoice.created"))
    assert audit is not None


def test_admin_invoice_form_rejects_a_bad_amount(client, db):
    _make_admin(db)
    _login(client)

    response = client.post(
        "/admin/invoices/new",
        data={
            "client_name": "New Client",
            "description": "Landing page",
            "amount": "12.345",
            "csrf_token": _csrf(client),
        },
        follow_redirects=False,
    )

    assert response.status_code == 400
    assert "two decimal places" in response.text
    assert db.scalar(select(Invoice)) is None


def test_manual_approval_pays_invoice(client, db, invoice_bundle):
    invoice, account = invoice_bundle
    _make_admin(db)
    _login(client)

    submission = PaymentSubmission(
        invoice_id=invoice.id,
        payment_account_id=account.id,
        sender_number="01712345678",
        transaction_id="MANUAL123456",
        amount_poisha=invoice.amount_poisha,
        status=SubmissionStatus.PENDING_REVIEW.value,
        review_note="SMS amount did not match.",
    )
    invoice.status = InvoiceStatus.PENDING_REVIEW.value
    db.add(submission)
    db.commit()

    response = client.post(
        f"/admin/submissions/{submission.id}/approve",
        data={"note": "Checked wallet statement", "csrf_token": _csrf(client)},
        follow_redirects=False,
    )

    assert response.status_code == 303
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.PAID.value
    refreshed = db.get(PaymentSubmission, submission.id)
    assert refreshed.status == SubmissionStatus.APPROVED.value
    assert refreshed.review_note == "Checked wallet statement"
    ledger = db.scalar(
        select(LedgerEntry).where(LedgerEntry.submission_id == submission.id)
    )
    assert ledger is not None
    assert ledger.amount_poisha == invoice.amount_poisha
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "submission.approved"))
    assert audit is not None
    assert audit.actor == "owner@example.com"


def test_manual_approval_requires_csrf(client, db, invoice_bundle):
    invoice, account = invoice_bundle
    _make_admin(db)
    _login(client)

    submission = PaymentSubmission(
        invoice_id=invoice.id,
        payment_account_id=account.id,
        sender_number="01712345678",
        transaction_id="MANUAL654321",
        amount_poisha=invoice.amount_poisha,
        status=SubmissionStatus.PENDING_REVIEW.value,
    )
    db.add(submission)
    db.commit()

    response = client.post(
        f"/admin/submissions/{submission.id}/approve",
        data={"note": "no token", "csrf_token": "wrong"},
        follow_redirects=False,
    )

    assert response.status_code == 400
    db.expire_all()
    assert db.get(Invoice, invoice.id).status != InvoiceStatus.PAID.value


def test_rejection_returns_invoice_to_awaiting_payment(client, db, invoice_bundle):
    invoice, account = invoice_bundle
    _make_admin(db)
    _login(client)

    submission = PaymentSubmission(
        invoice_id=invoice.id,
        payment_account_id=account.id,
        sender_number="01712345678",
        transaction_id="REJECT123456",
        amount_poisha=invoice.amount_poisha,
        status=SubmissionStatus.PENDING_REVIEW.value,
    )
    invoice.status = InvoiceStatus.PENDING_REVIEW.value
    db.add(submission)
    db.commit()

    response = client.post(
        f"/admin/submissions/{submission.id}/reject",
        data={"note": "No matching SMS", "csrf_token": _csrf(client)},
        follow_redirects=False,
    )

    assert response.status_code == 303
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.AWAITING_PAYMENT.value
    assert db.get(PaymentSubmission, submission.id).status == SubmissionStatus.REJECTED.value


def test_kill_switch_blocks_auto_approval(client, db, invoice_bundle, device_token):
    invoice, account = invoice_bundle
    _make_admin(db)
    _login(client)

    response = client.post(
        "/admin/settings/auto-approve",
        data={"enabled": "false", "csrf_token": _csrf(client)},
        follow_redirects=False,
    )
    assert response.status_code == 303

    client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"sender_number": "01712345678", "transaction_id": "TRX654321"},
        follow_redirects=False,
    )
    client.post(
        "/api/v1/sms/events",
        headers={"Authorization": f"Bearer {device_token}"},
        json={
            "sender_id": "bKash",
            "message": (
                "You have received Tk 1,500.00 from 01712345678. "
                "TrxID TRX654321. Your new balance is Tk 2,000.00."
            ),
        },
    )

    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.PENDING_REVIEW.value
    submission = db.scalar(select(PaymentSubmission))
    assert submission.status == SubmissionStatus.PENDING_REVIEW.value


def test_logout_revokes_session(client, db):
    _make_admin(db)
    _login(client)
    csrf = _csrf(client)

    response = client.post(
        "/admin/logout",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"
    db.expire_all()
    session = db.scalar(select(AdminSession))
    assert session.revoked is True
    assert client.get("/admin", follow_redirects=False).status_code == 303


def test_admin_can_add_a_wallet_and_customer_sees_it(client, db):
    invoice = create_invoice(
        db,
        client_name="Wallet Client",
        description="Wallet test",
        amount_poisha=25000,
    )
    db.commit()
    _make_admin(db)
    _login(client)

    response = client.post(
        "/admin/accounts/new",
        data={
            "provider": "nagad",
            "label": "Nagad personal",
            "number": "01800 000000",
            "holder": "Owner",
            "account_type": "personal",
            "instructions": "Send the exact amount, then submit the TrxID.",
            "sort_order": "2",
            "active": "on",
            "csrf_token": _csrf(client),
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    db.expire_all()
    account = db.scalar(select(PaymentAccount))
    assert account is not None
    assert account.provider == "nagad"
    assert account.account_number == "01800000000"
    assert account.active is True
    assert account.sort_order == 2
    audit = db.scalar(
        select(AuditLog).where(AuditLog.action == "payment_account.created")
    )
    assert audit is not None

    page = client.get(f"/i/{invoice.public_token}")
    assert "Nagad personal" in page.text
    assert "No payment methods are active" not in page.text


def test_duplicate_wallet_is_rejected(client, db):
    _make_admin(db)
    _login(client)

    payload = {
        "provider": "bkash",
        "label": "bKash personal",
        "number": "01700000000",
        "holder": "Owner",
        "account_type": "personal",
        "sort_order": "1",
        "active": "on",
        "csrf_token": _csrf(client),
    }
    assert (
        client.post("/admin/accounts/new", data=payload, follow_redirects=False).status_code
        == 303
    )

    duplicate = client.post(
        "/admin/accounts/new",
        data={**payload, "label": "Second bKash", "csrf_token": _csrf(client)},
        follow_redirects=False,
    )

    assert duplicate.status_code == 400
    assert "already configured" in duplicate.text
    assert len(list(db.scalars(select(PaymentAccount)))) == 1


def test_paused_wallet_disappears_from_the_invoice_page(client, db):
    invoice = create_invoice(
        db,
        client_name="Pause Client",
        description="Pause test",
        amount_poisha=10000,
    )
    account = add_payment_account(
        db,
        provider="bkash",
        label="bKash personal",
        account_number="01700000000",
        account_holder="Owner",
    )
    db.commit()
    _make_admin(db)
    _login(client)

    response = client.post(
        f"/admin/accounts/{account.id}/toggle",
        data={"csrf_token": _csrf(client)},
        follow_redirects=False,
    )

    assert response.status_code == 303
    db.expire_all()
    assert db.get(PaymentAccount, account.id).active is False
    page = client.get(f"/i/{invoice.public_token}")
    assert "No payment methods are active" in page.text
    assert "bKash personal" not in page.text


def test_admin_can_edit_a_wallet(client, db):
    account = add_payment_account(
        db,
        provider="upay",
        label="Old label",
        account_number="01900000000",
        account_holder="Owner",
    )
    db.commit()
    _make_admin(db)
    _login(client)

    response = client.post(
        f"/admin/accounts/{account.id}/edit",
        data={
            "provider": "upay",
            "label": "Upay personal",
            "number": "01900000000",
            "holder": "Owner Name",
            "account_type": "personal",
            "instructions": "Use Send Money.",
            "sort_order": "5",
            "csrf_token": _csrf(client),
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    db.expire_all()
    refreshed = db.get(PaymentAccount, account.id)
    assert refreshed.label == "Upay personal"
    assert refreshed.account_holder == "Owner Name"
    assert refreshed.instructions == "Use Send Money."
    assert refreshed.active is False
    audit = db.scalar(
        select(AuditLog).where(AuditLog.action == "payment_account.updated")
    )
    assert audit is not None


def test_wallet_number_must_be_digits(client, db):
    _make_admin(db)
    _login(client)

    response = client.post(
        "/admin/accounts/new",
        data={
            "provider": "bkash",
            "label": "bKash personal",
            "number": "01700-abc",
            "holder": "Owner",
            "account_type": "personal",
            "sort_order": "0",
            "active": "on",
            "csrf_token": _csrf(client),
        },
        follow_redirects=False,
    )

    assert response.status_code == 400
    assert "digits only" in response.text
    assert db.scalar(select(PaymentAccount)) is None


def test_admin_can_record_a_manual_payment(client, db, invoice_bundle):
    invoice, _account = invoice_bundle
    _make_admin(db)
    _login(client)

    response = client.post(
        f"/admin/invoices/{invoice.id}/record-payment",
        data={
            "amount": "1500.00",
            "method": "cash",
            "reference": "CASH-1",
            "note": "Paid at the office",
            "csrf_token": _csrf(client),
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].endswith("recorded=1")

    db.expire_all()
    refreshed = db.get(Invoice, invoice.id)
    assert refreshed.status == InvoiceStatus.PAID.value

    entry = db.scalar(select(LedgerEntry))
    assert entry is not None
    assert entry.submission_id is None
    assert entry.amount_poisha == 150000
    assert "cash" in entry.description.lower()

    audit = db.scalar(select(AuditLog).where(AuditLog.action == "invoice.paid_manually"))
    assert audit is not None


def test_manual_payment_rejects_a_different_amount(client, db, invoice_bundle):
    invoice, _account = invoice_bundle
    _make_admin(db)
    _login(client)

    response = client.post(
        f"/admin/invoices/{invoice.id}/record-payment",
        data={
            "amount": "1400",
            "method": "cash",
            "csrf_token": _csrf(client),
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert "must match the invoice total" in response.text
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.DRAFT.value
    assert db.scalar(select(LedgerEntry)) is None


def test_manual_payment_closes_pending_submissions(client, db, invoice_bundle):
    invoice, account = invoice_bundle
    client.post(
        f"/i/{invoice.public_token}/pay/{account.id}",
        data={"sender_number": "01712345678", "transaction_id": "TRXMANUAL1"},
        follow_redirects=False,
    )
    _make_admin(db)
    _login(client)

    response = client.post(
        f"/admin/invoices/{invoice.id}/record-payment",
        data={
            "amount": "1500",
            "method": "bank",
            "csrf_token": _csrf(client),
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    db.expire_all()
    submission = db.scalar(select(PaymentSubmission))
    assert submission.status == SubmissionStatus.REJECTED.value
    assert "settled manually" in submission.review_note.lower()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.PAID.value


def test_admin_can_create_device_qr_and_revoke(client, db):
    _make_admin(db)
    _login(client)

    page = client.get("/admin/devices")
    assert page.status_code == 200

    created = client.post(
        "/admin/devices",
        data={
            "name": "Pixel 8",
            "server_url": "https://pay.example.com/",
            "csrf_token": _csrf(client),
        },
    )
    assert created.status_code == 200
    assert "<svg" in created.text
    assert 'viewBox="' in created.text
    assert "amarpay://pair?server=https%3A%2F%2Fpay.example.com" in created.text
    assert "code=" in created.text
    assert "token=" not in created.text

    device = db.scalar(select(Device))
    assert device is not None
    assert device.status == DeviceStatus.ACTIVE.value

    revoked = client.post(
        f"/admin/devices/{device.id}/revoke",
        data={"csrf_token": _csrf(client)},
        follow_redirects=False,
    )
    assert revoked.status_code == 303
    db.expire_all()
    assert db.get(Device, device.id).status == DeviceStatus.REVOKED.value


def test_admin_device_rejects_invalid_server_url(client, db):
    _make_admin(db)
    _login(client)

    response = client.post(
        "/admin/devices",
        data={
            "name": "Pixel 8",
            "server_url": "ftp://example.com",
            "csrf_token": _csrf(client),
        },
    )
    assert response.status_code == 400
    assert "http:// or https://" in response.text
    assert db.scalar(select(Device)) is None


def _pairing_code(html: str) -> str:
    assert "token=" not in html
    match = re.search(r"code=([A-Za-z0-9_\-]+)", html)
    assert match is not None
    return match.group(1)


def _exchange_code(client, code: str):
    return client.post("/api/v1/pair", json={"code": code})


def test_admin_can_rotate_a_device_pairing(client, db):
    _make_admin(db)
    _login(client)

    created = client.post(
        "/admin/devices",
        data={
            "name": "Pixel 8",
            "server_url": "https://pay.example.com",
            "csrf_token": _csrf(client),
        },
    )
    first_code = _pairing_code(created.text)
    exchanged = _exchange_code(client, first_code)
    assert exchanged.status_code == 200
    old_token = exchanged.json()["token"]
    # Pairing codes are one-time.
    assert _exchange_code(client, first_code).status_code == 400
    device = db.scalar(select(Device))

    form = client.get(f"/admin/devices/{device.id}/pair")
    assert form.status_code == 200
    assert "current phone keeps working until" in form.text

    rotated = client.post(
        f"/admin/devices/{device.id}/pair",
        data={"server_url": "https://pay.example.com", "csrf_token": _csrf(client)},
    )
    assert rotated.status_code == 200
    assert "<svg" in rotated.text
    second_code = _pairing_code(rotated.text)
    assert second_code != first_code

    # The old token keeps working until the new code is actually scanned.
    still_valid = client.get(
        "/api/v1/app/overview",
        headers={"Authorization": f"Bearer {old_token}"},
    )
    assert still_valid.status_code == 200

    new_exchange = _exchange_code(client, second_code)
    assert new_exchange.status_code == 200
    new_token = new_exchange.json()["token"]
    assert new_token != old_token

    old = client.get(
        "/api/v1/app/overview",
        headers={"Authorization": f"Bearer {old_token}"},
    )
    new = client.get(
        "/api/v1/app/overview",
        headers={"Authorization": f"Bearer {new_token}"},
    )
    assert old.status_code == 401
    assert new.status_code == 200

    # Expired codes cannot be exchanged.
    expired = client.post(
        f"/admin/devices/{device.id}/pair",
        data={"server_url": "https://pay.example.com", "csrf_token": _csrf(client)},
    )
    expired_code = _pairing_code(expired.text)
    record = db.scalar(
        select(DevicePairingCode).where(
            DevicePairingCode.code_hash != ""
        ).order_by(DevicePairingCode.id.desc())
    )
    assert record is not None
    record.expires_at = record.created_at.replace(year=2000)
    db.commit()
    assert _exchange_code(client, expired_code).status_code == 400


def test_revoked_device_cannot_be_paired_again(client, db):
    _make_admin(db)
    _login(client)
    client.post(
        "/admin/devices",
        data={
            "name": "Pixel 8",
            "server_url": "https://pay.example.com",
            "csrf_token": _csrf(client),
        },
    )
    device = db.scalar(select(Device))
    client.post(
        f"/admin/devices/{device.id}/revoke",
        data={"csrf_token": _csrf(client)},
        follow_redirects=False,
    )

    response = client.post(
        f"/admin/devices/{device.id}/pair",
        data={"server_url": "https://pay.example.com", "csrf_token": _csrf(client)},
    )

    assert response.status_code == 409
