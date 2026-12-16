"""Back up the database to a file with PostgreSQL's own pg_dump."""

import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict

from solar.config import Settings

KEEP = 14  # number of backups to keep


class BackupError(Exception):
    """The backup could not be made."""


def find_pg_dump() -> str:
    found = shutil.which("pg_dump")
    if found:
        return found
    installed = Path(os.environ.get("ProgramFiles", r"C:\Program Files")).glob(
        "PostgreSQL/*/bin/pg_dump.exe")
    newest = max(installed, key=lambda path: int(path.parts[-3].split(".")[0]), default=None)
    if newest is None:
        raise BackupError("pg_dump was not found. It is installed with PostgreSQL.")
    return str(newest)


def make_backup(settings: Settings) -> Path:
    folder = Path(settings.backup_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"solar-{datetime.now():%Y%m%d-%H%M%S}.dump"
    unfinished = target.with_suffix(".partial")
    info = conninfo_to_dict(settings.database_url)
    # The password goes through the environment, so it is not visible in the process list.
    environment = {**os.environ, "PGPASSWORD": info.get("password", "")}
    result = subprocess.run(
        [find_pg_dump(), "--format=custom", "--schema=solar", "--no-password",
         "--host", info.get("host", "localhost"), "--port", str(info.get("port", 5432)),
         "--username", info["user"], "--dbname", info["dbname"], "--file", str(unfinished)],
        env=environment, capture_output=True, text=True)
    if result.returncode != 0:
        unfinished.unlink(missing_ok=True)
        raise BackupError(f"pg_dump failed: {result.stderr.strip()[:300]}")
    unfinished.rename(target)
    for old in sorted(folder.glob("solar-*.dump"))[:-KEEP]:
        old.unlink()
    return target
