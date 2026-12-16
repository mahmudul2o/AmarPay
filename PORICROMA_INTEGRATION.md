# AmarPay → Poricroma Integration Guide

This guide explains how to connect your Poricroma storefront (`~/Desktop/files`)
to the AmarPay payment gateway (`~/Desktop/Desktop/Payment`) so Poricroma can
create invoices, receive webhooks when payments are confirmed, and reconcile
orders automatically.

## Prerequisites

- AmarPay running somewhere reachable by Poricroma (Docker, VPS, or subdomain)
- Both projects on the same network or reachable over HTTPS
- A shared secret token for webhook verification (never commit it)

---

## Part 1 — AmarPay side (already done)

The following framework has been added to AmarPay and committed locally:

### What was added

| File | Purpose |
|------|---------|
| `app/core/config.py` | `WEBHOOK_SECRET`, `WEBHOOK_BASE_URL`, `WEBHOOK_MAX_ATTEMPTS`, `WEBHOOK_TIMEOUT_SECONDS` settings |
| `app/services/settings_store.py` | DB-backed getters for the above settings (env fallback) |
| `app/models/webhook_delivery.py` | `WebhookDelivery` model — tracks every outbound webhook with status, retries, response |
| `app/services/webhook_delivery.py` | Service: signs payloads with HMAC-SHA256, POSTs to merchant URL, retries with exponential backoff (1m, 5m, 30m, 2h, 12h) |
| `app/api/webhooks.py` | Admin API: `GET /api/v1/webhooks` (list), `POST /api/v1/webhooks/retry-pending`, `POST /api/v1/webhooks/invoices/{ref}/notify` |
| `app/services/review.py` | Automatically schedules a webhook when an invoice is approved or manually marked paid |
| `alembic/versions/fcab47202a30_add_webhook_deliveries_table.py` | Migration creating the `webhook_deliveries` table |

### How it works

1. Poricroma calls `POST /api/v1/invoices` on AmarPay with `external_id` = Poricroma order ID and `redirect_url` = the Poricroma payment result page.
2. Customer pays on AmarPay's hosted page (`/i/{public_token}/pay/{account_id}`).
3. When the invoice reaches `PAID` or `CANCELLED`, AmarPay POSTs a signed JSON webhook to Poricroma's webhook URL.
4. Webhook delivery is tracked in `webhook_deliveries` with automatic retry on failure.

### Commit status

Commit `e2c6e53` is on `main` locally. `git push origin main` is blocked by a
network reset — retry when connectivity is restored, or push manually:

```bash
cd ~/Desktop/Payment
git push origin main
```

---

## Part 2 — Poricroma side (to implement)

### Step 1: Generate and share the webhook secret

On the AmarPay server, set a shared secret:

```bash
# In AmarPay .env or via the admin settings UI
WEBHOOK_SECRET=<random-32-char-string>
WEBHOOK_BASE_URL=https://poricroma.store/api/payments/webhook
```

