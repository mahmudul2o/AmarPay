# Local Setup

The project is deliberately small: **FastAPI + MySQL + server-rendered pages**, and an **Android app** for SMS forwarding. No Docker, Redis, Node.js, or background service is required.

## Verified on this machine

- Python 3.14 with `venv` support
- MySQL client and server; the `amarpay` database and user exist, with the password stored only in `.env`
- Git and `adb` (`/usr/bin/adb`)
- Android Studio with its bundled JDK 25
- Android SDK Platform 37 and Build-Tools 36.0.0
- KVM available for the emulator, although a physical phone is preferred for SMS testing

---

## Backend

### 1. Python environment

```bash
cd /home/mahmudul/Desktop/Payment
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

### 2. MySQL database and user

This is already done on this machine: the `amarpay` database and user exist, and the generated password lives only in `.env` (mode 600, ignored by Git). Use this section when setting up another machine.

MySQL is running, but this Linux account has no database credentials. Run these commands locally, choose your own strong password, and do **not** paste the password into chat or commit it:

```sql
sudo mysql

CREATE DATABASE amarpay
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

CREATE USER 'amarpay'@'localhost' IDENTIFIED BY 'YOUR-STRONG-PASSWORD';
CREATE USER 'amarpay'@'127.0.0.1' IDENTIFIED BY 'YOUR-STRONG-PASSWORD';

GRANT ALL PRIVILEGES ON amarpay.* TO 'amarpay'@'localhost';
GRANT ALL PRIVILEGES ON amarpay.* TO 'amarpay'@'127.0.0.1';
FLUSH PRIVILEGES;
EXIT;
```

Then copy the example environment file and put the same password in `DATABASE_URL`. `.env` is ignored by Git.

```bash
cp .env.example .env
# edit DATABASE_URL, SECRET_KEY, and BASE_URL
```

### 3. Schema, demo data, admin login, and server

```bash
.venv/bin/alembic upgrade head
.venv/bin/python -m app.cli seed-demo
.venv/bin/python -m app.cli create-admin --email you@example.com --name "Your name"
.venv/bin/uvicorn app.main:app --reload
```

The admin password is prompted securely. There is no default password, and the hash is stored with Argon2.

To change it later (this also signs out existing sessions):

```bash
.venv/bin/python -m app.cli set-admin-password --email you@example.com
```

Open:

- customer site: <http://127.0.0.1:8000>
- owner dashboard: <http://127.0.0.1:8000/admin>

The dashboard contains the invoice list, the review queue, SMS evidence, the audit log, and the auto-approval switch. Turning auto-approval off is immediate and is recorded in the audit log; turning it back on restores exact-match approval.

If a review is waiting, `list-reviews` prints the queue in the terminal:

```bash
.venv/bin/python -m app.cli list-reviews
```

### 4. Checks

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check app tests
.venv/bin/mypy app
```

The test suite uses in-memory SQLite; production stays on MySQL.

Back up the configured database (MySQL dump or SQLite copy, written owner-only):

```bash
.venv/bin/python scripts/backup_db.py
# or: AMARPAY_BACKUP_DIR=/home/USER/backups .venv/bin/python scripts/backup_db.py
``` The HTTP smoke test can also run on SQLite with `DATABASE_URL=sqlite:///./dev.db`.

### 5. Create a device token, wallet account, and invoice

Wallet accounts are personal data; add them locally and never paste the numbers into chat or commit them:

```bash
.venv/bin/python -m app.cli add-account \
  --provider bkash \
  --label "bKash personal" \
  --number "01XXXXXXXXX" \
  --holder "Your name"
```

To create an invoice, open <http://127.0.0.1:8000/admin/invoices/new> or use the CLI:

```bash
.venv/bin/python -m app.cli create-device --name "Owner phone"
.venv/bin/python -m app.cli create-invoice \
  --client "Client name" \
  --description "Design work" \
  --amount 1500
.venv/bin/python -m app.cli list-invoices
```

The device token is printed once (for manual setup) and stored hashed on the server. The command also prints a single-use `amarpay://pair` link containing a 10-minute pairing code and a terminal QR code. Scan or paste it in the Android app; do not commit it.

---

## Android app

### 1. Build

```bash
cd /home/mahmudul/Desktop/Payment/android
export JAVA_HOME="$HOME/Downloads/android-studio-rabbit3-linux (1)/android-studio/jbr"
export ANDROID_HOME="$HOME/Android/Sdk"
./gradlew :app:assembleDebug
```

Toolchain: Gradle 9.6.0 (wrapper), Android Gradle Plugin 9.5.3, Kotlin 2.2.10 (built into AGP), compile SDK 37, `minSdk 30`, target SDK 37.

The debug APK is generated at:

```text
android/app/build/outputs/apk/debug/app-debug.apk
```

