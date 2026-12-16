# Plan — SMS-Assisted Automatic Payment Approval (Bangladesh / BDT)

**Status:** Backend, MySQL, owner admin UI, HTTP API, and Android app configured; QR pairing, background sync, balance verification, TOTP MFA, rate limiting, email alerts, backups, and a reconciliation report implemented; bKash/Nagad SMS formats covered; live test payment, restore drill, and Rocket/Upay samples pending  
**Last updated:** 2026-12-16  
**Working name:** AmarPay (ownership of the name not yet confirmed)

## Confirmed choices

- **Business model:** personal payment automation for the owner's own payments, not a gateway for third-party merchants.
- **Country / currency:** Bangladesh / BDT.
- **Payment methods:** mobile banking wallets used in Bangladesh. Start with bKash, Nagad, Rocket, and Upay; keep the list configurable.
- **Product:** one-time client invoices.
- **Customer flow:** choose a wallet → see payment instructions → pay → submit the transaction ID.
- **Confirmation:** automatic approval from transaction SMS received on the owner's Android phone.
- **Wallet accounts:** personal bKash/Nagad/Rocket/Upay accounts. Provider terms still need review before live use.
- **Auto-approval limit:** none. Every exact match can auto-approve; keep a kill switch and daily reconciliation.
- **Android support:** Android 11+ (minSdk 30), compatible with the owner's Android 14 phone and future phones.
- **Stack:** Python + FastAPI + MySQL, plus an Android companion app.

See [DECISIONS.md](DECISIONS.md) for the decision log.

---

## 1. How the system works

```text
Owner creates invoice
        |
        v
Client opens invoice link and pays from bKash/Nagad/Rocket/Upay
        |
        +--> Client submits transaction ID + sender number on the invoice page
        |
        v
Owner's Android phone receives the wallet transaction SMS
        |
        v
Android app filters allowlisted wallet senders, forwards the message over HTTPS
        |
        v
FastAPI backend parses the SMS and matches it against the invoice
        |
        +--> Exact match: invoice PAID, ledger entry, receipt, notification
        |
        +--> No exact match: invoice stays PENDING / goes to review queue
```

The customer’s transaction ID and the SMS transaction ID must match. The amount must also match the invoice amount exactly. If either is missing or different, the payment is **not** auto-approved.

---

## 2. What “automatic” means — and what it does not mean

### Auto-approve only when all checks pass

1. The SMS came from an allowlisted wallet sender ID.
2. The message matches a known **incoming credit** transaction template for that wallet.
3. The backend can extract a transaction ID and an amount.
4. The transaction ID matches the customer-submitted transaction ID.
5. The amount equals the invoice amount exactly, in poisha.
6. The currency is BDT.
7. The sender number matches the customer-submitted sender number when the SMS includes it.
8. The invoice is awaiting payment or has a pending submission.
9. The transaction ID has not already been used.
10. The SMS is within the allowed time window.
11. The device is registered and authenticated.
12. No conflicting invoice or duplicate SMS exists.

If any check fails, the payment goes to **PENDING_REVIEW**. It is never guessed.

### Important limitation

SMS is a **signal, not cryptographic proof**. It can be delayed, malformed, or forged on a compromised device. For that reason:

- auto-approval is limited to exact matches;
- high-value payments can require review above a configurable threshold;
- the owner can disable auto-approval with a kill switch;
- daily reconciliation against the wallet statement is still required;
- a provider merchant API/webhook is the stronger long-term option, if available.

---

## 3. Architecture

```text
┌──────────────────────────────┐
│ Android companion app        │
│ Kotlin + Compose             │
│ - SMS receiver               │
│ - allowlist filter           │
│ - local encrypted queue      │
│ - device token               │
└──────────────┬───────────────┘
               │ HTTPS, authenticated
               v
┌──────────────────────────────┐
│ FastAPI backend              │
│ - invoice API                │
│ - SMS ingest API             │
│ - parser + matching engine   │
│ - auto-approval transaction  │
│ - admin web UI (Jinja/HTMX)  │
│ - audit log + notifications  │
└──────────────┬───────────────┘
               │
               v
        MySQL 8 database
               │
               v
        Background worker
        (receipts, notifications, reminders, reconciliation alerts)
```

Use a **modular monolith**. No microservices, no message broker for the first version.

### Stack

