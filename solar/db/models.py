"""Database tables. All live in the 'solar' schema; all times are UTC."""

from sqlalchemy import (BigInteger, Column, Date, DateTime, Float, ForeignKeyConstraint, Identity,
                        Index, Integer, MetaData, Numeric, Table, Text, func, text)
from sqlalchemy.dialects.postgresql import JSONB

SCHEMA = "solar"
metadata = MetaData(schema=SCHEMA, naming_convention={
    "pk": "pk_%(table_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "fk": "fk_%(table_name)s_%(referred_table_name)s",
})


def _now(name: str) -> Column:
    return Column(name, DateTime(timezone=True), nullable=False, server_default=func.now())


def _site_key() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["source", "system_key"],
                                [f"{SCHEMA}.sites.source", f"{SCHEMA}.sites.system_key"])


sites = Table(
    "sites", metadata,
    Column("source", Text, primary_key=True),
    Column("system_key", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("kwp", Float),
    Column("timezone", Text, nullable=False),
    Column("commissioning_date", Date),
    Column("tariff", Numeric(10, 4)),  # currency per kWh
    Column("currency", Text),
    Column("latitude", Float),
    Column("longitude", Float),
    Column("interval_seconds", Integer),  # how often the site reports: 300 or 900
    Column("last_data_at", DateTime(timezone=True)),  # newest data VCOM has received
    Column("checked_at", DateTime(timezone=True)),  # when we last asked
    Column("metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    _now("updated_at"),
)

devices = Table(
    "devices", metadata,
    Column("source", Text, primary_key=True),
    Column("system_key", Text, primary_key=True),
    Column("device_id", Text, primary_key=True),
    Column("type", Text, nullable=False),
    Column("name", Text),
    Column("model", Text),
    Column("kwp", Float),  # panel power connected to this inverter
    Column("metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    _now("updated_at"),
    _site_key(),
)

# One row per value. The primary key is what prevents duplicates.
measurements = Table(
    "measurements", metadata,
    Column("source", Text, primary_key=True),
    Column("system_key", Text, primary_key=True),
    Column("device_id", Text, primary_key=True),  # 'system' = the whole site
    Column("abbreviation", Text, primary_key=True),
    Column("timestamp_utc", DateTime(timezone=True), primary_key=True),
    Column("resolution", Text, primary_key=True),
    Column("value", Float, nullable=False),
    _now("ingested_at"),
    _site_key(),
    Index(None, "system_key", "abbreviation", "timestamp_utc"),
)

daily_totals = Table(
    "daily_totals", metadata,
    Column("source", Text, primary_key=True),
    Column("system_key", Text, primary_key=True),
    Column("abbreviation", Text, primary_key=True),
    Column("day", Date, primary_key=True),  # the site's local day
    Column("value", Float, nullable=False),
    _now("ingested_at"),
    _site_key(),
)

# VCOM's simulated energy per month. Not every site has one.
monthly_expected = Table(
    "monthly_expected", metadata,
    Column("source", Text, primary_key=True),
    Column("system_key", Text, primary_key=True),
    Column("month", Date, primary_key=True),
    Column("kwh", Float, nullable=False),
    _now("updated_at"),
    _site_key(),
)

api_usage_log = Table(
    "api_usage_log", metadata,
    Column("source", Text, primary_key=True),
    Column("day_utc", Date, primary_key=True),
    Column("calls_made", Integer, nullable=False),  # by this project only
    Column("limit_day", Integer),
    Column("remaining_day", Integer),  # for the whole shared key
    _now("updated_at"),
)

ingestion_runs = Table(
    "ingestion_runs", metadata,
    Column("id", BigInteger, Identity(), primary_key=True),
    Column("source", Text, nullable=False),
    Column("job", Text, nullable=False),
    Column("system_key", Text),
    Column("range_start", DateTime(timezone=True)),
    Column("range_end", DateTime(timezone=True)),
    Column("status", Text, nullable=False),  # running, ok or failed
    Column("rows_written", Integer, nullable=False, server_default=text("0")),
    Column("error", Text),
    _now("started_at"),
    Column("finished_at", DateTime(timezone=True)),
    Index(None, "job", "system_key", "range_start"),
)
