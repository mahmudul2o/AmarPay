# Plan — Personal Payment Automation (Bangladesh / BDT)

**Status:** Scope confirmed; collection method and provider still open  
**Last updated:** 2026-12-15  
**Working name:** AmarPay (ownership of the name not yet confirmed)

## Confirmed choices

- **Business model:** personal payment automation for the owner's own payments, not a gateway for third-party merchants.
- **Country / currency:** Bangladesh / BDT.
- **Payment methods:** mobile banking wallets used in Bangladesh. Start with bKash, Nagad, Rocket, and Upay; make the list configurable so more can be added later.
- **Product:** one-time client invoices.
- **Stack:** Python + FastAPI + MySQL.
- **Fund handling:** the owner's wallet/merchant account receives the money. The application does not hold funds or store card data.

See [DECISIONS.md](DECISIONS.md) for the decision log.

---

## 1. The critical decision: how payments are confirmed

There are two valid models. They are not equivalent.

### Model A — Manual wallet transfer + owner verification

The customer opens an invoice, sees the owner's active wallet accounts (bKash, Nagad, Rocket, Upay, etc.), sends the money through the wallet app, then submits the sender number and transaction ID. The invoice becomes **PAYMENT_SUBMITTED**, not paid. The owner checks the wallet statement and approves or rejects it.

**This is the realistic option for personal mobile-banking accounts.** It automates invoices, payment instructions, notifications, receipt generation, and reconciliation — but **not payment confirmation**.

Important limits:

- Personal wallet accounts generally do not provide merchant APIs or webhooks.
- The application must never automate the banking app, OTP, PIN, or scrape statements.
- A screenshot or transaction ID is a claim, not proof. The owner must verify the money in the wallet statement before approving.
- Transaction IDs must be unique per wallet account, and duplicate submissions must be blocked and flagged.
- Using a personal account to receive business payments may violate the provider's terms. Confirm this with the provider; a merchant account is the safer route.

### Model B — Licensed PSP / aggregator API

The owner obtains a merchant account with a licensed Bangladeshi payment service provider or aggregator that supports mobile wallets. The application creates a hosted checkout, receives signed webhooks, and marks the invoice paid automatically.

This provides real automation but depends on:

- merchant eligibility and KYC approval;
- supported wallets and settlement terms;
- official API access and signed webhooks;
- provider fees and settlement timing.

Do not hardcode a provider until its current merchant terms and API capabilities are confirmed.

### Recommended path

Start with **Model A** if the accounts are personal. Build the invoice and verification workflow cleanly, with a provider adapter boundary so **Model B** can be added later without rewriting the core.

---

## 2. Recommended MVP

1. Owner logs in with MFA.
2. Owner creates a one-time invoice in BDT.
3. System generates an unguessable public invoice link.
4. Customer opens the link and sees the amount, reference, due date, and active wallet accounts.
5. Customer pays through a wallet app, then submits sender number + transaction ID (screenshot optional).
6. Owner receives a notification and reviews the submission against the wallet statement.
7. Owner approves it → invoice becomes paid, ledger entry is written, receipt is generated.
8. Owner rejects it with a reason → invoice returns to awaiting payment.
9. Dashboard shows outstanding, submitted, paid, overdue, and rejected invoices.

**Not in MVP:** subscriptions, automatic wallet confirmation, automatic refunds, payouts, multi-currency, third-party merchants, or card processing.

---

## 3. Architecture

Use a **modular monolith** and a small background worker. Avoid microservices for this scale.

```text
Customer / Owner
      |
      v
FastAPI application
  - Admin UI (Jinja2 + HTMX)
  - Public invoice pages
  - Invoice/payment/verification modules
  - Auth + audit logging
      |
      +--> MySQL 8 (source of truth)
      +--> Background worker (receipts, notifications, reminders)
      +--> Email / Telegram notification provider
      |
      +--> Optional later: PSP adapter -> hosted checkout + webhooks
```

### Stack

