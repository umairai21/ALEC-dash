"""Read-only database connection test. Never prints the connection string.

Run from the project folder:  .venv/Scripts/python scripts/test_database.py
"""

import sys

import psycopg
from psycopg.conninfo import conninfo_to_dict

from test_vcom_api import ENV_FILE, load_env


def main() -> None:
    url = load_env(ENV_FILE).get("DATABASE_URL")
    if not url:
        sys.exit("Missing in .env: DATABASE_URL")
    try:
        info = conninfo_to_dict(url)
    except psycopg.Error:
        sys.exit("DATABASE_URL is not a valid connection string. "
                 "Special characters in the password must be URL-encoded.")
    host = info.get("host", "")
    if host not in ("localhost", "127.0.0.1", "::1"):
        sys.exit("DATABASE_URL does not point to this PC. Run scripts/setup_local_db.py first.")
    try:
        with psycopg.connect(url, connect_timeout=15) as conn:
            conn.read_only = True
            row = conn.execute(
                "SELECT current_setting('server_version'), current_setting('TimeZone'),"
                " pg_size_pretty(pg_database_size(current_database())),"
                " has_database_privilege(current_database(), 'CREATE'),"
                " (SELECT count(*) FROM pg_tables WHERE schemaname = 'public')"
            ).fetchone()
    except psycopg.Error as error:
        # Hide anything from the connection string that the driver may repeat.
        message = str(error)
        for name in ("password", "user", "host"):
            if info.get(name):
                message = message.replace(info[name], f"<{name}>")
        sys.exit(f"Connection failed: {type(error).__name__}: {message}")
    print("Connected. PostgreSQL {}, timezone {}, size {}, can create schemas: {}, "
          "existing public tables: {}".format(*row))


if __name__ == "__main__":
    main()
