# AmarPay (working title)

Personal payment automation system. **Status: backend, owner admin dashboard, MySQL, and the Android companion app are configured and verified. The app is installed on the owner's Android 14 phone. Real bKash and Nagad SMS formats are covered; Rocket and Upay samples are still pending.**

> **Naming note:** “AmarPay” is also the name of an existing payment service. This is a working title only until naming rights are confirmed. This project must not imply affiliation with, or impersonate, any existing provider.

## Purpose

Build a personal invoice and payment-tracking system for **Bangladesh / BDT**, starting with one-time client invoices and mobile-banking wallets (bKash, Nagad, Rocket, Upay, and configurable additions).

The first version uses an **Android companion app** to read wallet transaction SMS on the owner's phone and send allowlisted messages to the backend. The backend matches the SMS transaction ID and amount against the invoice and the customer-submitted transaction ID:

- create and share one-time invoices;
- show active wallet payment instructions to the client;
- let the client submit a sender number and transaction ID;
- parse incoming wallet SMS on the backend;
- auto-approve only on an exact transaction ID + amount match;
- send ambiguous or mismatched payments to a review queue;
- issue receipts, notify the owner, and keep an audit trail.

A licensed merchant/aggregator API with signed webhooks can be added later as a stronger confirmation source. This project is **not** a card processor, bank, wallet operator, or money-transfer business, and it does not automate banking apps, OTPs, PINs, or statements.

## Hard boundaries

- Never store card numbers, CVV/CVC, full magnetic-stripe data, wallet PINs, OTPs, or provider private keys in this repository.
- Never commit `.env` files, real customer data, wallet account details, SMS samples, or production credentials.
- The Android app forwards only allowlisted wallet transaction SMS; unrelated personal messages must never leave the phone.
- Use test data until the live-readiness checklist is complete; use provider sandbox mode when an API provider is added.
- Automated refunds and payouts stay disabled or require manual approval until explicitly designed, reviewed, and tested.
- The repository is currently public. Treat everything committed as permanently visible; recommend making it private before adding application/infrastructure details.

## Current backend slice

Implemented:

- One-time BDT invoices with unguessable public links.
- Wallet selection page (bKash, Nagad, Rocket, Upay, configurable accounts).
- Payment instructions and customer TrxID submission.
- Device-token-authenticated SMS ingestion endpoint.
- Parser for incoming wallet messages and exact-match auto-approval.
- Duplicate SMS and transaction-ID protection.
- Append-only ledger entry for an approved payment.
- Local CLI for demo data, devices, wallets, and invoices.
- Owner admin app with session login, optional TOTP MFA with recovery codes (`/admin/security`), dashboard, invoice creation, invoice list/detail, wallet management (including last observed balance), manual review, SMS evidence, audit log, persisted auto-approval kill switch, and opt-in wallet balance delta verification.
- Manual payment recording and printable customer receipts.
- Scoped API keys and a server-to-server HTTP API for creating invoices, reading status, and provisioning devices.
- Daily reconciliation report (`/admin/reconciliation`), paginated admin lists, and rate limiting on the public payment form.
- Security headers, SMTP email alerts for payments that need review, and a MySQL/SQLite backup script.
- Tests for parsing, invoice flow, exact matching, mismatches, duplicates, admin auth, review decisions, manual payments, receipts, API keys, and the kill switch.

### Owner admin

Create the first login once (the password is prompted and never stored in shell history):

