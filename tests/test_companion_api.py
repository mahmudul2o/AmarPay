from __future__ import annotations

from sqlalchemy import select

from app.models import AuditLog, Invoice, PaymentSubmission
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


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _sms(client, token: str, message: str, sender_id: str = "bKash"):
    response = client.post(
        "/api/v1/sms/events",
        headers=_auth(token),
        json={"sender_id": sender_id, "message": message},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _paid_message(amount: str = "1,500.00", balance: str = "2,000.00") -> str:
    return (
        f"You have received Tk {amount} from 01712345678. TrxID TRX123456. "
        f"Your new balance is Tk {balance}."
    )


def test_review_card_shows_the_sms_evidence(client, db, device_token, invoice_bundle):
    from app.services.settings_store import set_setting

    set_setting(db, "auto_approve", "false")
    db.commit()
    _submission(db, invoice_bundle)
    _sms(client, device_token, _paid_message())

    body = client.get("/api/v1/app/overview", headers=_auth(device_token)).json()
    evidence = body["reviews"][0]["evidence"]

    assert evidence["sms_found"] is True
    assert evidence["sms"]["amount_bdt"] == "1500.00"
    assert evidence["sms"]["balance_bdt"] == "2000.00"
    assert evidence["sms"]["transaction_id"] == "TRX123456"
    assert evidence["amount_difference_poisha"] == 0
    assert evidence["sender_matches"] is True


def test_review_card_says_when_no_sms_arrived(client, db, device_token, invoice_bundle):
    _submission(db, invoice_bundle)

    body = client.get("/api/v1/app/overview", headers=_auth(device_token)).json()

    evidence = body["reviews"][0]["evidence"]
    assert evidence["sms_found"] is False
    assert evidence["sms"] is None


def test_review_card_spells_out_the_amount_difference(
    client, db, device_token, invoice_bundle
):
    invoice, account = invoice_bundle
    submission = PaymentSubmission(
        invoice_id=invoice.id,
        payment_account_id=account.id,
        sender_number="01712345678",
        transaction_id="TRX123456",
        amount_poisha=149950,
        status=SubmissionStatus.PENDING.value,
    )
    db.add(submission)
    db.commit()

    body = client.get("/api/v1/app/overview", headers=_auth(device_token)).json()
    evidence = body["reviews"][0]["evidence"]

    assert evidence["amount_difference_poisha"] == -50
    assert evidence["amount_difference_bdt"] == "-0.50"


def test_unmatched_sms_is_surfaced_and_counted(client, db, device_token, invoice_bundle):
    _sms(client, device_token, _paid_message())

    body = client.get("/api/v1/app/overview", headers=_auth(device_token)).json()

    assert body["summary"]["unmatched_count"] == 1
    assert body["unmatched"][0]["transaction_id"] == "TRX123456"
    assert body["unmatched"][0]["amount_bdt"] == "1500.00"


def test_matched_sms_is_not_listed_as_unmatched(client, db, device_token, invoice_bundle):
    _submission(db, invoice_bundle)
    _sms(client, device_token, _paid_message())

    body = client.get("/api/v1/app/overview", headers=_auth(device_token)).json()

    assert body["unmatched"] == []
    assert body["summary"]["unmatched_count"] == 0


def test_invoice_detail_lists_submissions_and_sms(client, db, device_token, invoice_bundle):
    invoice, _account = invoice_bundle
    _submission(db, invoice_bundle)
    _sms(client, device_token, _paid_message())

    response = client.get(
        f"/api/v1/app/invoices/{invoice.invoice_number}", headers=_auth(device_token)
    )

    assert response.status_code == 200
    body = response.json()
    assert body["invoice"]["invoice_number"] == invoice.invoice_number
    assert body["invoice"]["pay_url"].endswith(f"/i/{invoice.public_token}")
    assert body["invoice"]["submissions"][0]["transaction_id"] == "TRX123456"
    assert body["sms_events"][0]["transaction_id"] == "TRX123456"


def test_invoice_detail_unknown_number_is_404(client, db, device_token):
    response = client.get("/api/v1/app/invoices/INV-NOPE", headers=_auth(device_token))

    assert response.status_code == 404


def test_phone_can_record_a_cash_payment(client, db, device_token, invoice_bundle):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
    db.commit()

    response = client.post(
        f"/api/v1/app/invoices/{invoice.invoice_number}/manual-payment",
        headers=_auth(device_token),
        json={"method": "cash", "note": "Handed over at the office"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["invoice_status"] == InvoiceStatus.PAID.value
    assert body["recorded_by"] == "device:Test phone"

    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.PAID.value


def test_manual_payment_with_reference_clears_the_unmatched_sms(
    client, db, device_token, invoice_bundle
):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
    db.commit()
    _sms(client, device_token, _paid_message())

    assert client.get("/api/v1/app/overview", headers=_auth(device_token)).json()[
        "summary"
    ]["unmatched_count"] == 1

    client.post(
        f"/api/v1/app/invoices/{invoice.invoice_number}/manual-payment",
        headers=_auth(device_token),
        json={"method": "wallet", "reference": "trx123456"},
    )

    body = client.get("/api/v1/app/overview", headers=_auth(device_token)).json()
    assert body["summary"]["unmatched_count"] == 0
    assert body["unmatched"] == []

    detail = client.get(
        f"/api/v1/app/invoices/{invoice.invoice_number}", headers=_auth(device_token)
    ).json()
    assert detail["invoice"]["manual_payments"][0]["description"].startswith(
        "Manual payment"
    )
    assert detail["sms_events"][0]["match_note"].startswith("Linked to")


def test_manual_payment_rejects_an_unknown_method(client, db, device_token, invoice_bundle):
    invoice, _account = invoice_bundle

    response = client.post(
        f"/api/v1/app/invoices/{invoice.invoice_number}/manual-payment",
        headers=_auth(device_token),
        json={"method": "crypto"},
    )

    assert response.status_code == 400


def test_manual_payment_on_a_paid_invoice_is_a_conflict(
    client, db, device_token, invoice_bundle
):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.PAID.value
    db.commit()

    response = client.post(
        f"/api/v1/app/invoices/{invoice.invoice_number}/manual-payment",
        headers=_auth(device_token),
        json={"method": "cash"},
    )

    assert response.status_code == 409


def test_invoice_list_can_be_filtered_by_status(client, db, device_token, invoice_bundle):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.PAID.value
    db.commit()
    from app.services.invoices import create_invoice

    open_invoice = create_invoice(
        db, client_name="Second", description="Still open", amount_poisha=5000
    )
    open_invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
    db.commit()

    paid = client.get(
        "/api/v1/app/overview?status=paid", headers=_auth(device_token)
    ).json()
    open_only = client.get(
        "/api/v1/app/overview?status=open", headers=_auth(device_token)
    ).json()

    assert [item["invoice_number"] for item in paid["invoices"]] == [invoice.invoice_number]
    assert [item["invoice_number"] for item in open_only["invoices"]] == [
        open_invoice.invoice_number
    ]


def test_unknown_status_filter_is_rejected(client, db, device_token):
    response = client.get(
        "/api/v1/app/overview?status=banana", headers=_auth(device_token)
    )

    assert response.status_code == 400


def test_invoice_paging_reports_more(client, db, device_token):
    from app.services.invoices import create_invoice

    for index in range(3):
        create_invoice(
            db, client_name=f"Client {index}", description="Page", amount_poisha=1000
        )
    db.commit()

    first = client.get(
        "/api/v1/app/overview?limit=2", headers=_auth(device_token)
    ).json()

    assert len(first["invoices"]) == 2
    assert first["has_more"] is True
    assert first["next_before_id"] is not None

    second = client.get(
        f"/api/v1/app/overview?limit=2&before_id={first['next_before_id']}",
        headers=_auth(device_token),
    ).json()

    seen = {item["invoice_number"] for item in first["invoices"]}
    assert len(second["invoices"]) == 1
    assert second["invoices"][0]["invoice_number"] not in seen
    assert second["has_more"] is False


def test_summary_reports_today_collected(client, db, device_token, invoice_bundle):
    submission = _submission(db, invoice_bundle)
    client.post(
        f"/api/v1/app/reviews/{submission.id}/approve", headers=_auth(device_token)
    )

    body = client.get("/api/v1/app/overview", headers=_auth(device_token)).json()

    assert body["summary"]["collected_today_poisha"] == 150000
    assert body["summary"]["collected_today_bdt"] == "1500.00"


def test_phone_can_create_an_invoice(client, db, device_token):
    response = client.post(
        "/api/v1/app/invoices",
        headers=_auth(device_token),
        json={
            "client_name": "Dhaka Designs",
            "description": "Logo package",
            "amount": "2500.50",
            "client_phone": "01712345678",
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["client_name"] == "Dhaka Designs"
    assert body["amount_poisha"] == 250050
    assert body["amount_bdt"] == "2500.50"
    assert body["status"] == InvoiceStatus.AWAITING_PAYMENT.value
    assert body["pay_url"].startswith("http")

    entry = db.scalar(
        select(AuditLog).where(AuditLog.action == "invoice.created_from_phone")
    )
    assert entry is not None
    assert entry.actor == "device:Test phone"


def test_phone_create_invoice_validates_amount(client, db, device_token):
    response = client.post(
        "/api/v1/app/invoices",
        headers=_auth(device_token),
        json={
            "client_name": "Dhaka Designs",
            "description": "Bad amount",
            "amount": "-10",
        },
    )

    assert response.status_code == 422


def test_overview_search_matches_number_client_and_description(
    client, db, device_token, invoice_bundle
):
    from app.services.invoices import create_invoice

    invoice, _account = invoice_bundle
    other = create_invoice(
        db,
        client_name="Karim Studio",
        description="Business cards",
        amount_poisha=5000,
    )
    db.commit()

    by_client = client.get(
        "/api/v1/app/overview?q=karim", headers=_auth(device_token)
    ).json()
    by_desc = client.get(
        "/api/v1/app/overview?q=CARDS", headers=_auth(device_token)
    ).json()
    by_number = client.get(
        f"/api/v1/app/overview?q={other.invoice_number.lower()}",
        headers=_auth(device_token),
    ).json()

    assert [item["invoice_number"] for item in by_client["invoices"]] == [
        other.invoice_number
    ]
    assert [item["invoice_number"] for item in by_desc["invoices"]] == [
        other.invoice_number
    ]
    assert [item["invoice_number"] for item in by_number["invoices"]] == [
        other.invoice_number
    ]
    assert invoice.invoice_number not in {
        item["invoice_number"] for item in by_client["invoices"]
    }


def test_search_and_filter_have_correct_has_more(
    client, db, device_token, invoice_bundle
):
    from app.services.invoices import create_invoice

    for index in range(3):
        created = create_invoice(
            db,
            client_name=f"Search Client {index}",
            description="Search page",
            amount_poisha=1000,
        )
        created.status = InvoiceStatus.PAID.value
    db.commit()

    first = client.get(
        "/api/v1/app/overview?status=paid&q=search&limit=2",
        headers=_auth(device_token),
    ).json()
    assert len(first["invoices"]) == 2
    assert first["has_more"] is True

    second = client.get(
        "/api/v1/app/overview?status=paid&q=search&limit=2"
        f"&before_id={first['next_before_id']}",
        headers=_auth(device_token),
    ).json()
    assert len(second["invoices"]) == 1
    assert second["has_more"] is False


def test_overview_exposes_payment_window_and_redirect(
    client, db, device_token, invoice_bundle
):
    from datetime import datetime, timezone

    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
    invoice.redirect_url = "https://example.com/done"
    invoice.payment_expires_at = datetime.now(timezone.utc)
    db.commit()

    body = client.get("/api/v1/app/overview", headers=_auth(device_token)).json()
    item = body["invoices"][0]
    assert item["redirect_url"] == "https://example.com/done"
    assert item["payment_expires_at"] is not None

    detail = client.get(
        f"/api/v1/app/invoices/{invoice.invoice_number}", headers=_auth(device_token)
    ).json()
    assert detail["invoice"]["redirect_url"] == "https://example.com/done"
    assert detail["invoice"]["payment_expires_at"] is not None


def test_phone_can_cancel_an_unpaid_invoice(
    client, db, device_token, invoice_bundle
):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.AWAITING_PAYMENT.value
    db.commit()

    response = client.post(
        f"/api/v1/app/invoices/{invoice.invoice_number}/cancel",
        headers=_auth(device_token),
    )

    assert response.status_code == 200
    assert response.json()["invoice_status"] == InvoiceStatus.CANCELLED.value
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.CANCELLED.value
    entry = db.scalar(
        select(AuditLog).where(AuditLog.action == "invoice.cancelled_from_phone")
    )
    assert entry is not None
    assert entry.actor == "device:Test phone"


def test_phone_cannot_cancel_a_paid_invoice(
    client, db, device_token, invoice_bundle
):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.PAID.value
    db.commit()

    response = client.post(
        f"/api/v1/app/invoices/{invoice.invoice_number}/cancel",
        headers=_auth(device_token),
    )

    assert response.status_code == 409
    db.expire_all()
    assert db.get(Invoice, invoice.id).status == InvoiceStatus.PAID.value


def test_phone_invoice_create_rejects_bad_redirect_url(
    client, db, device_token
):
    response = client.post(
        "/api/v1/app/invoices",
        headers=_auth(device_token),
        json={
            "client_name": "Bad Redirect",
            "description": "Test",
            "amount": "100",
            "redirect_url": "javascript:alert(1)",
        },
    )

    assert response.status_code == 422