| Layer | Choice |
|---|---|
| Language | Python 3.12+ |
| Web framework | FastAPI |
| Database | MySQL 8+, `utf8mb4` |
| ORM / migrations | SQLAlchemy 2.0 + Alembic |
| Validation / settings | Pydantic v2 + pydantic-settings |
| UI | Jinja2 + HTMX + Tailwind CSS (server-rendered, responsive) |
| Auth | Argon2 password hashing, server-side sessions, TOTP MFA |
| Background work | Database-backed outbox + worker process; no Redis required initially |
| Tests | pytest + httpx; Playwright for critical browser flows |
| Local environment | Docker Compose for MySQL |
| CI | GitHub Actions: lint, type-check, tests, migration check, secret scan |

A separate React frontend is unnecessary for the first version. The FastAPI API can support one later.

### Suggested project structure

```text
app/
  main.py
  core/            # settings, security, logging
  db/              # engine, session, base
  models/          # SQLAlchemy models
  schemas/         # Pydantic request/response models
  services/        # invoice, payment verification, receipts, notifications
  api/             # JSON/admin routes
  web/             # Jinja2 pages and HTMX endpoints
  templates/
  static/
  workers/         # outbox/notification worker
alembic/
tests/
docs/
```

### Data model for Model A

All amounts are stored as integer **poisha** (`BIGINT`), with currency `BDT`. Never use floating point for money.

- `admin_users` — email, password hash, MFA secret, active flag, timestamps.
- `admin_sessions` — hashed session token, expiry, IP/user agent, revoked flag.
- `clients` — optional reusable client record: name, email, phone.
- `invoices` — invoice number, public token, client details, description, amount, currency, issue/due dates, status, notes, timestamps.
- `payment_accounts` — wallet provider, label, account number, account holder, account type, instructions, optional QR image, active flag, sort order.
- `payment_submissions` — invoice, chosen account, sender number, transaction ID, claimed amount, paid-at time, optional private screenshot, status, reviewer, review notes, timestamps.
- `ledger_entries` — append-only charge/reversal/adjustment entries linked to invoices and submissions.
- `receipts` — receipt number, invoice, issued time, delivery status.
- `audit_logs` — actor, action, target, metadata, IP, timestamp.
- `outbox_jobs` — queued notifications/receipts with retry state.

### Invoice state machine

```text
DRAFT -> SENT -> AWAITING_PAYMENT -> PAYMENT_SUBMITTED -> PAID
                       |                    |
                       |                    +-> AWAITING_PAYMENT  (rejected)
                       +-> OVERDUE
                       +-> CANCELLED
```

Rules:

- A customer submission only moves an invoice to `PAYMENT_SUBMITTED`.
- Only an authenticated owner approval moves it to `PAID`.
- Approval is transactional: validate amount/currency, write the ledger entry, update the invoice, create the receipt/outbox job, and write the audit log.
- A transaction ID is unique per payment account. A duplicate is rejected and flagged.
- Amount mismatch is flagged for review, never silently accepted.
- Rejected submissions keep their history; they are not deleted.

### Model B adapter boundary (later)

Keep provider-specific code behind an interface:

- `create_checkout(invoice)` → checkout URL + provider reference
- `verify_webhook(headers, raw_body)` → verified event
- `fetch_payment(provider_payment_id)` → authoritative status
- `refund(payment, amount, idempotency_key)` → refund record
- `list_settlements(from, to)` → payout/settlement report

Webhook processing must verify signatures, persist raw events, deduplicate by provider event ID, and be retry-safe. A browser redirect must never mark an invoice paid.

---

## 4. Security and privacy

- Owner-only admin with MFA, Argon2 password hashing, secure HTTP-only cookies, session expiry, CSRF protection, and login rate limiting.
- Public invoice links use random tokens, not sequential IDs, and expose only the minimum necessary information.
- Wallet account numbers are sensitive personal data: show them only on active invoices, mask them in logs, and never commit real account details to Git.
- No OTP, PIN, banking-app automation, or statement scraping. Ever.
- Uploaded screenshots are optional, private, size/type validated, and never publicly served.
- All admin mutations and payment approvals are audit-logged.
- HTTPS only; security headers; input validation; parameterized queries; rate limits.
- Secrets in `.env` locally and a secret manager in deployment. Only `.env.example` is committed.
- Encrypted MySQL backups with periodic restore tests.
- Alerts for duplicate transaction IDs, repeated rejected submissions, failed notifications, and unusual admin activity.

### Provider-terms check