```bash
.venv/bin/python -m app.cli create-admin --email you@example.com --name "Your name"
.venv/bin/uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000/admin>. The dashboard shows outstanding and collected amounts, the review queue, recent invoices, phone status, and the automatic-approval switch.

- Sessions are server-side, HTTP-only, and last 12 hours; five failed logins lock an email/IP pair for 15 minutes.
- Every approval, rejection, cancellation, sign-in, and switch change is written to the audit log.
- Manual approval is the only way to clear a review item. The phone can send that approval, and the audit log records which device did it.
- Turning auto-approval off keeps exact matches in the review queue instead of paying them automatically.

Optional TOTP two-factor authentication (with one-time recovery codes) can be enabled from `/admin/security`; keep the admin behind HTTPS and a private network before real use.

Change the admin password at any time; this also revokes existing sessions:

```bash
.venv/bin/python -m app.cli set-admin-password --email you@example.com
```

### API integration

AmarPay can live on its own domain and serve your main website:

- Create a scoped key at `/admin/api-keys/new`. It is shown once.
- The website calls `POST /api/v1/invoices` from its server and shows the returned `pay_url`.
- It polls `GET /api/v1/invoices/{external_id}` until the status is `paid`.
- It provisions phones with `POST /api/v1/devices`, which returns a one-time `amarpay://pair` QR payload (and the token once for manual setup). The app exchanges the code for its own device token via `POST /api/v1/pair`.

The phone never receives the API key. Its device token can upload SMS, read the
owner's invoices, and record an approve or reject decision. See
[docs/API.md](docs/API.md) for the endpoints, scopes, and framework examples.

## Android companion app

Implemented in [`android/`](android/):

- Kotlin + Jetpack Compose UI. The home screen shows outstanding totals, today's collected amount, review cards with SMS verification evidence, unmatched wallet SMS alerts, and filterable/paginated invoices with detail and manual offline payment support; connection, SMS access, and the upload queue live behind the gear icon.
- Approve or reject a queued payment from the phone, with a confirmation step and an audited `device:<name>` actor.
- QR pairing: `/admin/devices` renders a single-use code that expires in 10 minutes. The app can scan it, paste the pairing link, or open an `amarpay://pair` deep link, and always asks for confirmation showing the server host before connecting. Re-pairing issues a new code without invalidating the current phone until the new code is exchanged. Manual server URL + device token entry is still available under **Manual setup**.
- Optional phone PIN/pattern/password/biometric confirmation before approving, rejecting, recording, or cancelling a payment.
- Server-backed 15-minute payment windows: the app shows remaining time, can cancel an unpaid invoice, and displays the customer redirect target. Submitted payments are never auto-cancelled.
- Payment/review notifications open the relevant invoice directly; pull-to-refresh, last-loaded timestamps, and an encrypted offline cache keep the dashboard usable on poor connections.
- Periodic WorkManager watchdog retries stuck uploads, warns when the queue is delayed, and checks server reachability after reboot/background kills.
- Bangla (default) and English UI with an in-app language switch.
- Runtime SMS and notification permission flows for Android 11+ (`minSdk 30`), with separate onboarding cards and app-specific battery optimization shortcut.
- Allowlisted sender filtering on the phone (`bkash, nagad, rocket, upay` by default, editable).
- Durable encrypted on-device queue with atomic backup/recovery, eviction warnings, oldest-item age, and binding to the paired server so a re-pair cannot upload old SMS to another server. Unrelated SMS is never queued or uploaded.
- Server-side invoice search and status filters with correct pagination; WorkManager upload with network constraint and exponential retry.
- Device-token authentication against `POST /api/v1/sms/events`.
- Optional inbox backfill for payments received before setup.
- Auto-upload pause switch, disconnect/reset action, and a "Test connection" action.

The phone forwards the raw message; the backend parses it and makes the automatic decision.
The app can also approve a payment by hand, but only through the server API and only
after a confirmation dialog, so every decision is recorded in the audit log.

### Verified so far

- Backend test suite passes (131 tests, SQLite); Ruff, mypy, and the CI migration check pass.
- MySQL 8/9 schema migrated, admin login tested over HTTP, and the live server runs on `http://127.0.0.1:8000` from `.env` credentials.
- Live HTTP smoke test: invoice → customer submission → authenticated SMS event → invoice `paid` with a ledger entry.
- Admin UI smoke test: login, dashboard, invoice creation, invoice filters/detail, review queue, SMS list, and audit page render with real template data.
- Android JVM unit tests, `assembleDebug`, and `lintDebug` pass in CI and locally; the debug APK builds.
- Emulator end-to-end test on Android 37: a simulated `bKash` SMS was queued by the app, uploaded over `adb reverse`, matched by the backend, and the invoice was auto-approved.
- Physical Xiaomi/Android 14 phone has the app installed with a server URL, a registered device token, SMS permission, and auto-upload enabled; `adb reverse` forwards it to the local server.

