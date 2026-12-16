#!/usr/bin/env bash
# Publish AmarPay on the cPanel host.
#
# Used two ways:
#   - SSH from GitHub Actions: pulls origin/main, syncs the app dir, installs,
#     migrates, and restarts Passenger.
#   - cPanel Git Version Control via .cpanel.yml: cPanel has already checked
#     out the commit, so it runs with SKIP_PULL=1.
#
# Override any of these with environment variables:
#   APP_DIR       Application root created by Setup Python App (default ~/amarpay)
#   REPO_DIR      Git checkout (default: APP_DIR)
#   BRANCH        Branch to publish (default main)
#   VENV_ACTIVATE Virtualenv activate script (auto-detected under ~/virtualenv/amarpay)
set -euo pipefail

APP_DIR="${APP_DIR:-$HOME/amarpay}"
REPO_DIR="${REPO_DIR:-$APP_DIR}"
BRANCH="${BRANCH:-main}"
SKIP_PULL="${SKIP_PULL:-0}"
VENV_ACTIVATE="${VENV_ACTIVATE:-}"

log() { printf '\n==> %s\n' "$*"; }

if [ ! -d "$REPO_DIR/.git" ]; then
    echo "No git checkout at $REPO_DIR. Point REPO_DIR at the repository." >&2
    exit 1
fi

if [ "$SKIP_PULL" != "1" ]; then
    log "Updating $REPO_DIR from origin/$BRANCH"
    git -C "$REPO_DIR" fetch --prune origin "$BRANCH"
    git -C "$REPO_DIR" checkout -f -B "$BRANCH" "origin/$BRANCH"
    git -C "$REPO_DIR" reset --hard "origin/$BRANCH"
else
    log "Using the checkout already in $REPO_DIR"
fi

if [ "$REPO_DIR" != "$APP_DIR" ]; then
    log "Syncing $REPO_DIR to $APP_DIR"
    mkdir -p "$APP_DIR"
    if command -v rsync >/dev/null 2>&1; then
        rsync -a --delete \
            --exclude '.git' \
            --exclude '.env' \
            --exclude 'public' \
            --exclude 'tmp' \
            --exclude '.venv' \
            --exclude '__pycache__' \
            --exclude 'logs' \
            --exclude '*.log' \
            "$REPO_DIR"/ "$APP_DIR"/
    else
        (cd "$REPO_DIR" && tar --exclude=.git --exclude=.env --exclude=public --exclude=tmp --exclude=logs --exclude='*.log' -cf - .) \
            | (cd "$APP_DIR" && tar -xf -)
    fi
fi

cd "$APP_DIR"

if [ -z "$VENV_ACTIVATE" ]; then
    VENV_ACTIVATE="$(ls -d "$HOME"/virtualenv/amarpay/*/bin/activate 2>/dev/null | head -n 1 || true)"
fi
if [ -z "$VENV_ACTIVATE" ] || [ ! -f "$VENV_ACTIVATE" ]; then
    echo "No virtualenv found. Set VENV_ACTIVATE to its bin/activate script." >&2
    exit 1
fi

log "Using $VENV_ACTIVATE"
# shellcheck disable=SC1090
source "$VENV_ACTIVATE"

log "Installing dependencies"
python -m pip install --upgrade pip
python -m pip install --no-cache-dir -e '.[deploy]'

log "Applying database migrations"
alembic upgrade head

log "Restarting Passenger"
mkdir -p tmp
touch tmp/restart.txt

log "Published $(git -C "$REPO_DIR" rev-parse --short HEAD) to $APP_DIR"
