"""Connect to the database and write rows without creating duplicates."""

from datetime import datetime, timezone

from sqlalchemy import Connection, Engine, Table, create_engine, func, text
from sqlalchemy.dialects.postgresql import insert

from solar.db.models import SCHEMA, api_usage_log

BATCH_SIZE = 2_000  # PostgreSQL allows at most 65,535 parameters per statement


def make_engine(database_url: str, search_path: str = SCHEMA) -> Engine:
    url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    # Fix the session to UTC: this PC's PostgreSQL has a different default.
    return create_engine(url, hide_parameters=True,
                         connect_args={"options": f"-c timezone=UTC -c search_path={search_path}",
                                       "connect_timeout": 10})


def upsert(conn: Connection, table: Table, rows: list[dict]) -> int:
    """Insert rows, or update them when the primary key already exists.

    All rows must have the same columns.
    """
    if not rows:
        return 0
    keys = [column.name for column in table.primary_key]
    # One statement may not touch the same key twice, so keep the last one.
    unique = list({tuple(row[key] for key in keys): row for row in rows}.values())
    time_column = next((name for name in ("ingested_at", "updated_at") if name in table.c), None)
    for start in range(0, len(unique), BATCH_SIZE):
        statement = insert(table).values(unique[start:start + BATCH_SIZE])
        changes = {name: statement.excluded[name] for name in unique[0] if name not in keys}
        if time_column:
            changes[time_column] = func.now()
        conn.execute(statement.on_conflict_do_update(index_elements=keys, set_=changes))
    return len(unique)


def log_api_usage(conn: Connection, source: str, calls: int,
                  limit_day: int | None, remaining_day: int | None) -> None:
    """Add calls to today's total and remember the latest remaining quota."""
    statement = insert(api_usage_log).values(
        source=source, day_utc=datetime.now(timezone.utc).date(), calls_made=calls,
        limit_day=limit_day, remaining_day=remaining_day)
    conn.execute(statement.on_conflict_do_update(
        index_elements=["source", "day_utc"],
        set_={"calls_made": api_usage_log.c.calls_made + statement.excluded.calls_made,
              "limit_day": statement.excluded.limit_day,
              "remaining_day": statement.excluded.remaining_day,
              "updated_at": func.now()}))


def database_size(conn: Connection) -> str:
    query = text("SELECT pg_size_pretty(pg_database_size(current_database()))")
    return conn.execute(query).scalar_one()