Run unit tests and lint:

```bash
./gradlew :app:testDebugUnitTest :app:lintDebug
```

### 2. Phone setup

1. Enable Developer Options.
2. Enable USB debugging.
3. Enable **Install via USB** (required on MIUI/HyperOS; otherwise `adb install` fails with `INSTALL_FAILED_USER_RESTRICTED`).
4. Connect it by USB and authorize the computer.
5. Check that the phone is listed as `device` (not `unauthorized`):

```bash
adb devices -l
```

Install:

```bash
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

### 3. Point the app at the local server

Over USB, `adb reverse` is the simplest and does not expose the server to the LAN:

```bash
adb reverse tcp:8000 tcp:8000
```

Then connect the app in one of two ways:

**QR pairing (recommended).** Open <http://127.0.0.1:8000/admin/devices>, enter a phone
name and the server URL `http://127.0.0.1:8000`, and press **Generate QR code**. In the
app press **Scan pairing QR** and point the camera at the code. You can also paste the
pairing link into the app, or open it as a deep link. Confirm the server host shown in the
app; the single-use code is then exchanged for a fresh device token that stays encrypted
on the phone. Codes expire after 10 minutes and can be used once.

**Manual setup.** In the app's Settings screen open **Manual setup** and type the server
URL `http://127.0.0.1:8000` and a device token from `create-device` or the dashboard.

`adb reverse` is per-connection: run it again after unplugging the phone or restarting the computer.

Without `adb reverse`, use the laptop's LAN address, for example `http://192.168.0.10:8000`, and run uvicorn with `--host 0.0.0.0`.

### 4. Configure and test

1. Pair with a QR code, or paste the server URL and device token.
2. Press **Test connection**.
3. Press **Allow SMS access** and grant receive/read SMS.
4. Allow notifications on the dashboard/settings onboarding card.
5. Disable battery optimization for AmarPay (Settings → Background delivery).
6. Keep the default allowlist (`bkash, nagad, rocket, upay`) or add the short codes your wallet uses.
7. Optionally enable **Confirm payment actions** to require PIN/pattern/password/biometric before approve/reject/manual/cancel.
8. Choose বাংলা or English in Settings (Bangla is the default).
9. Send a small real payment to your own wallet with a separate phone.
10. Confirm the invoice page shows the result.

The verified sender names are `bKash` and `NAGAD`; both match the default lowercase allowlist. Add short codes or other sender names if your wallet uses them.

The **Scan recent SMS** button imports older allowlisted wallet messages. **Upload now** retries the queue manually; automatic uploads run when the phone is online.

### 5. Distribution and battery notes

- The app is meant to be sideloaded; Google Play restricts SMS permissions.
- On phones with aggressive battery management, disable battery optimization for this app so background uploads are not delayed. A periodic WorkManager watchdog retries stuck uploads every 15 minutes, but OEM battery settings can still delay SMS delivery.
- Do not install the app on a phone shared with other people.
- Debug builds allow cleartext HTTP for local testing; release builds require HTTPS and only allow the configured host (`amarpay.allowedHost`, default `pay.poricroma.store`).
- The device token, queued SMS, and offline cache are encrypted with an Android Keystore key. The app sets `FLAG_SECURE` to block screenshots.
- Changing the paired server clears queued SMS and cached data so SMS from one server cannot be uploaded to another.

### Release signing

Create a keystore outside the repository, then create `android/keystore.properties`
(ignored by git) with:

```properties
storeFile=/absolute/path/to/amarpay-release.jks
storePassword=...
keyAlias=amarpay
keyPassword=...
```

The release build signs automatically when that file exists and enables R8 shrinking.
Version code/name live in `android/app/build.gradle.kts` (`versionCode = 2`, `versionName = "0.2.0"`). Build with:

```bash
cd android
./gradlew :app:assembleRelease
```

Never commit the keystore or `keystore.properties`. CI runs the Android debug build, JVM unit tests, and lint alongside the Python checks.

---

## Optional later

- SMTP account or Telegram bot for notifications
- A domain and HTTPS for production
- A licensed merchant/aggregator account if API/webhook confirmation is added

## Before accepting real money

- Make the GitHub repository private.
- Use HTTPS and a strong `SECRET_KEY`.
- Replace demo wallet numbers with real ones through the CLI; never commit them.
- Add redacted real SMS fixtures for each wallet and verify the parser.
- Reconcile auto-approved invoices against the wallet statement daily.
- Confirm that using personal wallet accounts for these payments follows provider terms.
- Keep the auto-approval kill switch and review queue working; check them from `/admin`.
- Add admin MFA before exposing the dashboard outside your own network.

Do not send passwords, device tokens, real wallet numbers, or real SMS contents in chat. Put secrets in `.env` locally.