Before going live, confirm with bKash/Nagad/Rocket/Upay (and any aggregator) whether the intended use of the account is permitted. This plan does not replace their terms, merchant rules, or local legal/tax advice.

---

## 5. Delivery workflow

- `main` is deployable; use short-lived branches and pull requests.
- Commit and push each meaningful step to `origin` so GitHub is the backup.
- Add tests with each feature, especially invoice state transitions and payment approval.
- No real customer data, wallet numbers, screenshots, or credentials in Git.
- Keep decisions in [DECISIONS.md](DECISIONS.md) and update this plan when scope changes.
- Make the GitHub repository private before adding application code. It is currently public.
- Use a staging environment and sandbox/test invoices before real client use.

---

## 6. Phased roadmap

### Phase 0 — Final decisions

- Choose Model A (manual verification) or Model B (merchant API). Recommended starting point: Model A.
- Confirm whether the wallet accounts are personal or merchant accounts.
- Confirm the name “AmarPay” or choose a different name.
- Make the repository private.
- **Exit:** collection model, provider approach, and name decided.

### Phase 1 — Foundation

- Scaffold FastAPI, MySQL, SQLAlchemy, Alembic, Jinja2/HTMX, Docker Compose.
- Settings, logging, health check, error handling, CI.
- Admin user bootstrap, login, sessions, MFA, CSRF.
- Base layout and dashboard shell.
- **Exit:** app runs locally; admin can log in securely; CI is green.

### Phase 2 — Invoice MVP

- Client and invoice CRUD.
- BDT amounts in poisha; invoice numbering; due dates.
- Public invoice page with unguessable token.
- Payment-account configuration (bKash, Nagad, Rocket, Upay, other).
- Invoice states, overdue handling, cancellation.
- **Exit:** owner can create and share a correct invoice.

### Phase 3 — Manual payment verification

- Customer payment submission form (sender number, transaction ID, amount, paid-at, optional screenshot).
- Duplicate and mismatch detection.
- Owner review queue with approve/reject and audit log.
- Ledger entry, receipt generation, email/Telegram notifications.
- Tests for duplicate IDs, wrong amounts, repeated submissions, unauthorized approval.
- **Exit:** one complete invoice → payment → verification → receipt flow works end-to-end with test data.

### Phase 4 — Automation and reporting

- Payment reminders and overdue notifications.
- Dashboard totals: outstanding, submitted, paid, overdue, rejected.
- CSV export for accounting.
- Optional private screenshot storage and retention policy.
- **Exit:** daily workflow is usable without manual database work.

### Phase 5 — Optional provider integration

- Add a licensed PSP/aggregator adapter only if merchant access is available.
- Hosted checkout, signed webhooks, idempotent processing, settlement import.
- Keep manual verification as a fallback.
- **Exit:** provider sandbox payment and webhook reconciliation pass.

### Phase 6 — Hardening and live pilot

- Threat-model review, rate limits, backup/restore drill, monitoring, alerting.
- Privacy/refund policy and data-retention rules.
- Small live pilot with one client and a low amount.
- **Exit:** live checklist signed off; rollback/kill switch documented.

---

## 7. Open decisions

| # | Decision | Notes |
|---|---|---|
| 1 | Collection model | **Model A** manual wallet verification (works with personal accounts) or **Model B** merchant/aggregator API (true automation). Recommended: A first. |
| 2 | Account type | Are the bKash/Nagad/Rocket/Upay accounts personal, merchant, or a mix? |
| 3 | Wallet list | Start with bKash, Nagad, Rocket, Upay. Add others only when needed. |
| 4 | Provider (Model B) | Confirm merchant eligibility, wallet coverage, fees, settlement, API, and webhooks directly with the provider. |
| 5 | Notifications | Email, Telegram, or both? |
| 6 | Screenshot upload | Include optional private screenshots, or transaction ID only? |
| 7 | Hosting | Where will the app and MySQL run? |
| 8 | Repository visibility | Currently public; private recommended. |
| 9 | Name | Confirm rights to “AmarPay” or rename. |

---

## 8. Immediate next steps

1. Confirm **Model A or Model B**.
2. Confirm whether the wallet accounts are **personal or merchant**.
3. Make the GitHub repository private.
4. Then scaffold Phase 1 and push it in small commits.
