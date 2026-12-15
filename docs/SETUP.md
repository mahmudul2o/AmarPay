# Local Setup

The project is deliberately small: **FastAPI + MySQL + server-rendered pages**, and an **Android app** for SMS forwarding. No Docker, Redis, Node.js, or background service is required.

## Already available on this machine

- Python 3.14
- MySQL client and server
- Git
- `adb`

## Needed now — backend

### 1. Python virtual-environment support

The `python3 -m venv` command currently fails because the venv package is missing. On Ubuntu/Debian:

```bash
sudo apt update
sudo apt install python3.14-venv
```

If that exact package is unavailable, install the matching venv package for the installed Python version (`python3-venv` is the usual fallback).

After it is installed, I will create `.venv` and install the project dependencies. You do not need to install FastAPI, SQLAlchemy, or pytest manually.

Planned commands:

```bash
cd /home/mahmudul/Desktop/Payment
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env
# edit DATABASE_URL in .env — never commit .env
.venv/bin/alembic upgrade head
.venv/bin/python -m app.cli seed-demo
.venv/bin/uvicorn app.main:app --reload
```

### 2. MySQL database and user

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

Then create a local `.env` from `.env.example` and put the same password in `DATABASE_URL`. `.env` is ignored by Git.

### 3. Nothing else is required

- **No Docker:** MySQL is installed directly.
- **No Redis:** reminders and notifications will use a MySQL-backed outbox/worker.
- **No Node.js:** the admin and invoice pages are server-rendered with Jinja2 + HTMX.
- **No domain or HTTPS yet:** local testing can use `http://127.0.0.1:8000`.

## Needed next — Android app

Install **Android Studio** (it includes the JDK and Android SDK):

- Android SDK Platform 35
- Android SDK Build-Tools 35
- Android SDK Platform-Tools
- An emulator is optional; a physical Android phone is better for SMS testing

On the phone:

1. Enable Developer Options.
2. Enable USB debugging.
3. Connect it by USB and authorize the computer.

For local testing, the phone can reach the laptop backend without a LAN IP or HTTPS:

```bash
adb reverse tcp:8000 tcp:8000
```

Then the app’s backend URL can be `http://127.0.0.1:8000`.

## Optional later

- SMTP account or Telegram bot for notifications
- A domain and HTTPS for production
- A licensed merchant/aggregator account if we later add API/webhook confirmation

## After installation

Tell me when Python venv support, the MySQL database, and Android Studio are ready. I will:

1. create `.venv` and install dependencies;
2. run the schema migration;
3. run the backend tests;
4. start the server and smoke-test the invoice/payment flow;
5. scaffold and build the Android 11+ app.

Do not send passwords, device tokens, real wallet numbers, or real SMS contents in chat. Put secrets in `.env` locally.
