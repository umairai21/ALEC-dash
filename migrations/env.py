"""Alembic setup. The connection comes from .env, never from alembic.ini."""

from alembic import context
from sqlalchemy import text

from solar.config import get_settings
from solar.db.models import SCHEMA, metadata
from solar.db.store import make_engine


def only_our_schema(name, type_, parent_names):
    return name == SCHEMA if type_ == "schema" else True


if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported.")

with make_engine(get_settings().database_url, search_path="public").connect() as connection:
    connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
    connection.commit()
    context.configure(connection=connection, target_metadata=metadata, include_schemas=True,
                      include_name=only_our_schema, version_table_schema=SCHEMA)
    with context.begin_transaction():
        context.run_migrations()
