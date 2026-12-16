# Deploy on cPanel

cPanel serves Python applications through **Passenger**, which speaks WSGI.
FastAPI is ASGI, so `passenger_wsgi.py` wraps it with `a2wsgi`. The app has no
WebSockets, streaming, or background tasks, so the adapter loses nothing.

**Requirements**

- Python 3.11+ in **Setup Python App** (3.12 verified)
- SSH access
- MySQL database + user
- A domain or subdomain with HTTPS (AutoSSL)
- Roughly 300 MB of disk for the virtualenv and dependencies

Replace `USER` with your cPanel username. The domain, `pay.poricroma.store`, and the example database names are for this project.

---

## 1. Create the subdomain and enable HTTPS

1. **Domains → Create A New Domain** → `pay.poricroma.store`.
2. **Security → SSL/TLS Status** → select it → **Run AutoSSL**.
3. Wait until it shows a green lock, then check:

```bash
curl -sI https://pay.poricroma.store | head -1
```

Do this before installing the app; the Android phone must reach it over HTTPS.

## 2. Create the Python application

**Software → Setup Python App → Create Application**

| Field | Value |
|---|---|
| Python version | 3.12.x |
| Application root | `amarpay` |
| Application URL | `pay.poricroma.store` |
| Application startup file | `passenger_wsgi.py` |
| Entry point | `application` |

cPanel creates `~/amarpay` with `public/`, `tmp/`, and a placeholder
`passenger_wsgi.py`. The app root is **not** the document root — only
`~/amarpay/public` is public, so `.env` cannot be downloaded.

Copy the `source .../virtualenv/amarpay/3.12/bin/activate` command cPanel
shows you; you need it in step 4.

## 3. Create the database

**Databases → MySQL Databases**

1. Create database `amarpay` → note the full name, e.g. `USER_amarpay`.
2. Create user `amarpay` with a strong password → note the full name.
3. Add the user to the database with **All Privileges**.

The host is `localhost`. URL-encode any `@ : / ? # %` characters in the
password when building `DATABASE_URL`.

## 4. Get the code over SSH

From your own machine:

```bash
ssh -p PORT USER@SERVER
cd ~/amarpay
mv passenger_wsgi.py passenger_wsgi.generated.py
git init
git remote add origin https://github.com/mahmudul2o/AmarPay.git
git fetch origin main
git checkout -f main
```

`mv` is needed because cPanel's placeholder file is untracked and would block
the checkout. The repository's own `passenger_wsgi.py` takes its place.

If the repository is private later, create a **deploy key** in cPanel's
**SSH Access → Manage SSH Keys** and use the SSH remote URL instead.

## 5. Install dependencies

```bash
source /home/USER/virtualenv/amarpay/3.12/bin/activate
cd ~/amarpay
pip install --no-cache-dir -e '.[deploy]'
```

This installs FastAPI, SQLAlchemy, PyMySQL, Jinja2, Argon2, Alembic, and
`a2wsgi`.

## 6. Configure `.env`

```bash
cd ~/amarpay
cat > .env <<'EOF'
ENVIRONMENT=production
SECRET_KEY=REPLACE_WITH_64_RANDOM_HEX
BASE_URL=https://pay.poricroma.store
DATABASE_URL=mysql+pymysql://USER_amarpay:PASSWORD@localhost/USER_amarpay?charset=utf8mb4
AUTO_APPROVE=true
SMS_MAX_AGE_MINUTES=1440
EOF
chmod 600 .env
```

Generate the secret on the server:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## 7. Migrate and create access

```bash
cd ~/amarpay
alembic upgrade head
python -m app.cli create-admin --email you@example.com --name "Your name"
python -m app.cli create-device --name "Owner phone"
```

`create-admin` prompts for the password. `create-device` prints the token
once — paste it into the Android app, then clear your shell history:

```bash
history -c
```

## 8. Restart and test

```bash
mkdir -p tmp
touch tmp/restart.txt
curl -s https://pay.poricroma.store/health
```

Expected: `{"status":"ok","service":"amarpay"}`.

Then open:

- `https://pay.poricroma.store/admin` — sign in
- `https://pay.poricroma.store/admin/accounts/new` — add a wallet
- `https://pay.poricroma.store/admin/invoices/new` — create an invoice

If `/health` returns 500, read the application log:

```bash
tail -n 50 ~/logs/pay.poricroma.store.error.log 2>/dev/null || tail -n 50 ~/amarpay/stderr.log
```