Build and install:

```bash
cd android
export JAVA_HOME="$HOME/Downloads/android-studio-rabbit3-linux (1)/android-studio/jbr"
export ANDROID_HOME="$HOME/Android/Sdk"
./gradlew :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

The debug APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`. Full setup, including `adb reverse` for a USB-connected phone and release signing, is in [docs/SETUP.md](docs/SETUP.md).

## Current limitations

- The reconciliation report is a first pass; the wallet statement still has to be checked by hand.
- Email alerts are best-effort and are not retried if delivery fails.
- Real SMS fixtures exist for bKash (received/fee/balance wording) and Nagad (labelled Amount/Sender/Ref/TxnID format); Rocket and Upay samples are still needed.
- The app allows cleartext HTTP for local testing over `adb reverse`. Use HTTPS before forwarding real SMS away from this machine.
- The device token, queue, and offline cache are encrypted with an Android Keystore key, and sensitive actions can require the device lock credential, but the phone itself is still the weakest link. Keep it dedicated and screen-locked.
- SMS approval is a signal, not proof. Keep daily wallet reconciliation.

## Local development

Full requirements are in [docs/SETUP.md](docs/SETUP.md). After creating the MySQL database:

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env
# edit .env with your local MySQL URL
.venv/bin/alembic upgrade head
.venv/bin/python -m app.cli seed-demo
.venv/bin/python -m app.cli create-admin --email you@example.com --name "Your name"
.venv/bin/uvicorn app.main:app --reload
```

Run the backend checks:

```bash
.venv/bin/python -m pytest -q
```

The app also runs against SQLite for local tests (`DATABASE_URL=sqlite:///./amarpay.db`), which is how the test suite and HTTP smoke test run.

No Docker, Redis, or Node.js is required.

## Deployment

The service is meant to live at <https://pay.poricroma.store> on cPanel.
cPanel runs Python through Passenger (WSGI), so `passenger_wsgi.py` wraps the
FastAPI app with `a2wsgi`. See [docs/DEPLOY_CPANEL.md](docs/DEPLOY_CPANEL.md)
for the subdomain, MySQL, dependency, migration, and phone steps.

Publishing is automated:

- **GitHub Actions** (`Actions → Publish → Run workflow`, or a push to `main`) runs the tests and then `scripts/deploy.sh` over SSH.
- **cPanel Git Version Control** can run the same script from `.cpanel.yml` with its **Deploy HEAD Commit** button.

## Documents

- [Roadmap and architecture plan](docs/PLAN.md) — draft for discussion; open decisions are listed there.
- [Decision log](docs/DECISIONS.md) — confirmed and pending project decisions.
- [Local setup](docs/SETUP.md) — required tools, MySQL setup, and Android Studio notes.
- [cPanel deployment](docs/DEPLOY_CPANEL.md) — Passenger entry point, MySQL, migrations, and phone configuration.
- [HTTP API](docs/API.md) — API keys, invoices, status polling, device provisioning, and integration examples.

## Collaboration workflow

- `main` is the deployable branch. Work happens on short-lived feature branches and is merged through a pull request.
- Every meaningful change is committed locally and pushed to `origin` (`git@github.com:mahmudul2o/AmarPay.git`).
- CI must run linting, type-checking, tests, and secret scanning before merge once the scaffold exists.
- Only `.env.example` is committed. Real values stay in a local `.env` or the deployment platform's secret manager.
- Never commit real customer, payment, or provider sandbox data. Use generated test fixtures.

## Safety and compliance

Payment services are regulated, and obligations depend on the country, payment methods, and business model. Before accepting real money, confirm requirements with the payment provider and, where needed, a qualified local legal/compliance professional. Operating a gateway for other merchants (onboarding, settlement, holding funds) requires licensing and a formal compliance program; that is outside the initial scope of this personal project.
