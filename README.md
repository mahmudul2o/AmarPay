# AmarPay (working title)

Personal payment automation system. **Status: backend and Android companion app verified end-to-end on an emulator; physical-phone installation and real SMS fixtures are still pending.**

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
- Tests for parsing, invoice flow, exact matching, mismatches, and duplicates.

## Android companion app

Implemented in [`android/`](android/):

- Kotlin + Jetpack Compose UI with connection status, queue count, and last server result.
- Runtime SMS permission flow for Android 11+ (`minSdk 30`).
- Allowlisted sender filtering on the phone (`bkash, nagad, rocket, upay` by default, editable).
- Durable on-device queue; unrelated SMS is never queued or uploaded.
- WorkManager upload with network constraint and exponential retry.
- Device-token authentication against `POST /api/v1/sms/events`.
- Optional inbox backfill for payments received before setup.
- Auto-upload pause switch and a "Test connection" action.

The phone does **not** mark invoices paid. It forwards the raw message; the backend parses it and makes the approval decision.

### Verified so far

- Backend test suite and Ruff checks pass.
- Live HTTP smoke test: invoice → customer submission → authenticated SMS event → invoice `paid` with a ledger entry.
- Android unit tests (4) and `lintDebug` pass; the debug APK builds.
- Emulator end-to-end test on Android 37: a simulated `bKash` SMS was queued by the app, uploaded over `adb reverse`, matched by the backend, and the invoice was auto-approved.
- Physical Xiaomi/Android 14 phone detected over ADB; installation is waiting on the phone's “Install via USB” developer setting.

Build and install:

```bash
cd android
export JAVA_HOME="$HOME/Downloads/android-studio-rabbit3-linux (1)/android-studio/jbr"
export ANDROID_HOME="$HOME/Android/Sdk"
./gradlew :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

The debug APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`. Full setup, including `adb reverse` for a USB-connected phone, is in [docs/SETUP.md](docs/SETUP.md).

## Current limitations

- No admin login/dashboard yet; invoices and devices are managed with the CLI.
- No receipts, notifications, or daily reconciliation yet.
- Real SMS parser fixtures are still needed; the current parser passes synthetic bKash/Nagad/Rocket/Upay-style messages.
- The app allows cleartext HTTP for local testing. Use HTTPS before forwarding real SMS.
- The device token is stored in app-private storage; Android Keystore encryption is a hardening item.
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
.venv/bin/uvicorn app.main:app --reload
```

Run the backend checks:

```bash
.venv/bin/python -m pytest -q
```

The app also runs against SQLite for local tests (`DATABASE_URL=sqlite:///./amarpay.db`), which is how the test suite and HTTP smoke test run.

No Docker, Redis, or Node.js is required.

## Documents

- [Roadmap and architecture plan](docs/PLAN.md) — draft for discussion; open decisions are listed there.
- [Decision log](docs/DECISIONS.md) — confirmed and pending project decisions.
- [Local setup](docs/SETUP.md) — required tools, MySQL setup, and Android Studio notes.

## Collaboration workflow

- `main` is the deployable branch. Work happens on short-lived feature branches and is merged through a pull request.
- Every meaningful change is committed locally and pushed to `origin` (`git@github.com:mahmudul2o/AmarPay.git`).
- CI must run linting, type-checking, tests, and secret scanning before merge once the scaffold exists.
- Only `.env.example` is committed. Real values stay in a local `.env` or the deployment platform's secret manager.
- Never commit real customer, payment, or provider sandbox data. Use generated test fixtures.

## Safety and compliance

Payment services are regulated, and obligations depend on the country, payment methods, and business model. Before accepting real money, confirm requirements with the payment provider and, where needed, a qualified local legal/compliance professional. Operating a gateway for other merchants (onboarding, settlement, holding funds) requires licensing and a formal compliance program; that is outside the initial scope of this personal project.
