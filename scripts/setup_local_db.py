"""Create the local 'solar' database and save its connection string in .env.

Asks for the PostgreSQL admin password; it is used once and never stored.
Creates a separate login (solar_app) that the project uses from then on.
Other databases are not touched. Safe to run again.

Run from the project folder:  .venv/Scripts/python scripts/setup_local_db.py
"""

import os
import secrets
import sys
from getpass import getpass
from pathlib import Path

import psycopg
from psycopg import sql

from test_vcom_api import ENV_FILE

HOST, PORT = "localhost", 5432
DB_NAME, APP_USER = "solar", "solar_app"


def save_database_url(path: Path, url: str) -> None:
    """Replace the DATABASE_URL line in .env and keep every other line."""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    kept = [line for line in lines if line.split("=", 1)[0].strip() != "DATABASE_URL"]
    temporary = path.with_name(".env.tmp")  # .env.* is ignored by Git
    temporary.write_text("\n".join([*kept, f"DATABASE_URL={url}"]) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def create_database(conn: psycopg.Connection, app_password: str) -> None:
    owner = conn.execute(
        "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = %s", (DB_NAME,)
    ).fetchone()
    if owner and owner[0] != APP_USER:
        sys.exit(f"A database called '{DB_NAME}' already exists and belongs to "
                 f"'{owner[0]}'. Nothing was changed.")

    # Hash the password here so the plain text cannot end up in server logs.
    hashed = conn.pgconn.encrypt_password(
        app_password.encode(), APP_USER.encode(), b"scram-sha-256"
    ).decode()
    role_exists = conn.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s", (APP_USER,)
    ).fetchone()
    action = "ALTER" if role_exists else "CREATE"
    conn.execute(sql.SQL(action + " ROLE {} LOGIN PASSWORD {}").format(
        sql.Identifier(APP_USER), sql.Literal(hashed)))

    if not owner:
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0")
                     .format(sql.Identifier(DB_NAME), sql.Identifier(APP_USER)))
    conn.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC")
                 .format(sql.Identifier(DB_NAME)))


def main() -> None:
    admin = input("PostgreSQL admin user [postgres]: ").strip() or "postgres"
    admin_password = getpass("Admin password (hidden while typing): ")
    app_password = secrets.token_urlsafe(24)  # URL-safe, so no encoding needed
    try:
        with psycopg.connect(host=HOST, port=PORT, dbname="postgres", user=admin,
                             password=admin_password, connect_timeout=10,
                             autocommit=True) as conn:
            create_database(conn, app_password)
        url = f"postgresql://{APP_USER}:{app_password}@{HOST}:{PORT}/{DB_NAME}"
        psycopg.connect(url, connect_timeout=10).close()
    except psycopg.Error as error:
        sys.exit(f"Setup failed: {type(error).__name__}: {error}")
    save_database_url(ENV_FILE, url)
    print(f"Done. Local database '{DB_NAME}' is ready and .env now points to it.")


if __name__ == "__main__":
    main()
