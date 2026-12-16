#!/usr/bin/env python3
"""Database backup script for AmarPay.

Backs up the configured database to a timestamped dump:
- MySQL: ``mysqldump`` with a consistent snapshot and utf8mb4.
- SQLite: a copy of the database file.

Usage:
    python scripts/backup_db.py
    AMARPAY_BACKUP_DIR=/home/USER/backups python scripts/backup_db.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from app.core.config import get_settings


def _sqlite_path(database_url: str) -> Path:
    if database_url in {"sqlite://", "sqlite:///:memory:"}:
        raise SystemExit("An in-memory SQLite database cannot be backed up.")

    path = Path(database_url.removeprefix("sqlite:///"))
    if not path.is_absolute():
        path = Path.cwd() / path
    return path


def backup(database_url: str, backup_dir: Path) -> Path:
    """Write one backup and return its path. The file is owner-only."""

    parsed = urlparse(database_url)
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    if parsed.scheme.startswith("sqlite"):
        source = _sqlite_path(database_url)
        if not source.exists():
            raise SystemExit(f"SQLite database not found: {source}")
        dest = backup_dir / f"amarpay-{stamp}.sqlite"
        shutil.copy2(source, dest)
    elif parsed.scheme.startswith("mysql"):
        dest = backup_dir / f"amarpay-{stamp}.sql"
        env = os.environ.copy()
        if parsed.password:
            env["MYSQL_PWD"] = parsed.password

        cmd = [
            "mysqldump",
            "--single-transaction",
            "--quick",
            "--routines",
            "--events",
            "--default-character-set=utf8mb4",
            f"--host={parsed.hostname or '127.0.0.1'}",
            f"--port={parsed.port or 3306}",
            f"--user={parsed.username or 'root'}",
            parsed.path.lstrip("/"),
        ]
        with open(dest, "w", encoding="utf-8") as fh:
            subprocess.run(cmd, env=env, stdout=fh, check=True)
    else:
        raise SystemExit(f"Unsupported database URL scheme: {parsed.scheme}")

    dest.chmod(0o600)
    return dest


def main() -> None:
    backup_dir = Path(os.environ.get("AMARPAY_BACKUP_DIR", "./backups"))
    dest = backup(get_settings().database_url, backup_dir)
    print(f"Backup written: {dest}")


if __name__ == "__main__":
    main()
