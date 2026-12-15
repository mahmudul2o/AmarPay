# AmarPay (working title)

Personal payment automation system. **Status: planning — no application code yet.**

> **Naming note:** “AmarPay” is also the name of an existing payment service. This is a working title only until naming rights are confirmed. This project must not imply affiliation with, or impersonate, any existing provider.

## Purpose

Build a personal, automated layer around a **licensed payment service provider (PSP)** to:

- create payment requests or invoices and send checkout links;
- confirm payments from signed provider webhooks (never from the browser redirect alone);
- issue receipts and notify the owner;
- reconcile charges, fees, refunds, and payouts against provider reports;
- give the owner a small, secure admin dashboard.

The licensed PSP handles sensitive payment data and moves the funds. This project is **not** a card processor, bank, or money-transfer business.

## Hard boundaries

- Never store card numbers, CVV/CVC, full magnetic-stripe data, or provider private keys in this repository.
- Never commit `.env` files, real customer data, or production credentials.
- Use provider test/sandbox mode until the live-readiness checklist is complete.
- Automated refunds and payouts stay disabled or require manual approval until explicitly designed, reviewed, and tested.
- The repository is currently public. Treat everything committed as permanently visible; recommend making it private before adding application/infrastructure details.

## Documents

- [Roadmap and architecture plan](docs/PLAN.md) — draft for discussion; open decisions are listed there.
- [Decision log](docs/DECISIONS.md) — confirmed and pending project decisions.

## Collaboration workflow

- `main` is the deployable branch. Work happens on short-lived feature branches and is merged through a pull request.
- Every meaningful change is committed locally and pushed to `origin` (`git@github.com:mahmudul2o/AmarPay.git`).
- CI must run linting, type-checking, tests, and secret scanning before merge once the stack is chosen.
- Only `.env.example` is committed. Real values stay in a local `.env` or the deployment platform's secret manager.
- Never commit real customer, payment, or provider sandbox data. Use generated test fixtures.

## Safety and compliance

Payment services are regulated, and obligations depend on the country, payment methods, and business model. Before accepting real money, confirm requirements with the payment provider and, where needed, a qualified local legal/compliance professional. Operating a gateway for other merchants (onboarding, settlement, holding funds) requires licensing and a formal compliance program; that is outside the initial scope of this personal project.
