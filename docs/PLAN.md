# Draft Plan — Personal Payment Automation System

**Status:** Draft — personal payment automation confirmed; provider and stack open  
**Last updated:** 2026-12-15  
**Working name:** AmarPay (ownership of the name not yet confirmed)

**Confirmed scope:** This project will **accept payments for the owner through a licensed payment service provider (PSP)** and automate the surrounding workflow. It will not become a payment processor or gateway for third parties. See [DECISIONS.md](DECISIONS.md) for the decision log. Several implementation choices are still open; see [Open decisions](#open-decisions).

---

## 1. Scope

### In scope for the first useful version

1. **Payment requests / invoices** — create an order with a fixed amount and currency, and get a hosted checkout link.
2. **Hosted checkout** — the customer pays on the provider's secure page. Our system never sees or stores raw card details.
3. **Trusted payment confirmation** — verify the provider webhook signature, deduplicate events, and move the order through a controlled state machine. The browser success page is informational only.
4. **Receipts and notifications** — email or message the customer and owner after a verified payment.
5. **Admin dashboard** — one owner account with MFA; list orders, inspect events, issue an approved refund, resend a receipt.
6. **Reconciliation** — compare internal records with the provider's settlement/payout report so fees and net amounts are visible.
7. **Audit trail** — append-only record of sensitive actions (refund, manual status change, login, configuration change).

### Explicitly out of scope initially

- Becoming a card processor, bank, wallet, or remittance business.
- Holding customer funds or settling money to third-party merchants.
- Merchant onboarding, KYC/AML programs, or split payments.
- Storing PAN, CVV/CVC, or provider credentials in Git.
- Fully automated refunds or payouts without human approval.
- Microservices, multi-region active/active, or complex event streaming.

### Definition of “automated”

A payment is created once; the provider collects the money; signed webhooks trigger confirmation, receipt delivery, owner notification, ledger entries, and reconciliation. Ambiguous or high-risk cases (amount mismatch, late payment, duplicate event, dispute, refund) are flagged for manual review rather than guessed at.

---

## 2. Recommended architecture

Start with a **modular monolith, PostgreSQL, and a background worker**. This is easy to reason about, back up, and secure, and avoids distributed-system failure modes that a personal project does not need.

```text
Customer / Owner
      |
      v
Web app (admin + hosted checkout return pages)
      |
      +--> Application modules (orders, payments, refunds, reconciliation, auth)
      |          |
      |          +--> PostgreSQL (source of truth for app state)
      |          +--> Job queue / worker (receipts, notifications, report imports)
      |          +--> Email or messaging provider
      |
      v
Provider adapter ---> Licensed PSP (hosted checkout + signed webhooks)

Webhook endpoint <--- PSP
      |
      +--> verify signature -> persist raw event -> idempotent processing
```

### Proposed default stack (to confirm)

| Layer | Default proposal | Why |
|---|---|---|
| Language | TypeScript | One language across UI, API, and worker |
| Web app | Next.js (App Router) | Simple full-stack app; good hosted pages and admin UI |
| Database | PostgreSQL | Transactions, uniqueness constraints, reliable money records |
| ORM/migrations | Drizzle ORM | Explicit SQL-friendly schema and migrations |
| Background jobs | `pg-boss` (Postgres-backed) | No extra queue service for personal scale |
| Auth | Auth.js or Better Auth with MFA/TOTP | Owner-only admin, secure sessions |
| Tests | Vitest + Playwright | Unit tests for money/state logic; end-to-end checkout tests |
| Local dev | Docker Compose for Postgres | Reproducible environment |
| Hosting | Managed app platform + managed Postgres | HTTPS, backups, secret management without server administration |

Alternatives are fine (for example, Python/FastAPI + PostgreSQL). The important parts are the boundaries, state machine, idempotency, and testing — not the framework.

### Provider adapter boundary

Keep all PSP-specific code behind one internal interface:

- `createCheckout(order)` → checkout URL + provider reference
- `verifyWebhook(headers, rawBody)` → verified event
- `fetchPayment(providerPaymentId)` → authoritative status (fallback for missed webhooks)
- `refund(payment, amount, idempotencyKey)` → refund record
- `listSettlements(from, to)` → payouts/settlement report

This lets us start with one provider in sandbox and add another later without rewriting order logic.

### Suggested core data model

All amounts are stored as **integer minor units** (for example, poisha/cents) with an ISO currency code; never floating point.

- `orders` — public ID, description, amount, currency, customer contact, status, timestamps.
- `payment_attempts` — order, provider, provider payment/session ID, method summary, status, amount.
- `webhook_events` — provider, unique provider event ID, verified flag, raw payload, received/processed timestamps, processing result. Unique index on `(provider, provider_event_id)`.
- `refunds` — payment, amount, reason, status, provider refund ID, approver, timestamps.
- `ledger_entries` — append-only entries for charge, provider fee, refund, fee reversal, adjustment, and payout; each links to its source record.
- `settlements` / `settlement_items` — imported provider payout reports and their link to individual payments/refunds.
- `audit_logs` — actor, action, target type/ID, metadata, timestamp.
- `jobs` — queued background work.

### Order state machine

```text
DRAFT -> OPEN -> PAID -> FULFILLED
          |       |  \-> PARTIALLY_REFUNDED -> REFUNDED
          |       \-> DISPUTED
          v
      EXPIRED / CANCELLED / FAILED
```

Rules:

- Only server-side code changes status; every transition is validated.
- Only a **verified webhook** or an authoritative provider status check can mark an order `PAID`.
- A duplicate webhook, out-of-order event, or browser refresh must not create a second payment, receipt, ledger entry, or notification.
- A paid amount/currency mismatch never silently marks an order paid; it is flagged for review.
- Transitions and their side effects are committed in one database transaction; notifications run through the job queue after commit.

### Key correctness rules

- **Verify before trust:** check the webhook signature against the raw request body and reject stale timestamps.
- **Idempotency everywhere:** unique constraints on provider event IDs and refund/create-payment idempotency keys; worker jobs are retry-safe.
- **Provider is authoritative for money movement:** when in doubt, re-fetch payment status and compare with settlement reports.
- **No negative balances:** refunds cannot exceed captured minus already-refunded amounts; enforce in a transaction.
- **Append-only money history:** corrections are new ledger entries, never edits or deletes.
- **Auditability:** sensitive actions and webhook processing results are logged.

---

## 3. Security and privacy baseline

- Hosted checkout or provider tokenization only; no raw cardholder data touches our servers.
- Secrets live in `.env` locally and a secret manager in deployment; `.env*` is ignored except `.env.example`.
- Admin access: MFA, strong password hashing, secure HTTP-only cookies, session expiry, login throttling, and rate limiting.
- Webhook endpoint: signature verification, replay protection, size limits, structured logging without sensitive payload fields.
- Input validation on every boundary; parameterized queries; CSRF protection for admin mutations.
- HTTPS only, security headers (HSTS, CSP, frame restrictions), dependency and secret scanning in CI.
- Encrypted database backups with periodic restore tests; least-privilege provider API keys; separate sandbox and live credentials.
- Alerts for failed webhook processing, payment/amount mismatches, refund failures, and unusual admin activity.
- Data minimization: collect only the customer contact details needed for receipts/support; document retention and deletion.

---

## 4. Repository and delivery workflow

- `main` is always deployable; use short-lived branches and pull requests.
- Each meaningful step is committed locally and pushed to `origin` so GitHub is the backup and collaboration point.
- CI (once scaffolding exists): format/lint, type-check, unit + integration tests, build, secret scan, dependency audit.
- No direct secrets, customer data, or production dumps in commits, issues, screenshots, or CI logs.
- Database changes only through reviewed migrations committed to the repo.
- **Repository visibility:** the GitHub repo is currently publicly accessible. For a payment application, make it private and invite collaborators explicitly. If it must stay public, treat all code and docs as permanently public and keep operational details out.

---

## 5. Phased roadmap

### Phase 0 — Decisions and guardrails (now)

- Confirm the business model, country, currency, payment methods, and provider.
- Confirm naming rights for “AmarPay”.
- Make the repository private (recommended) and define collaborator roles.
- Write a one-page threat model and a live-readiness checklist.
- **Exit:** decisions recorded; no real money involved.

### Phase 1 — Foundation

- Scaffold the chosen stack, environment validation, `.env.example`, Docker Compose Postgres.
- Database schema + migrations for orders and webhook events (start small, grow with phases).
- Health endpoint, structured logging, error handling, CI pipeline.
- **Exit:** app runs locally and in a staging environment; CI is green.

### Phase 2 — Payment sandbox MVP

- Provider adapter + hosted checkout creation.
- Signed webhook endpoint with persistence, deduplication, and retry-safe processing.
- Order state machine, fallback status fetch, and reconciliation-safe ledger entries for charges and fees.
- Receipt and owner notification jobs.
- Owner-only admin login with MFA, order list/detail, and webhook event viewer.
- Tests: state transitions, duplicate/out-of-order webhooks, bad signature, amount mismatch, concurrency.
- **Exit:** end-to-end sandbox payment works reliably; full test suite passes.

### Phase 3 — Automation and reconciliation

- Daily provider settlement/payout import and matching against charges/refunds/fees.
- Unmatched-item review queue and alerting.
- Manual-approval refund flow with idempotency and audit log.
- Report views: revenue, fees, refunds, net payout.
- **Exit:** sandbox settlement data reconciles with internal records.

### Phase 4 — Hardening and live pilot

- Security review against the threat model, rate limits, backups + restore drill, monitoring/alerting.
- Privacy/terms/refund-policy pages and data retention rules.
- Provider live-mode onboarding/approval as required (KYC, bank account, etc.).
- Small live pilot with low limits and manual oversight; verify one real payment, one refund, and one settlement.
- **Exit:** signed live-readiness checklist complete; kill switch documented.

### Phase 5 — Later enhancements

- Subscriptions, recurring invoices, payment reminders.
- Additional providers and routing rules (only behind the adapter interface).
- Guardrailed payout automation with approval limits and anomaly checks.
- Multi-currency and accounting exports.

---

## 6. Open decisions

| # | Decision | Recommendation / notes |
|---|---|---|
| 1 | Business model | **Confirmed:** accept payments for your own products/services via a licensed PSP. Becoming a gateway for other merchants is out of scope. |
| 2 | Country, currency, payment methods | Determines which licensed providers are available (cards, mobile wallets, bank transfer, international cards). |
| 3 | Provider | Choose one with a sandbox, signed webhooks, and official API docs. Do not hardcode a provider before confirming availability in your country. |
| 4 | Meaning of “automated” | Confirm priority: payment links/invoices, subscriptions, receipts, refunds, reconciliation, notifications, or payouts. |
| 5 | Stack and hosting | Default proposal above; confirm preference and budget. |
| 6 | Repository visibility | Currently public; recommend private for the payment app. Personal project with invited collaborators, or public portfolio? |
| 7 | Naming | Confirm you have the right to use “AmarPay”; otherwise rename before public launch. |

---

## 7. Immediate next steps

1. Answer the open decisions (at minimum #1–#4 and #6).
2. Record the confirmed choices in this document.
3. Scaffold Phase 1 in small commits, pushing each step to GitHub.
4. Begin provider sandbox integration only after the provider and scope are confirmed.