## 9. Point the Android app at the server

1. Open the app's settings.
2. Set the server URL to `https://pay.poricroma.store`.
3. Paste the device token from step 7.
4. Keep the allowlist as `bkash, nagad, rocket, upay`.
5. Tap **Test connection**, then send yourself a real wallet payment.

The phone no longer needs `adb reverse` or a USB cable; it uploads over mobile
data from anywhere.

## 10. Harden before real money

- Change the admin password once more, outside chat:
  `.venv/bin/python -m app.cli set-admin-password --email …` (use the server's
  virtualenv path).
- Restrict `/admin` by IP in `~/amarpay/public/.htaccess` while MFA is missing.
- Turn off directory listing and confirm `.env` is not reachable:
  `curl -sI https://pay.poricroma.store/.env` must return 403/404.
- Enable cPanel backups and download a MySQL dump weekly.
- Keep `AUTO_APPROVE=true` only after a successful test payment; the dashboard
  switch is the emergency stop.

## 11. Publish updates (the deploy button)

The repository ships two ways to publish. Both run `scripts/deploy.sh`, which pulls the code, installs dependencies, applies migrations, and restarts Passenger by touching `tmp/restart.txt`.

### Option A — GitHub Actions (recommended)

The workflow is `.github/workflows/deploy.yml`. It appears in GitHub under **Actions → Publish** with a **Run workflow** button, and it also runs on every push to `main` after the tests pass.

Create a key just for deployments on your laptop:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/amarpay_ci -C "github-actions deploy"
cat ~/.ssh/amarpay_ci.pub
```

In cPanel, open **SSH Access → Manage SSH Keys → Import Key**, paste the public key, then **Authorize** it if cPanel imported it as unauthorized.

In GitHub, open the repository → **Settings → Secrets and variables → Actions → New repository secret**:

| Secret | Value |
|---|---|
| `DEPLOY_HOST` | Server hostname or IP |
| `DEPLOY_PORT` | SSH port (`22` if the host uses the default) |
| `DEPLOY_USER` | cPanel username |
| `DEPLOY_SSH_KEY` | Full contents of `~/.ssh/amarpay_ci` (the private key) |

Then press **Run workflow**. The workflow tests first, then SSHes in and runs the deploy script in `~/amarpay`.

The server checkout must be at `~/amarpay` (step 4). If yours is elsewhere, change the `APP_DIR` in the last step of the workflow.

### Option B — cPanel Git Version Control

If your host has **Files → Git Version Control**:

1. Clone this repository through the cPanel UI into `~/repos/amarpay` (use the SSH URL and a deploy key for a private repo).
2. Set up the Python app at `~/amarpay` as in steps 2 and 5-7.
3. Edit `.cpanel.yml` if your paths differ from `~/repos/amarpay` and `~/amarpay`.
4. Run `bash ~/repos/amarpay/scripts/deploy.sh` once; it syncs the checkout into the app root.
5. In cPanel press **Update from Remote** to pull, then **Deploy HEAD Commit** to publish.

`Deploy HEAD Commit` is the button in this mode. cPanel runs `.cpanel.yml`, which calls the same deploy script with `SKIP_PULL=1`.

### What the deploy script does

`scripts/deploy.sh`:

1. Fetches `origin/main` and resets the checkout (skipped for cPanel deploys).
2. Syncs the checkout into the app root with `rsync`, preserving `.env`, `public/`, and `tmp/`.
3. Activates the virtualenv (`~/virtualenv/amarpay/*/bin/activate` by default).
4. Installs the project with the `deploy` extra.
5. Runs `alembic upgrade head`.
6. Touches `tmp/restart.txt`.

Override `APP_DIR`, `REPO_DIR`, `BRANCH`, or `VENV_ACTIVATE` in the environment if your layout differs.

> The first deploy needs `.env` and the database to exist already. Back up the database before the first migration (cPanel backups or `mysqldump`).

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| 500 on every page | `a2wsgi` missing | `pip install -e '.[deploy]'` inside the venv |
| 500 after a restart | bad `.env` or DB URL | check the Passenger error log |
| `Access denied` from MySQL | wrong prefix or unencoded password | use `USER_db` names and URL-encode |
| 403 on SMS upload | ModSecurity | disable it for the subdomain |
| Login loops back | cookie not `Secure` behind a proxy | confirm `BASE_URL` is `https://` and AutoSSL is active |
| Changes ignored | Passenger cache | `touch tmp/restart.txt` |
