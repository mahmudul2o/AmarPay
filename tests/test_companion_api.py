from __future__ import annotations

from app.models import Invoice, PaymentSubmission
from app.models.enums import InvoiceStatus, SubmissionStatus
from app.services.invoices import create_device


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _submission(
    db,
    invoice_bundle,
    *,
    status: str = SubmissionStatus.PENDING.value,
) -> PaymentSubmission:
    invoice, account = invoice_bundle
    submission = PaymentSubmission(
        invoice_id=invoice.id,
        payment_account_id=account.id,
        sender_number="01712345678",
        transaction_id="TRX123456",
        amount_poisha=invoice.amount_poisha,
        status=status,
    )
    db.add(submission)
    invoice.status = InvoiceStatus.PAYMENT_SUBMITTED.value
    db.commit()
    return submission


def test_companion_requires_a_device_token(client):
    response = client.get("/api/v1/app/overview")

    assert response.status_code == 401
    assert "Missing device token" in response.json()["detail"]


def test_revoked_device_cannot_read_overview(client, db):
    device, token = create_device(db, name="Old phone")
    device.status = "revoked"
    db.commit()

    response = client.get("/api/v1/app/overview", headers=_auth(token))

    assert response.status_code == 401


def test_overview_lists_invoices_and_totals(client, db, device_token, invoice_bundle):
    invoice, _account = invoice_bundle
    db.commit()

    response = client.get("/api/v1/app/overview", headers=_auth(device_token))

    assert response.status_code == 200
    body = response.json()
    assert body["counts"]["draft"] == 1
    assert body["outstanding_poisha"] == 0
    assert [item["invoice_number"] for item in body["invoices"]] == [
        invoice.invoice_number
    ]
    assert body["invoices"][0]["pay_url"].endswith(f"/i/{invoice.public_token}")
    assert body["reviews"] == []


def test_overview_counts_outstanding_awaiting_payment(
    client, db, device_token, invoice_bundle
):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
    db.commit()

    body = client.get("/api/v1/app/overview", headers=_auth(device_token)).json()

    assert body["outstanding_poisha"] == 150000
    assert body["outstanding_bdt"] == "1500.00"


def test_overview_lists_pending_reviews(client, db, device_token, invoice_bundle):
    submission = _submission(db, invoice_bundle)

    body = client.get("/api/v1/app/overview", headers=_auth(device_token)).json()

    assert len(body["reviews"]) == 1
    review = body["reviews"][0]
    assert review["submission_id"] == submission.id
    assert review["provider_label"] == "bKash"
    assert review["transaction_id"] == "TRX123456"
    assert review["amount_bdt"] == "1500.00"


def test_device_can_approve_a_submission(client, db, device_token, invoice_bundle):
    submission = _submission(db, invoice_bundle)

    response = client.post(
        f"/api/v1/app/reviews/{submission.id}/approve",
        headers=_auth(device_token),
        json={"note": "Verified in app"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["submission_status"] == SubmissionStatus.APPROVED.value
    assert body["invoice_status"] == InvoiceStatus.PAID.value

    db.expire_all()
    invoice = db.get(Invoice, submission.invoice_id)
    assert invoice.status == InvoiceStatus.PAID.value


def test_device_can_reject_a_submission(client, db, device_token, invoice_bundle):
    submission = _submission(db, invoice_bundle)

    response = client.post(
        f"/api/v1/app/reviews/{submission.id}/reject",
        headers=_auth(device_token),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["submission_status"] == SubmissionStatus.REJECTED.value
    assert body["invoice_status"] == InvoiceStatus.AWAITING_PAYMENT.value


def test_unknown_submission_returns_404(client, db, device_token):
    response = client.post(
        "/api/v1/app/reviews/9999/approve", headers=_auth(device_token)
    )

    assert response.status_code == 404


def test_second_decision_is_a_conflict(client, db, device_token, invoice_bundle):
    submission = _submission(db, invoice_bundle)
    headers = _auth(device_token)
    url = f"/api/v1/app/reviews/{submission.id}/approve"

    assert client.post(url, headers=headers).status_code == 200
    second = client.post(url, headers=headers)

    assert second.status_code == 409
    assert "already paid" in second.json()["detail"]


def test_approval_is_written_to_the_audit_log(
    client, db, device_token, invoice_bundle
):
    from sqlalchemy import select

    from app.models import AuditLog

    submission = _submission(db, invoice_bundle)
    client.post(
        f"/api/v1/app/reviews/{submission.id}/approve", headers=_auth(device_token)
    )

    entry = db.scalars(
        select(AuditLog).where(AuditLog.action == "submission.approved")
    ).one()
    assert entry.actor == "device:Test phone"
