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
| 2026-12-15 | Companion app | Confirmed | Android (Kotlin + Jetpack Compose), minSdk 30 (Android 11+), target Android 14+ compatibility. iOS cannot read SMS. |
| 2026-12-15 | Customer flow | Confirmed | Customer chooses wallet, sees payment instructions, pays, then submits the transaction ID. |
| 2026-12-15 | UI approach | Confirmed | Server-rendered Jinja2 + custom CSS for the admin and public invoice pages (Tailwind was dropped to avoid Node.js). |
| 2026-12-15 | Auto-approval rule | Confirmed | Customer-submitted transaction ID + SMS transaction ID + exact amount must match; otherwise pending/review. |
| 2026-12-15 | Wallet account type | Confirmed | Personal bKash/Nagad/Rocket/Upay accounts. Provider terms still need review before live use. |
| 2026-12-15 | Auto-approval limit | Confirmed | No amount limit: every exact match can auto-approve. Keep a kill switch and daily reconciliation. |
| 2026-12-15 | Android device | Confirmed | Android 14 now; app targets Android 11+ so it can move to another phone later. |
| 2026-12-15 | SMS samples | Partial | bKash and Nagad real formats covered with fake fixtures. Rocket and Upay messages still needed. |
| 2026-12-15 | Raw SMS retention | Open | Delete after parsing, or keep encrypted for a short dispute window? |
| 2026-12-15 | Notifications | Partial | Email over SMTP is implemented (`ADMIN_EMAIL` enables it); Telegram is still open. |
| 2026-12-15 | App distribution | Open | Personal sideloaded APK or Play Store (SMS permission restrictions may prevent approval). |
| 2026-12-15 | Repository visibility | Deferred | Owner will make it private later. Until then, no secrets, real wallet numbers, SMS samples, or customer data in Git. |
| 2026-12-16 | Android networking | Confirmed | Built-in `HttpURLConnection` + `org.json`; no OkHttp/Retrofit dependency for a single endpoint. |
| 2026-12-16 | Android storage | Confirmed | SharedPreferences for configuration and a JSON file queue in app-private storage, both encrypted with an Android Keystore AES-GCM key. |
| 2026-12-16 | Android toolchain | Confirmed | AGP 9.5.3, Gradle 9.6.0, Kotlin 2.2.10, compile SDK 37, minSdk 30. |
| 2026-12-16 | Local HTTP during setup | Temporary | Cleartext HTTP is allowed for LAN / `adb reverse` testing. Real use must switch to HTTPS. |
| 2026-12-16 | Parser status | Partial | Real bKash (fee/balance wording) and Nagad (labelled Amount/Sender/TxnID) formats pass with fake fixtures; Rocket/Upay pending. |
| 2026-12-16 | Admin authentication | Confirmed | Argon2 password hashes, server-side sessions in MySQL, HTTP-only cookie, CSRF token per session, 12-hour expiry, five-failure lockout for 15 minutes, and optional TOTP MFA (`/admin/security`) with 10 single-use recovery codes and MFA lockout. |
| 2026-12-16 | Auto-approval kill switch | Confirmed | Environment default plus an audited database override editable from `/admin`; takes effect on the next SMS without a restart. |
| 2026-12-15 | Product name | Open | Confirm rights to use “AmarPay”; otherwise rename before public launch. |
| 2026-12-16 | Integration API | Confirmed | Server-to-server API keys with scopes (`invoices:read`, `invoices:write`, `devices:read`, `devices:write`). Keys are shown once and stored hashed. |
| 2026-12-16 | Device provisioning | Confirmed | The main website registers phones through the API and receives a device token. The phone never holds an API key; the token can only upload SMS. |
| 2026-12-16 | Hosting split | Confirmed | AmarPay runs on its own domain; the main website integrates over HTTPS using an API key. `BASE_URL` must point at that domain. |
| 2026-12-16 | Phone pairing | Confirmed | The dashboard and API issue single-use `amarpay://pair?server=…&code=…` QR payloads that expire in 10 minutes. The app confirms the server host, then exchanges the code at `POST /api/v1/pair` for a fresh device token. Manual server URL + device token entry stays available. Pair-again keeps the current token valid until the new code is exchanged. |
| 2026-12-16 | Amount review window | Confirmed | A near miss inside the window goes to the owner's review with the difference spelled out. It never auto-approves: auto-approval still requires an exact amount. |
| 2026-12-16 | Overdue invoices | Confirmed | Past-due unpaid invoices are marked `overdue`; invoices with money in flight (`payment_submitted`, `pending_review`) are left alone. |
| 2026-12-16 | Containerisation | Rejected | Docker is not part of this project. The stack stays cPanel/Passenger + MySQL. |
| 2026-12-16 | Hosting | Confirmed | cPanel + Passenger at `pay.poricroma.store`, with MySQL on `localhost`. |
| 2026-12-16 | Publishing | Confirmed | GitHub Actions "Publish" workflow (manual button or push to `main`) runs `scripts/deploy.sh` over SSH; cPanel Git Version Control can run the same script from `.cpanel.yml`. |
| 2026-12-16 | Phone-side approval | Confirmed | The companion app may approve or reject a queued payment through `POST /api/v1/app/reviews/{id}/approve|reject` using its device token. The app adds a confirmation dialog, and the audit log records `device:<name>`. The backend still owns the ledger and the state change. |
| 2026-12-16 | App information architecture | Confirmed | The home screen shows today's summary, review cards with SMS evidence, unmatched SMS alerts, and filterable/paginated invoices with detail and manual payment screens. Connection, SMS access, allowlist, and upload queue live in Settings. |
| 2026-12-16 | Wallet balance verification | Confirmed | Wallet SMS balances are captured on ingest (`balance_poisha`, `balance_before_poisha`, `PaymentAccount.last_balance_poisha`). Opt-in `balance_verify` setting requires the wallet balance to move by the exact invoice amount before auto-approval. |
| 2026-12-17 | Android reliability | Confirmed | Encrypted offline cache with timestamps, pull-to-refresh, periodic WorkManager watchdog, atomic encrypted SMS queue with backup/recovery and server binding, notification deep links, and server-side invoice search. |
| 2026-12-17 | Android security & UX | Confirmed | Optional device-credential confirmation for approve/reject/manual/cancel, `FLAG_SECURE`, dynamic color, Bangla default with English toggle, separate SMS/notification onboarding, disconnect/reset, app-specific battery shortcut, release signing config, and Android CI. |
