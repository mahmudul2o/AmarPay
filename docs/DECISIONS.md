# Decision Log

Record confirmed choices here so the local project and GitHub stay in sync.

| Date | Decision | Status | Notes |
|---|---|---|---|
| 2026-12-15 | Business model | Confirmed | Personal payment automation for the owner's own payments through a licensed payment service provider (PSP). Not a gateway for third-party merchants. |
| 2026-12-15 | Fund handling | Confirmed | The licensed PSP collects and settles funds. This project does not hold customer funds or store raw card data. |
| 2026-12-15 | Country / currency / payment methods | Open | Needed before choosing a provider. |
| 2026-12-15 | Payment provider | Open | Must support the target country, a sandbox, signed webhooks, refunds, and settlement reports. |
| 2026-12-15 | Application stack | Open | Default recommendation: TypeScript + Next.js + PostgreSQL. |
| 2026-12-15 | Repository visibility | Open | Repository is currently public. Private is recommended for a payment application. |
| 2026-12-15 | Product name | Open | Confirm rights to use “AmarPay”; otherwise rename before public launch. |
