# HTTP API

AmarPay can run on its own domain and be driven by your main website. The
website holds an **API key**; the Android phone holds a narrower **device
token**. The phone never sees an API key, and the website never uploads SMS.

- Base URL: `https://pay.example.com` (set `BASE_URL` in `.env`)
- Auth header: `Authorization: Bearer amp_…` or `X-API-Key: amp_…`
- JSON in, JSON out
- All money values are integer **poisha** in responses; requests accept BDT
  strings (`"1500.50"`) or `amount_poisha`

## Scopes

Create keys at `/admin/api-keys/new`. The full key is shown once and stored
only as a SHA-256 hash.

| Scope | Allows |
|---|---|
| `invoices:read` | List invoices, read one invoice and its status |
| `invoices:write` | Create and cancel invoices |
| `devices:read` | List registered phones |
| `devices:write` | Register and revoke phones |

Give each website only what it needs. Revoking a key takes effect on the next
request.

## Errors

| Status | Meaning |
|---|---|
| 401 | Missing, invalid, or revoked key |
| 403 | Key lacks the required scope |
| 404 | Invoice or device not found |
| 409 | Invoice is paid and cannot be cancelled |
| 422 | Validation failed (amount, dates, missing fields) |

Error bodies look like `{"detail": "..."}`.

---

## Ping

```http
GET /api/v1/ping
```

```json
{
  "status": "ok",
  "service": "amarpay",
  "key": "Main website",
  "prefix": "amp_AbCdEfGh",
  "scopes": ["invoices:read", "invoices:write"]
}
```

Use it to confirm the key and the network path before wiring up orders.

## Create an invoice

```http
POST /api/v1/invoices
Authorization: Bearer amp_…
Content-Type: application/json
```

```json
{
  "client_name": "Rahim Traders",
  "description": "Website design",
  "amount": "1500.50",
  "client_email": "rahim@example.com",
  "client_phone": "01712345678",
  "due_date": "2027-01-15",
  "notes": "Thanks for your business.",
  "external_id": "order-1042"
}
```

- Send **one** of `amount` (BDT string) or `amount_poisha` (integer).
- `external_id` is your own order ID. Repeating it returns the same invoice
  with **200** instead of creating a duplicate. New invoices return **201**.
- `due_date` is `YYYY-MM-DD`.

Response:

```json
{
  "invoice_number": "INV-20261216-542690",
  "external_id": "order-1042",
  "status": "draft",
  "amount_poisha": 150050,
  "amount_bdt": "1500.50",
  "currency": "BDT",
  "client_name": "Rahim Traders",
  "pay_url": "https://pay.example.com/i/qCuYzfI9…",
  "receipt_url": "https://pay.example.com/i/qCuYzfI9…/receipt",
  "issue_date": "2026-12-16",
  "due_date": "2027-01-15",
  "created_at": "...",
  "updated_at": "..."
}
```

Show `pay_url` to the customer. It becomes `awaiting_payment` the first time
they open it.

## Read status

```http
GET /api/v1/invoices/{invoice_number_or_external_id}
GET /api/v1/invoices?status=paid&limit=50&offset=0
GET /api/v1/invoices?external_id=order-1042
```

Invoice statuses:

| Status | Meaning |
|---|---|
| `draft` | Created, not opened by the customer |
| `awaiting_payment` | Customer has the link |
| `payment_submitted` | Customer submitted a TrxID, waiting for SMS |
| `pending_review` | SMS arrived but did not match exactly |
| `paid` | Verified; ledger entry written |
| `overdue` | Past the due date and still unpaid |
| `cancelled` | Owner or API cancelled it |

Poll the single-invoice endpoint, or expose `/i/{token}/status` to the browser
(that one needs no key and returns only the status).

## Cancel an invoice

```http
POST /api/v1/invoices/{reference}/cancel
```

Returns the invoice with `"status": "cancelled"`. Paid invoices return **409**.

---

## Devices (Android app)

The phone gets a **device token**, not an API key. Create it from your main
website when the owner adds a phone, then paste it into the app.

```http
POST /api/v1/devices
Authorization: Bearer amp_…   (devices:write)
```

```json
{ "name": "Xiaomi 11 Lite", "platform": "android" }
```

