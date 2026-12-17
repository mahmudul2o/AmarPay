# AmarPay Integration Guide

Connect your website to AmarPay for automated BDT payments via bKash, Nagad, Rocket, and Upay.

## Quick Start

### 1. Prerequisites
- AmarPay server running at your domain (e.g., `pay.yoursite.com`)
- Admin access to create invoices
- SSL certificate (required for production)

### 2. Create an Invoice via API

```bash
curl -X POST "https://pay.yoursite.com/api/v1/invoices" \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: unique-key-123" \
  -d '{
    "client_name": "John Doe",
    "client_email": "john@example.com",
    "amount": 1500.50,
    "description": "Website design service",
    "redirect_url": "https://yoursite.com/payment-result"
  }'
```

**Response:**
```json
{
  "invoice_id": "inv_abc123",
  "invoice_number": "INV-2026-001",
  "public_token": "tok_xyz789",
  "payment_url": "https://pay.yoursite.com/i/tok_xyz789",
  "amount": 1500.50,
  "currency": "BDT",
  "status": "draft",
  "expires_at": "2026-12-18T10:30:00Z"
}
```

### 3. Redirect Customer to Payment Page

```html
<!-- On your checkout page -->
<a href="https://pay.yoursite.com/i/tok_xyz789" class="btn-pay">
  Pay ৳1,500.50
</a>
```

### 4. Handle Payment Result

Your `redirect_url` receives:
```
https://yoursite.com/payment-result?status=paid&invoice=INV-2026-001
```

| Status | Meaning |
|--------|---------|
| `paid` | Payment verified & approved |
| `cancelled` | Expired or cancelled |
| `pending_review` | Amount mismatch, manual review needed |

---

## Detailed API Reference

### Create Invoice
```
POST /api/v1/invoices
```

| Field | Required | Type | Description |
|-------|----------|------|-------------|
| `client_name` | Yes | string | Customer name |
| `client_email` | No | string | For notifications |
| `client_phone` | No | string | For SMS (BD format) |
| `amount` | Yes | number | Amount in BDT (e.g., 1500.50) |
| `description` | Yes | string | Invoice description |
| `notes` | No | string | Shown to customer |
| `due_date` | No | date | ISO date (YYYY-MM-DD) |
| `redirect_url` | No | URL | Post-payment redirect |
| `metadata` | No | object | Custom data |

**Headers:**
```
Authorization: Bearer YOUR_API_KEY
Content-Type: application/json
Idempotency-Key: unique-per-request
X-AmarPay-Timestamp: 1702819200000  (optional, ms since epoch)
```

### Get Invoice Status
```
GET /api/v1/invoices/{invoice_id}
```

### List Invoices
```
GET /api/v1/invoices?status=paid&limit=50&offset=0
```

### Webhook Events
Configure webhook URL in admin panel → Settings → Webhooks.

Events:
- `invoice.created`
- `invoice.paid`
- `invoice.cancelled`
- `invoice.expired`
- `payment.submitted`
- `payment.approved`
- `payment.rejected`

Webhook payload:
```json
{
  "event": "invoice.paid",
  "timestamp": "2026-12-17T10:30:00Z",
  "data": {
    "invoice_id": "inv_abc123",
    "invoice_number": "INV-2026-001",
    "amount": 1500.50,
    "currency": "BDT",
    "client_email": "john@example.com",
    "payment_method": "bKash",
    "transaction_id": "TRX123456"
  }
}
```

Verify signature:
```python
import hmac, hashlib

def verify_webhook(payload, signature, secret):
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
```

---

## Payment Flow

```
1. Your Site          AmarPay              Customer Wallet
   |                    |                       |
   |-- Create Invoice -->|                       |
   |<-- payment_url -----|                       |
   |                    |                       |
   |-- Redirect ------->|                       |
   |                    |-- Show wallets ------>|
   |                    |<-- Select wallet -----|
   |                    |                       |
   |                    |-- Instructions ------>|
   |                    |                       |
   |                    |<-- Send money --------|
   |                    |                       |
   |                    |-- Submit TrxID ------>|
   |                    |                       |
   |                    |-- Match SMS --------->|
   |                    |<-- Auto-approve ------|
   |                    |                       |
   |<-- Redirect (paid)-|                       |
   |                    |                       |
   |-- Verify webhook --|                       |
```

