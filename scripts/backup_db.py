#!/usr/bin/env python3
"""Database backup script for AmarPay.

Backs up the configured database to a timestamped SQL dump.
Works with MySQL (mysqldump) and SQLite (file copy).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from app.core.config import get_settings


def main() -> None:
    settings = get_settings()
    db_url = settings.database_url
    parsed = urlparse(db_url)

    backup_dir = Path(os.environ.get("AMARPAY_BACKUP_DIR", "./backups"))
    backup_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    if parsed.scheme.startswith("sqlite"):
        # SQLite: copy the database file
        db_path = Path(parsed.path)
        if not db_path.exists():
            raise SystemExit(f"SQLite database not found: {db_path}")
        dest = backup_dir / f"amarpay-{stamp}.sqlite"
        shutil.copy2(db_path, dest)
        print(f"Backup written: {dest}")
    else:
        # MySQL: use mysqldump
        dest = backup_dir / f"amarpay-{stamp}.sql"
        env = os.environ.copy()
        if parsed.password:
            env["MYSQL_PWD"] = parsed.password

        cmd = [
            "mysqldump",
            f"--host={parsed.hostname or '127.0.0.1'}",
            f"--port={parsed.port or 3306}",
            f"--user={parsed.username or 'root'}",
            parsed.path.lstrip("/"),
        ]
        with open(dest, "w") as fh:
            subprocess.run(cmd, env=env, stdout=fh, check=True)
        print(f"Backup written: {dest}")


if __name__ == "__main__":
    main()