```json
{
  "device": {
    "id": 1,
    "name": "Xiaomi 11 Lite",
    "platform": "android",
    "status": "active",
    "created_at": "...",
    "last_seen_at": null
  },
  "token": "…shown once for manual setup…",
  "pairing_uri": "amarpay://pair?server=https%3A%2F%2Fpay.example.com&code=…",
  "pairing_code_expires_in": 600,
  "message": "The pairing QR code is single-use and expires in 10 minutes. The token is for manual setup and is shown only once."
}
```

`pairing_uri` is what the dashboard renders as a QR code. The code inside it is
single-use and expires after 10 minutes. In the app, scan it, paste it, or open it
as a deep link, confirm the server host, and the app exchanges the code:

```http
POST /api/v1/pair
Content-Type: application/json

{ "code": "…" }
```

The response returns the device and a fresh `token` (shown once). The code cannot
be reused, and a new exchange rotates the device token. Legacy links containing
`token=…` and manual entry of both values remain supported for manual setup.

`GET /api/v1/devices` lists phones (id, status, last seen). Revoke with:

```http
POST /api/v1/devices/{device_id}/revoke
```

A revoked device can no longer upload SMS. From `/admin/devices` you can also
press **Pair again** for an active phone: this issues a new single-use QR code.
The current phone keeps working until the new code is exchanged, then its old
token stops working. This is the right move after reinstalling the app.

### Upload path

```http
POST /api/v1/sms/events
Authorization: Bearer <device token>
```

```json
{
  "sender_id": "bKash",
  "message": "You have received Tk 1500.50 from 01712345678 …",
  "received_at": "2026-12-16T12:00:00Z"
}
```

The backend re-parses the message, matches TrxID + amount + wallet + sender,
and may mark the invoice `paid`.

### Companion app endpoints

The same device token reads the owner's dashboard, invoice details, and SMS
evidence, and records manual review or offline payment decisions. These routes
exist only for the Android app; they are not part of the website integration.

```http
GET  /api/v1/app/overview?status=all|open|paid&q=…&limit=50&before_id=…  (device token)
POST /api/v1/app/invoices                                                (device token)
GET  /api/v1/app/invoices/{invoice_number}                               (device token)
POST /api/v1/app/invoices/{invoice_number}/manual-payment                (device token)
POST /api/v1/app/invoices/{invoice_number}/cancel                        (device token)
POST /api/v1/app/reviews/{submission_id}/approve                         (device token)
POST /api/v1/app/reviews/{submission_id}/reject                          (device token)
```

`q` searches invoice number, client name, and description. Invoice items include
`payment_expires_at` and `redirect_url`; `POST /api/v1/app/invoices` accepts
optional `due_date`, `redirect_url`, and `notes`. `POST .../cancel` cancels an
unpaid invoice (recorded as `device:<name>`; paid invoices return 409).

`overview` returns the totals, today's summary, up to 50 invoices (cursor-paged
via `before_id` / `has_more` / `next_before_id`), unmatched wallet SMS events,
and up to 50 submissions waiting for a decision (including server-side `evidence`
and SMS balance fields):

```json
{
  "server_time": "2026-12-16T12:00:00+00:00",
  "counts": { "awaiting_payment": 2, "paid": 18 },
  "outstanding_poisha": 351000,
  "outstanding_bdt": "3510.00",
  "summary": {
    "collected_today_poisha": 150000,
    "collected_today_bdt": "1500.00",
    "awaiting_count": 2,
    "unmatched_count": 1
  },
  "reviews": [
    {
      "submission_id": 12,
      "invoice_number": "INV-20261216-EC40A3",
      "invoice_status": "payment_submitted",
      "client_name": "Karim Enterprise",
      "amount_poisha": 75050,
      "amount_bdt": "750.50",
      "provider": "bkash",
      "provider_label": "bKash",
      "sender_number": "01812345678",
      "transaction_id": "8N7A2K9QX1",
      "review_note": "SMS arrival not seen yet for this transaction.",
      "submitted_at": "2026-12-16T11:58:00+00:00",
      "evidence": {
        "sms_found": false,
        "sms": null,
        "sms_count": 0,
        "submitted_amount_poisha": 75050,
        "invoice_amount_poisha": 75050,
        "amount_difference_poisha": 0,
        "amount_difference_bdt": null,
        "sender_matches": null
      }
    }
  ],
  "unmatched": [],
  "invoices": [
    {
      "invoice_number": "INV-20261216-5621E7",
      "client_name": "Rahim Traders",
      "description": "Website redesign",
      "status": "awaiting_payment",
      "amount_poisha": 350000,
      "amount_bdt": "3500.00",
      "due_date": null,
      "updated_at": "2026-12-16T12:00:00+00:00",
      "pay_url": "https://pay.example.com/i/qCuYzfI9…"
    }
  ],
  "has_more": false,
  "next_before_id": null
}
```

