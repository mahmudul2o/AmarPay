# Decision Log

Record confirmed choices here so the local project and GitHub stay in sync.

| Date | Decision | Status | Notes |
|---|---|---|---|
| 2026-12-15 | Business model | Confirmed | Personal payment automation for the owner's own payments. Not a gateway for third-party merchants. |
| 2026-12-15 | Fund handling | Confirmed | The owner's wallet/merchant account receives the money. The application does not hold funds or store card data. |
| 2026-12-15 | Country / currency | Confirmed | Bangladesh / BDT. |
| 2026-12-15 | Payment methods | Confirmed | Mobile banking wallets used in Bangladesh. Start with bKash, Nagad, Rocket, and Upay; keep the list configurable. |
| 2026-12-15 | Product type | Confirmed | One-time client invoices. |
| 2026-12-15 | Application stack | Confirmed | Python 3.12+, FastAPI, MySQL 8+, SQLAlchemy 2.0, Alembic. |
| 2026-12-15 | UI approach | Proposed | Server-rendered Jinja2 + HTMX + Tailwind CSS; no separate SPA for the MVP. |
| 2026-12-15 | Collection model | Open | Model A: manual wallet transfer + owner verification (works with personal accounts). Model B: licensed merchant/aggregator API with webhooks (true automation). |
| 2026-12-15 | Wallet account type | Open | Personal, merchant, or a mix? This determines whether Model A or Model B is possible. |
| 2026-12-15 | Payment provider | Open | Only needed for Model B; confirm current merchant terms, fees, API, and webhook support. |
| 2026-12-15 | Notifications | Open | Email, Telegram, or both. |
| 2026-12-15 | Repository visibility | Open | Repository is currently public. Private is recommended for a payment application. |
| 2026-12-15 | Product name | Open | Confirm rights to use “AmarPay”; otherwise rename before public launch. |