---

## Integration Examples

### PHP (Laravel)
```php
use Illuminate\Support\Facades\Http;

$response = Http::withHeaders([
    'Authorization' => 'Bearer ' . config('services.amarpay.key'),
    'Idempotency-Key' => Str::uuid(),
])->post('https://pay.yoursite.com/api/v1/invoices', [
    'client_name' => $order->customer_name,
    'client_email' => $order->customer_email,
    'amount' => $order->total,
    'description' => "Order #{$order->id}",
    'redirect_url' => route('payment.result'),
    'metadata' => ['order_id' => $order->id],
]);

$invoice = $response->json();
return redirect($invoice['payment_url']);
```

### Node.js (Express)
```javascript
const axios = require('axios');

async function createInvoice(order) {
  const response = await axios.post('https://pay.yoursite.com/api/v1/invoices', {
    client_name: order.customerName,
    client_email: order.customerEmail,
    amount: order.total,
    description: `Order #${order.id}`,
    redirect_url: 'https://yoursite.com/payment-result',
    metadata: { order_id: order.id }
  }, {
    headers: {
      'Authorization': `Bearer ${process.env.AMARPAY_API_KEY}`,
      'Idempotency-Key': crypto.randomUUID()
    }
  });
  return response.data.payment_url;
}
```

### Python (Django/Flask)
```python
import requests, uuid

def create_invoice(order):
    resp = requests.post(
        'https://pay.yoursite.com/api/v1/invoices',
        json={
            'client_name': order.customer_name,
            'client_email': order.customer_email,
            'amount': float(order.total),
            'description': f'Order #{order.id}',
            'redirect_url': 'https://yoursite.com/payment-result',
            'metadata': {'order_id': order.id}
        },
        headers={
            'Authorization': f'Bearer {settings.AMARPAY_API_KEY}',
            'Idempotency-Key': str(uuid.uuid4())
        }
    )
    resp.raise_for_status()
    return resp.json()['payment_url']
```

### WordPress (WooCommerce)
```php
// functions.php
add_action('woocommerce_thankyou', 'amarpay_redirect');
function amarpay_redirect($order_id) {
    $order = wc_get_order($order_id);
    $invoice = create_amarpay_invoice($order);
    wp_redirect($invoice['payment_url']);
    exit;
}
```

---

## Testing

### Sandbox Mode
Use test credentials:
- Server: `https://sandbox.amarpay.example.com`
- API Key: `amp_test_xxx`
- Test wallets: Any number, no real money moved

### Test Cards
| Wallet | Test Number | Test TrxID |
|--------|-------------|------------|
| bKash | 01700000000 | TESTBKASH123 |
| Nagad | 01800000000 | TESTNAGAD123 |
| Rocket | 01900000000 | TESTROCKET123 |
| Upay | 01600000000 | TESTUPAY123 |

---

## Production Checklist

- [ ] SSL certificate installed
- [ ] API key generated in Admin → API Keys
- [ ] Webhook URL configured & verified
- [ ] Wallet accounts added in Admin → Payment Accounts
- [ ] Test transaction completed end-to-end
- [ ] Idempotency keys implemented
- [ ] Webhook signature verification added
- [ ] Error handling for network failures
- [ ] Logging for audit trail

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `401 Unauthorized` | Check API key, ensure `Bearer ` prefix |
| `409 Conflict` | Duplicate idempotency key, use unique key |
| `422 Validation Error` | Check required fields, amount format |
| Webhook not received | Verify URL accessible, check firewall |
| Payment stuck "pending" | Check SMS gateway, wallet matching |

---

## Support

- **Admin Panel**: `https://pay.yoursite.com/admin`
- **API Docs**: `https://pay.yoursite.com/docs` (OpenAPI)
- **Webhook Logs**: Admin → Webhooks → Deliveries
- **Email**: support@amarpay.example.com

---

## Security Notes

1. **Never expose API keys** in frontend code
2. **Always verify webhook signatures**
3. **Use HTTPS only** in production
4. **Rotate API keys** periodically (Admin → API Keys)
5. **Monitor webhook delivery** failures
6. **Set IP allowlist** for API access if possible