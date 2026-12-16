import re

from sqlalchemy import select

from app.core.security import hash_password
from app.models import AdminSession, AdminUser, AuditLog, Invoice, LedgerEntry, PaymentSubmission
from app.models.enums import InvoiceStatus, SubmissionStatus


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
    assert "Automatic approval" in dashboard.text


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