| Layer | Choice |
|---|---|
| Backend | Python 3.12+, FastAPI |
| Database | MySQL 8+, `utf8mb4` |
| ORM / migrations | SQLAlchemy 2.0 + Alembic |
| Validation / settings | Pydantic v2 + pydantic-settings |
| Admin/public UI | Jinja2 + HTMX + custom CSS |
| Android app | Kotlin + Jetpack Compose + WorkManager + HttpURLConnection |
| Auth | Argon2, server-side admin sessions, optional TOTP MFA + recovery codes |
| Background work | WorkManager on the phone; MySQL-backed outbox planned for the server |
| Tests | pytest + httpx; JUnit for Android (browser E2E planned) |
| Local environment | Direct MySQL install (no Docker) |
| CI | GitHub Actions: lint, type-check, tests, migration check, secret scan |

### Android app responsibilities

- Request SMS permission explicitly and explain why.
- Receive SMS only from allowlisted wallet sender IDs.
- Filter on-device; **never upload unrelated personal SMS**.
- Forward the raw allowlisted message and metadata to the backend over HTTPS.
- Keep local parsing out of the app so the server remains the only approver.
- Queue messages locally when offline and retry with exponential backoff.
- Store the device token in app-private storage (Android Keystore encryption planned).
- Show connection status, queue size, and last successful sync.
- Support an auto-upload pause switch.

The implementation lives in [`android/`](../android/).

The backend re-parses the message. It does not trust client-supplied transaction IDs or amounts.

### Android distribution

- A personal, sideloaded APK is the practical route.
- Google Play restricts SMS permissions to narrow eligible use cases; Play Store distribution may not be approved.
- iOS does not allow third-party apps to read SMS. If the owner uses an iPhone, a dedicated Android phone or a different integration is required.
- Prefer a dedicated Android phone for this app rather than a phone full of unrelated apps.
- Some Android manufacturers aggressively kill background apps; document battery-optimization settings.

---

## 4. Data model

All amounts are integer **poisha** (`BIGINT`), currency `BDT`. Never floating point.

- `admin_users` — email, password hash, MFA secret, active flag.
- `admin_sessions` — hashed session token, CSRF token, expiry, IP/user agent, revoked flag.
- `devices` — device name, platform, public device ID, token hash, status, last seen, registered by.
- `device_pairing_codes` — one-time, 10-minute codes for pairing the Android app; the QR carries a code that is exchanged for the device token, which is never embedded in the QR.
- `clients` — optional reusable client details (planned).
- `invoices` — invoice number, public token, client details, description, amount, currency, issue/due dates, status, notes.
- `payment_accounts` — wallet provider, label, account number, account holder, account type, instructions, optional QR image, active flag, sort order.
- `payment_submissions` — invoice, chosen account, sender number, customer-supplied transaction ID, claimed amount, submitted time, status.
- `sms_events` — device, provider, sender ID, message hash, parsed transaction ID, parsed amount, parsed sender number, received time, parse status, matched invoice, match result. Raw message is not stored.
- `payment_matches` — link between `sms_event` and `payment_submission`, match score/reason, auto-approved flag, reviewer (currently represented by the SMS event link plus the submission review fields).
- `ledger_entries` — append-only charge/reversal/adjustment entries.
- `receipts` — receipt number, invoice, issued time, delivery status (planned).
- `audit_logs` — actor, action, target, detail, IP, timestamp.
- `app_settings` — runtime switches such as the auto-approval kill switch.
- `outbox_jobs` — notifications, receipts, reminders, retries (planned).

### Invoice state machine

```text
DRAFT -> SENT -> AWAITING_PAYMENT -> PAYMENT_SUBMITTED -> PAID
                       |                    |
                       |                    +-> PENDING_REVIEW
                       |                    +-> AWAITING_PAYMENT (rejected/expired)
                       +-> OVERDUE
                       +-> CANCELLED
```

Rules:

- A customer submission moves the invoice to `PAYMENT_SUBMITTED`.
- A valid exact SMS match can move it to `PAID` automatically.
- A partial/ambiguous match moves it to `PENDING_REVIEW`.
- Only an authenticated owner can manually approve a review item.
- Approval is transactional: validate, write ledger, update invoice, create receipt/outbox job, and audit log in one transaction.
- A transaction ID is unique per wallet account. Duplicate use is rejected and flagged.
- Rejected/duplicate submissions are retained, not deleted.

