from __future__ import annotations

from sqlalchemy import select

from app.models import ApiKey, Device, Invoice
from app.models.enums import DeviceStatus, InvoiceStatus
from app.services.api_keys import create_api_key, revoke_api_key
from app.services.invoices import create_invoice


def _key(db, scopes, name="Test site") -> str:
    _record, raw = create_api_key(db, name=name, scopes=scopes)
    db.commit()
    return raw


def _auth(raw: str) -> dict:
    return {"Authorization": f"Bearer {raw}"}


def test_api_requires_a_key(client):
    response = client.get("/api/v1/ping")

    assert response.status_code == 401
    assert "Missing API key" in response.json()["detail"]


def test_api_key_can_ping_and_reports_scopes(client, db):
    raw = _key(db, ["invoices:read"])

    response = client.get("/api/v1/ping", headers=_auth(raw))

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["scopes"] == ["invoices:read"]


def test_wrong_key_is_rejected(client):
    response = client.get("/api/v1/ping", headers=_auth("amp_not-a-real-key"))

    assert response.status_code == 401
    assert "Invalid or revoked" in response.json()["detail"]


def test_api_can_create_an_invoice(client, db):
    raw = _key(db, ["invoices:write"])

    response = client.post(
        "/api/v1/invoices",
        headers=_auth(raw),
        json={
            "client_name": "API Client",
            "description": "API invoice",
            "amount": "1,250.50",
            "client_email": "client@example.com",
            "external_id": "order-1001",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["client_name"] == "API Client"
    assert body["amount_poisha"] == 125050
    assert body["status"] == InvoiceStatus.DRAFT.value
    assert body["external_id"] == "order-1001"
    assert "/i/" in body["pay_url"]

    invoice = db.scalar(select(Invoice).where(Invoice.invoice_number == body["invoice_number"]))
    assert invoice is not None
    assert invoice.external_id == "order-1001"


def test_read_only_key_cannot_create_an_invoice(client, db):
    raw = _key(db, ["invoices:read"])

    response = client.post(
        "/api/v1/invoices",
        headers=_auth(raw),
        json={"client_name": "API Client", "description": "Nope", "amount": "10"},
    )

    assert response.status_code == 403
    assert "invoices:write" in response.json()["detail"]


def test_external_id_makes_creation_idempotent(client, db):
    raw = _key(db, ["invoices:write"])
    payload = {
        "client_name": "Repeat Client",
        "description": "One order",
        "amount": "500",
        "external_id": "order-2002",
    }

    first = client.post("/api/v1/invoices", headers=_auth(raw), json=payload)
    second = client.post("/api/v1/invoices", headers=_auth(raw), json=payload)

    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["invoice_number"] == second.json()["invoice_number"]
    assert len(list(db.scalars(select(Invoice)))) == 1


def test_api_reads_status_by_external_id(client, db):
    raw = _key(db, ["invoices:write", "invoices:read"])
    created = client.post(
        "/api/v1/invoices",
        headers=_auth(raw),
        json={
            "client_name": "Status Client",
            "description": "Status check",
            "amount": "250",
            "external_id": "order-3003",
        },
    ).json()

    response = client.get("/api/v1/invoices/order-3003", headers=_auth(raw))

    assert response.status_code == 200
    assert response.json()["invoice_number"] == created["invoice_number"]
    assert response.json()["status"] == InvoiceStatus.DRAFT.value


def test_api_lists_invoices_with_a_total(client, db):
    raw = _key(db, ["invoices:read"])
    for index in range(3):
        create_invoice(
            db,
            client_name=f"Client {index}",
            description="Listed",
            amount_poisha=10000 + index,
        )
    db.commit()

    response = client.get("/api/v1/invoices?limit=2", headers=_auth(raw))

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    assert len(body["items"]) == 2


def test_api_can_cancel_an_unpaid_invoice(client, db, invoice_bundle):
    invoice, _account = invoice_bundle
    raw = _key(db, ["invoices:write"])

    response = client.post(
        f"/api/v1/invoices/{invoice.invoice_number}/cancel",
        headers=_auth(raw),
    )

    assert response.status_code == 200
    assert response.json()["status"] == InvoiceStatus.CANCELLED.value


def test_api_cannot_cancel_a_paid_invoice(client, db, invoice_bundle):
    invoice, _account = invoice_bundle
    invoice.status = InvoiceStatus.PAID.value
    db.commit()
    raw = _key(db, ["invoices:write"])

    response = client.post(
        f"/api/v1/invoices/{invoice.invoice_number}/cancel",
        headers=_auth(raw),
    )

    assert response.status_code == 409


def test_api_amount_rules(client, db):
    raw = _key(db, ["invoices:write"])

    both = client.post(
        "/api/v1/invoices",
        headers=_auth(raw),
        json={
            "client_name": "Client",
            "description": "Both amounts",
            "amount": "10",
            "amount_poisha": 1000,
        },
    )
    neither = client.post(
        "/api/v1/invoices",
        headers=_auth(raw),
        json={"client_name": "Client", "description": "No amount"},
    )
    too_precise = client.post(
        "/api/v1/invoices",
        headers=_auth(raw),
        json={"client_name": "Client", "description": "Bad", "amount": "10.123"},
    )

    assert both.status_code == 422
    assert neither.status_code == 422
    assert too_precise.status_code == 422


def test_api_registers_and_revokes_a_device(client, db):
    raw = _key(db, ["devices:write", "devices:read"])

    created = client.post(
        "/api/v1/devices",
        headers=_auth(raw),
        json={"name": "Owner phone", "platform": "android"},
    )

    assert created.status_code == 201
    body = created.json()
    token = body["token"]
    assert token
    assert body["pairing_uri"].startswith("amarpay://pair?")
    assert "code=" in body["pairing_uri"]
    assert "token=" not in body["pairing_uri"]
    assert body["device"]["status"] == DeviceStatus.ACTIVE.value

    code = body["pairing_uri"].split("code=", 1)[1]
    paired = client.post("/api/v1/pair", json={"code": code})
    assert paired.status_code == 200
    exchange_token = paired.json()["token"]
    assert exchange_token != token
    # The code is single-use and the exchanged token works.
    assert client.post("/api/v1/pair", json={"code": code}).status_code == 400
    assert client.get(
        "/api/v1/app/overview",
        headers={"Authorization": f"Bearer {exchange_token}"},
    ).status_code == 200

    listed = client.get("/api/v1/devices", headers=_auth(raw))
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    revoked = client.post(
        f"/api/v1/devices/{body['device']['id']}/revoke",
        headers=_auth(raw),
    )
    assert revoked.status_code == 200
    assert revoked.json()["status"] == DeviceStatus.REVOKED.value

    db.expire_all()
    device = db.scalar(select(Device))
    assert device.status == DeviceStatus.REVOKED.value


def test_device_token_only_works_for_sms_upload(client, db):
    raw = _key(db, ["devices:write"])
    token = client.post(
        "/api/v1/devices",
        headers=_auth(raw),
        json={"name": "Phone"},
    ).json()["token"]

    sms = client.post(
        "/api/v1/sms/events",
        headers=_auth(token),
        json={"sender_id": "bKash", "message": "Unrelated message"},
    )
    api = client.get("/api/v1/ping", headers=_auth(token))

    assert sms.status_code == 200
    assert api.status_code == 401


def test_revoked_key_stops_working(client, db):
    record, raw = create_api_key(db, name="Old site", scopes=["invoices:read"])
    db.commit()
    assert client.get("/api/v1/ping", headers=_auth(raw)).status_code == 200

    revoke_api_key(db, record)
    db.commit()

    assert client.get("/api/v1/ping", headers=_auth(raw)).status_code == 401


def test_api_key_hash_is_not_the_key(client, db):
    raw = _key(db, ["invoices:read"])
    record = db.scalar(select(ApiKey))

    assert record.key_hash != raw
    assert len(record.key_hash) == 64


def test_api_stores_and_validates_redirect_url(client, db):
    raw = _key(db, ["invoices:write"])

    bad = client.post(
        "/api/v1/invoices",
        headers=_auth(raw),
        json={
            "client_name": "Redirect Client",
            "description": "Bad URL",
            "amount": "10",
            "redirect_url": "javascript:alert(1)",
        },
    )
    assert bad.status_code == 422

    good = client.post(
        "/api/v1/invoices",
        headers=_auth(raw),
        json={
            "client_name": "Redirect Client",
            "description": "Good URL",
            "amount": "10",
            "redirect_url": "https://example.com/done",
        },
    )
    assert good.status_code == 201
    assert good.json()["redirect_url"] == "https://example.com/done"