Share this same secret with Poricroma. Store it in Poricroma's `.env` — never
commit it to Git (Poricroma's `.gitignore` already excludes `.env`).

### Step 2: Add a webhook endpoint to Poricroma's API

In `~/Desktop/files/canonical/api/index.php` (the master source), add:

```php
// POST /api/payments/webhook
// AmarPay calls this when an invoice is paid or cancelled
if ($path === '/api/payments/webhook' && $_SERVER['REQUEST_METHOD'] === 'POST') {
    // 1. Verify HMAC signature
    $signature = $_SERVER['HTTP_X_AMPARAY_SIGNATURE'] ?? '';
    $body = file_get_contents('php://input');
    $expected = hash_hmac('sha256', $body, $webhookSecret);
    if (!hash_equals($expected, $signature)) {
        http_response_code(401);
        echo json_encode(['error' => 'Invalid signature']);
        exit;
    }

    // 2. Parse payload
    $data = json_decode($body, true);
    $externalId = $data['external_id'] ?? null;
    $status = $data['status'] ?? null;
    $invoiceNumber = $data['invoice_number'] ?? null;

    // 3. Update order
    if ($externalId && $status) {
        $order = findOrderById($externalId);
        if ($order) {
            if ($status === 'paid') {
                markOrderPaid($order, $data);
            } elseif ($status === 'cancelled') {
                markOrderCancelled($order);
            }
            http_response_code(200);
            echo json_encode(['ok' => true]);
        } else {
            http_response_code(404);
            echo json_encode(['error' => 'Order not found']);
        }
    } else {
        http_response_code(400);
        echo json_encode(['error' => 'Missing fields']);
    }
    exit;
}
```

Key headers AmarPay sends:
- `X-AmarPay-Signature` — HMAC-SHA256 of the body using `WEBHOOK_SECRET`
- `X-AmarPay-Event` — `invoice.paid` or `invoice.cancelled`
- `X-AmarPay-Delivery` — delivery ID

### Step 3: Create invoices from Poricroma checkout

When a customer checks out on Poricroma and chooses "Pay online", call AmarPay:

```php
// POST https://<amarpay-host>/api/v1/invoices
$payload = json_encode([
    'amount' => $orderTotalBdt,          // e.g. 2499.00 (BDT)
    'external_id' => $orderId,           // Poricroma order ID
    'client_name' => $customerName,
    'client_email' => $customerEmail,
    'client_phone' => $customerPhone,
    'description' => 'Poricroma order #' . $orderId,
    'redirect_url' => 'https://poricroma.store/payment/?order=' . $orderId . '&token=' . $sessionToken,
]);
$headers = [
    'Content-Type: application/json',
    'X-API-Key: <amarpm-api-key>',   // or Authorization: Bearer <key>
];
$response = callAmarpayApi('/api/v1/invoices', $payload, $headers);
$invoice = json_decode($response, true);
$payUrl = $invoice['pay_url'];        // https://<amarpay-host>/i/<public_token>/pay/<account_id>
```

Then redirect the customer to `$payUrl`.

### Step 4: Handle the return URL

When AmarPay finishes, it redirects to `redirect_url` with query params:
- `?status=paid&invoice={public_token}&trx={transaction_id}` — on success
- `?status=cancelled` — on failure/cancel

Poricroma's `/payment/index.html` already has success/pending/rejected panels.
Update its JavaScript to read these params and show the right panel:

```javascript
const params = new URLSearchParams(window.location.search);
if (params.get('status') === 'paid') {
    showSuccessPanel(params.get('trx'));
} else if (params.get('status') === 'cancelled') {
    showRejectedPanel();
}
```

The webhook (Step 2) is the source of truth for order status; the redirect is
just for the customer's UX.

### Step 5: API key for Poricroma

Create an API key in AmarPay with `invoices:write` scope (for creating
invoices) and `invoices:read` (for lookup):

```bash
# Via AmarPay CLI
.venv/bin/python -m app/cli.py create-api-key --name poricroma --scopes invoices:write,invoices:read
```

Store the full key in Poricroma's `.env` (shown only once).

---

## Part 3 — API contract summary

### AmarPay endpoints Poricroma uses

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `POST /api/v1/invoices` | POST | API key (`invoices:write`) | Create invoice from order |
| `GET /api/v1/invoices/{ref}` | GET | API key (`invoices:read`) | Lookup invoice by number or external_id |
| `GET /api/v1/invoices` | GET | API key (`invoices:read`) | List invoices (filter by status, external_id) |
| `POST /api/v1/invoices/{ref}/cancel` | POST | API key (`invoices:write`) | Cancel an unpaid invoice |

### Webhook AmarPay sends to Poricroma

`POST {WEBHOOK_BASE_URL}` with headers:
- `Content-Type: application/json`
- `X-AmarPay-Signature: <hmac-sha256-hex>`
- `X-AmarPay-Event: invoice.paid\|invoice.cancelled`
- `X-AmarPay-Delivery: <delivery-id>`

Body:
```json
{
  "event": "invoice.paid",
  "invoice_number": "INV-1001",
  "external_id": "order-12345",
  "status": "paid",
  "amount_poisha": 249900,
  "amount_bdt": "2499.00",
  "currency": "BDT",
  "client_name": "Rahim Ahmed",
  "client_email": "rahim@example.com",
  "client_phone": "01712345678",
  "description": "Poricroma order #12345",
  "issued_at": "2026-12-16",
  "due_date": null,
  "redirect_url": "https://poricroma.store/payment/?order=12345",
  "occurred_at": "2026-12-16T10:30:00+00:00"
}
```

Poricroma verifies `X-AmarPay-Signature` using `WEBHOOK_SECRET`, then updates
the order matching `external_id`.

---

## Part 4 — Deployment checklist

### AmarPay
- [ ] Set `WEBHOOK_SECRET` in AmarPay `.env`
- [ ] Set `WEBHOOK_BASE_URL` to `https://poricroma.store/api/payments/webhook`
- [ ] Run `alembic upgrade head` to create `webhook_deliveries` table
- [ ] Create API key for Poricroma (`invoices:write,invoices:read`)
- [ ] Confirm AmarPay is reachable from Poricroma's server over HTTPS

### Poricroma
- [ ] Add webhook endpoint to `canonical/api/index.php`
- [ ] Run `bash scripts/sync-sources.sh` to sync to both packages
- [ ] Add `WEBHOOK_SECRET` and `AMARPAY_API_KEY` to Poricroma `.env`
- [ ] Update `payment/index.html` JS to handle `?status=paid\|cancelled`
- [ ] Test: create order → pay on AmarPay → webhook hits Poricroma → order marked paid

### Both repos (per AGENTS.md)
- [ ] Build gates pass (`php -l`, `node --check` for Poricroma; `pytest`, `ruff`, `mypy` for AmarPay)
- [ ] `git add -A`, commit, push to **both** `origin main` and `old main`

---

## Part 5 — Rollback

If something goes wrong:

1. **AmarPay**: unset `WEBHOOK_SECRET` → webhooks are disabled, no outbound calls
2. **Poricroma**: remove the webhook endpoint → returns 404, AmarPay retries then fails safely
3. Orders remain in their pre-payment state; COD and manual bKash/Nagad continue working

No data is deleted — `webhook_deliveries` only records attempts, and invoice
status changes are already audited in `audit_logs`.

---

## Support

- AmarPay tests: `cd ~/Desktop/Payment && .venv/bin/python -m pytest -q`
- AmarPay lint: `.venv/bin/ruff check .`
- AmarPay types: `.venm/bin/mypy app/`
- Poricroma tests: `cd ~/Desktop/files && bash tests/run-tests.sh`