---

## 5. SMS parsing and matching rules

### Parser

Each wallet gets a versioned parser with tests built from redacted real SMS samples:

- bKash
- Nagad
- Rocket
- Upay
- additional wallets later

The parser must:

- recognize only **incoming credit** messages, not outgoing payments or balance alerts;
- extract transaction ID, amount, sender number (if present), and message timestamp;
- support `Tk`, `BDT`, commas, decimals, and common wording variations;
- normalize transaction IDs (trim spaces, uppercase);
- reject messages containing OTPs or unrelated content;
- record a parse failure instead of guessing.

### Matching

The matcher runs when either a customer submission or an SMS event arrives:

1. Normalize the customer transaction ID and the SMS transaction ID.
2. Require exact transaction ID equality.
3. Require exact amount equality in poisha.
4. Require BDT.
5. Compare sender number when available.
6. Check uniqueness of the transaction ID.
7. Check the invoice is in an allowed state.
8. Check the SMS is within the configured freshness window.
9. Auto-approve only if every required check passes; otherwise flag for review.

If the SMS arrives first, it is stored as unmatched and matched later when the customer submits the transaction ID. If the customer submits first, the invoice stays pending until the SMS arrives.

### Fraud and failure cases

- Fake or forwarded SMS → pending; daily reconciliation catches discrepancies.
- Duplicate transaction ID → blocked and flagged.
- Amount mismatch → pending.
- Multiple invoices with the same amount → require transaction ID; never guess.
- Outgoing transfer SMS → ignored.
- Delayed SMS → stays pending until it arrives or the owner reviews.
- Unknown sender ID/template → stored as unrecognized, not auto-approved.
- Device offline → local queue; no approval until backend receives it.

---

## 6. Security and privacy

- SMS permission is requested on the owner’s device with a clear explanation.
- Only allowlisted wallet sender IDs are forwarded; all other SMS stays on the phone.
- No OTP, PIN, banking-app automation, or statement scraping.
- Device registration uses a one-time code; device tokens are stored hashed in MySQL and in Android Keystore.
- TLS only; certificate pinning is optional but recommended.
- Message hashes and unique constraints prevent replay/duplicate processing.
- Raw SMS retention is short and encrypted; parsed fields are the long-term record. Do not log full messages.
- Admin access: HTTP-only server-side sessions, CSRF tokens on every admin form, login rate limiting, 12-hour session expiry, and optional TOTP MFA with one-time recovery codes (`/admin/security`).
- Public invoice links use random tokens, not sequential IDs.
- Wallet account numbers are personal data: mask in logs, never commit real values.
- Auto-approval kill switch (database-backed, audited) and per-device pause.
- Daily reconciliation report: compare auto-approved invoices with the wallet statement; alert on mismatches.
- Audit every approval, rejection, cancellation, device change, and parser change.
- Backups are encrypted and restore-tested.

### Terms and compliance

Using a personal bKash/Nagad/Rocket/Upay account to receive business payments may violate the provider’s terms. Confirm with the provider before going live; a merchant account is safer. This plan does not replace provider terms, tax rules, or local legal advice.

---

## 7. Delivery workflow

- `main` is deployable; use short-lived branches and pull requests.
- Commit and push each meaningful step to `origin` so GitHub is the backup.
- No real SMS, wallet numbers, customer data, or device tokens in Git.
- Tests use redacted fixtures and generated transaction IDs.
- Keep decisions in [DECISIONS.md](DECISIONS.md) and update this plan when scope changes.
- Make the GitHub repository private before adding application code. It is currently public.
- Test with simulated SMS and test invoices before enabling auto-approval for real money.

---

## 8. Phased roadmap

### Phase 0 — Inputs and guardrails

- Android 14 confirmed; build for Android 11+.
- Personal wallet accounts confirmed.
- No auto-approval amount limit confirmed.
- Customer wallet-selection flow confirmed.
- Collect 2–3 **redacted** SMS samples per wallet (bKash, Nagad, Rocket, Upay), including sender ID and full message. bKash and Nagad collected; Rocket and Upay pending.
- Decide the SMS freshness window.
- Make repository private later; no sensitive data in Git until then.
- **Exit:** parser fixtures and matching rules agreed; no real money involved.

### Phase 1 — Backend foundation