`GET /api/v1/app/invoices/{invoice_number}` returns the full invoice, its
submissions, manual payments, and matching/linked `sms_events`.
`POST /api/v1/app/invoices/{invoice_number}/manual-payment` settles an unpaid
invoice from the phone (`method`: `cash`, `bank`, `wallet`, or `other`, with
optional `reference` and `note`) and links any matching unmatched `SmsEvent` when
a TrxID `reference` is provided.

Approving or rejecting takes an optional note and returns the new statuses:

```json
{ "note": "Checked the wallet statement." }
```

```json
{
  "submission_id": 12,
  "submission_status": "approved",
  "invoice_number": "INV-20261216-EC40A3",
  "invoice_status": "paid"
}
```

A decision that already happened returns **409**; an unknown submission returns
**404**. Every decision is written to the audit log with the actor
`device:<device name>`, so the dashboard shows which phone made the call.

Because this route can settle an invoice, treat the device token like a signing
key: store it only on the phone, revoke it from `/admin` when a phone is lost, and
use the confirmation dialog in the app before approving.

---

## Integration examples

### PHP / Laravel

```php
$response = Http::withToken(config('services.amarpay.key'))
    ->post(config('services.amarpay.url').'/api/v1/invoices', [
        'client_name' => $order->customer_name,
        'description' => 'Order '.$order->number,
        'amount' => number_format($order->total, 2, '.', ''),
        'external_id' => 'order-'.$order->id,
    ])
    ->throw();

$payUrl = $response->json('pay_url');
```

### Node.js

```js
const response = await fetch(`${AMARPAY_URL}/api/v1/invoices`, {
  method: "POST",
  headers: {
    Authorization: `Bearer ${AMARPAY_KEY}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    client_name: order.customerName,
    description: `Order ${order.number}`,
    amount: order.total.toFixed(2),
    external_id: `order-${order.id}`,
  }),
});
if (!response.ok) throw new Error(await response.text());
const invoice = await response.json();
```

### Python

```python
import httpx

response = httpx.post(
    f"{BASE_URL}/api/v1/invoices",
    headers={"Authorization": f"Bearer {API_KEY}"},
    json={
        "client_name": order.customer_name,
        "description": f"Order {order.number}",
        "amount": f"{order.total:.2f}",
        "external_id": f"order-{order.id}",
    },
    timeout=10,
)
response.raise_for_status()
pay_url = response.json()["pay_url"]
```

---

## Security notes

- Keep keys on the server. Never ship one in browser JavaScript, a mobile app,
  or a public repository.
- Use HTTPS. API keys are bearer credentials.
- Use `external_id` so retries cannot create duplicate invoices.
- One key per website and environment (`production`, `staging`) so rotation is
  painless.
- Revoke the key immediately if it leaks; affected requests start failing with
  401.
- There is no API rate limiting yet. If the service is public, put it behind a
  reverse proxy or add a per-key limit before heavy use.
- Audit entries for API activity use the actor `api:<prefix>`, so you can see
  which key created or cancelled an invoice.

## Sequence: from order to paid

1. Main website creates an invoice with `external_id = order-1234`.
2. It shows `pay_url` to the customer.
3. Customer pays, submits the TrxID.
4. Phone forwards the wallet SMS to `POST /api/v1/sms/events`.
5. Backend matches and marks the invoice `paid`.
6. Main website polls `GET /api/v1/invoices/order-1234` and sees `paid`.
7. It can link the customer to `receipt_url`.
