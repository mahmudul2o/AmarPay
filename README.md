# AmarPay (working title)

Personal payment automation system. **Status: planning — no application code yet.**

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

## Documents

- [Roadmap and architecture plan](docs/PLAN.md) — draft for discussion; open decisions are listed there.
- [Decision log](docs/DECISIONS.md) — confirmed and pending project decisions.

## Collaboration workflow

- `main` is the deployable branch. Work happens on short-lived feature branches and is merged through a pull request.
- Every meaningful change is committed locally and pushed to `origin` (`git@github.com:mahmudul2o/AmarPay.git`).
- CI must run linting, type-checking, tests, and secret scanning before merge once the scaffold exists.
- Only `.env.example` is committed. Real values stay in a local `.env` or the deployment platform's secret manager.
- Never commit real customer, payment, or provider sandbox data. Use generated test fixtures.

## Safety and compliance

Payment services are regulated, and obligations depend on the country, payment methods, and business model. Before accepting real money, confirm requirements with the payment provider and, where needed, a qualified local legal/compliance professional. Operating a gateway for other merchants (onboarding, settlement, holding funds) requires licensing and a formal compliance program; that is outside the initial scope of this personal project.