- [x] Scaffold FastAPI, SQLAlchemy, Alembic, settings, health check, CI.
- [x] Initial schema migration written (apply it to MySQL once credentials exist).
- [x] Admin bootstrap, login, server-side sessions, CSRF, and optional TOTP MFA with recovery codes.
- [x] Base admin layout and dashboard shell.
- **Exit:** backend runs locally; admin login works; CI green.

### Phase 2 — Invoices and public payment page

- [x] Client and invoice creation (CLI and admin form).
- [x] BDT amounts in poisha, invoice numbering, due dates.
- [x] Public invoice page with an unguessable token.
- [x] Payment-account configuration (bKash, Nagad, Rocket, Upay, other) via CLI and the admin Wallets page (add, edit, pause).
- [x] Customer payment submission form (sender number, transaction ID).
- **Exit:** met.

### Phase 3 — Android SMS ingestion

- [x] Kotlin app scaffold, device token setup, app-private token storage.
- [x] SMS permission flow and allowlist filtering.
- [x] Durable offline queue, WorkManager retry, and inbox backfill.
- [x] Backend SMS ingest endpoint with authentication and duplicate protection.
- [x] bKash and Nagad parser v1 built from redacted real messages; Rocket and Upay samples pending.
- [x] Phone configured with a registered device token, SMS permission, and auto-upload.
- [ ] Verify forwarding on a physical phone with a real test SMS.
- **Exit:** not met until a real test SMS reaches the backend and unrelated SMS is ignored.

### Phase 4 — Matching and automatic approval

- [x] Matching engine with exact transaction ID + amount + sender checks.
- [~] Transactional auto-approval and ledger entry; receipts and notifications pending.
- [x] Review status for ambiguous/failed matches, with an owner review UI.
- [x] Duplicate, replay, and mismatch tests.
- [x] Admin views: invoices, invoice detail, SMS events, review queue, audit log, kill switch.
- **Exit:** simulated end-to-end invoice → SMS → auto-approved flow verified over HTTP; receipt delivery pending.

### Phase 5 — Hardening and live pilot

- [~] Threat-model review, rate limits, backups/restore drill, monitoring, alerts. (Rate limit on the payment form, a backup script, and email alerts exist; restore drill and monitoring do not.)
- [~] Daily reconciliation report. (Basic `/admin/reconciliation` page exists; wallet-statement comparison is still manual.)
- [x] Auto-approval kill switch (`AUTO_APPROVE` default plus an audited database override) and opt-in wallet balance delta verification (`BALANCE_VERIFY` / dashboard toggle).
- [x] Scoped API keys and a server-to-server API for invoices and device provisioning.
- [x] Companion app home screen with today's summary, SMS evidence, unmatched SMS alerts, invoice filtering/detail, and manual/offline decisions.
- [ ] Small live pilot with one client and a low amount.
- **Exit:** live checklist signed off; rollback documented.

### Phase 6 — Optional provider integration

- If merchant/aggregator access becomes available, add a hosted checkout + signed webhook adapter as a stronger confirmation source.
- Keep SMS matching as a fallback, not the only long-term mechanism.

---

## 9. Open decisions

| # | Decision | Notes |
|---|---|---|
| 1 | SMS samples | Partial | bKash and Nagad real formats covered with fake fixtures. Rocket and Upay samples still needed. |
| 2 | Freshness window | How old can an SMS be and still auto-approve? Proposed: 24 hours. |
| 3 | Raw SMS retention | Delete after parsing, or keep encrypted for a short dispute window? Proposed: parsed fields only, plus a message hash. |
| 4 | Notifications | Email, Telegram, or both? |
| 5 | App distribution | Personal sideloaded APK, or attempt Play Store? Proposed: sideloaded APK. |
| 6 | Repository visibility | Owner will make it private later; no sensitive data in Git until then. |
| 7 | Name | Confirm rights to “AmarPay” or rename. |

---

## 10. Immediate next steps

1. Add the owner's real wallet accounts through `.venv/bin/python -m app.cli add-account …` (locally, never in chat).
2. Create one small invoice in `/admin/invoices/new` and make a small self-payment to verify real SMS forwarding, matching, and approval.
3. Collect Rocket and Upay samples, then add parser fixtures and tests.
4. Run a backup restore drill and add monitoring for the Passenger app.
5. Connect the main website to the API and test one live order end to end.
6. Make the GitHub repository private before adding real account details.
