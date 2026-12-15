# Decision Log

Record confirmed choices here so the local project and GitHub stay in sync.

| Date | Decision | Status | Notes |
|---|---|---|---|
| 2026-12-15 | Business model | Confirmed | Personal payment automation for the owner's own payments. Not a gateway for third-party merchants. |
| 2026-12-15 | Fund handling | Confirmed | The owner's wallet account receives the money. The application does not hold funds or store card data. |
| 2026-12-15 | Country / currency | Confirmed | Bangladesh / BDT. |
| 2026-12-15 | Payment methods | Confirmed | Mobile banking wallets used in Bangladesh. Start with bKash, Nagad, Rocket, and Upay; keep the list configurable. |
| 2026-12-15 | Product type | Confirmed | One-time client invoices. |
| 2026-12-15 | Confirmation method | Confirmed | Automatic approval from transaction SMS read by the owner's Android companion app, with exact-match guardrails. |
| 2026-12-15 | Application stack | Confirmed | Python 3.12+, FastAPI, MySQL 8+, SQLAlchemy 2.0, Alembic. |
| 2026-12-15 | Companion app | Proposed | Android (Kotlin + Jetpack Compose). iOS cannot read SMS, so Android is required. |
| 2026-12-15 | UI approach | Proposed | Server-rendered Jinja2 + HTMX + Tailwind CSS for the admin and public invoice pages. |
| 2026-12-15 | Auto-approval rule | Proposed | Customer-submitted transaction ID + SMS transaction ID + exact amount must match; otherwise pending/review. |
| 2026-12-15 | Android device | Open | Confirm model and Android version. |
| 2026-12-15 | SMS samples | Open | Need redacted bKash, Nagad, Rocket, and Upay transaction messages to build parsers. |
| 2026-12-15 | Wallet account type | Open | Personal, merchant, or a mix? This affects provider terms and risk. |
| 2026-12-15 | Auto-approval limit | Open | All exact matches, or review above a configurable amount? |
| 2026-12-15 | Raw SMS retention | Open | Delete after parsing, or keep encrypted for a short dispute window? |
| 2026-12-15 | Notifications | Open | Email, Telegram, or both. |
| 2026-12-15 | App distribution | Open | Personal sideloaded APK or Play Store (SMS permission restrictions may prevent approval). |
| 2026-12-15 | Repository visibility | Open | Repository is currently public. Private is recommended for a payment application. |
| 2026-12-15 | Product name | Open | Confirm rights to use “AmarPay”; otherwise rename before public launch. |
