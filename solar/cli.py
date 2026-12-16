"""The 'solar' command. Run 'solar --help' to see what it can do."""

import argparse
import logging
import sys
from collections import Counter
from datetime import datetime, time, timedelta
from logging.handlers import RotatingFileHandler
from zoneinfo import ZoneInfo

from sqlalchemy.exc import SQLAlchemyError

from solar.backup import BackupError, make_backup
from solar.collector import Collector
from solar.config import PROJECT_DIR, ConfigError, Settings, get_settings
from solar.db.store import database_size, log_api_usage, make_engine
from solar.scheduler import run
from solar.vcom.bulk import SOURCE, SYSTEM_DEVICE, parse_bulk
from solar.vcom.client import VcomClient, VcomError, VcomForbidden


def check_system(client: VcomClient, key: str) -> None:
    """Print what one system returned for yesterday. Saves no plant data."""
    info = client.get(f"systems/{key}")
    zone = ZoneInfo(info["timezone"]["name"])
    today = datetime.combine(datetime.now(zone).date(), time(), zone)
    span = {"from_": (today - timedelta(days=1)).isoformat(),
            "to": (today - timedelta(seconds=1)).isoformat()}
    kwp = client.get(f"systems/{key}/technical-data")["nominalPower"]
    print(f"\n{key}  {info['name'].strip()}  ({kwp} kWp, commissioned {info['commissionDate']})")

    last = client.get(f"systems/{key}/technical-data/last-data-input")["timestamp"]
    print(f"  last data: {datetime.fromisoformat(last).astimezone(zone):%Y-%m-%d %H:%M} local")

    bulk = client.get(f"systems/{key}/bulk/measurements", resolution="interval",
                      abbreviations="E_Z_EVU,G_M0,REV_1,P_AC,E_INT,PR,VFG", **span)
    rows = parse_bulk(key, bulk, "interval")
    counts = Counter((row["device_id"], row["abbreviation"]) for row in rows)
    energy = sum(row["value"] for row in rows if row["abbreviation"] == "E_Z_EVU")
    intervals = len(bulk.get("basics") or {})
    print(f"  yesterday: {energy:,.0f} kWh, {energy / kwp:.2f} kWh/kWp, {intervals} intervals")

    daily = next(iter((bulk.get("calculations") or {}).values()), {})
    print(f"  PR: {daily.get('PR')} %, availability: {daily.get('VFG')} %")
    print(f"  irradiance sensor: {counts[(SYSTEM_DEVICE, 'G_M0')]} values, "
          f"revenue data: {'yes' if counts[(SYSTEM_DEVICE, 'REV_1')] else 'no'}")

    for inverter in client.get(f"systems/{key}/inverters"):
        found = counts[(inverter["id"], "P_AC")]
        warning = "" if intervals and found >= 0.9 * intervals else "   <-- data missing"
        print(f"  {inverter['name']}: {found}/{intervals} power values{warning}")
    try:
        satellite = client.get(f"systems/{key}/satellite/irradiance", resolution="day", **span)
        print(f"  satellite irradiance: {'yes' if satellite else 'none'}")
    except VcomForbidden:
        print("  satellite irradiance: not available")


def check_systems(settings: Settings) -> int:
    failed = 0
    with VcomClient(settings) as client:
        try:
            for system in client.get("systems"):
                try:
                    check_system(client, system["key"])
                except VcomForbidden as error:
                    failed += 1
                    print(f"\n{system['key']}: {error}")
        finally:
            print(f"\nAPI calls used: {client.calls_made}, left today: {client.remaining_day}")
            with make_engine(settings.database_url).begin() as conn:
                log_api_usage(conn, SOURCE, client.calls_made,
                              client.limit_day, client.remaining_day)
    return 1 if failed else 0


def set_up_logging() -> None:
    folder = PROJECT_DIR / "logs"
    folder.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(),
                  RotatingFileHandler(folder / "solar.log", maxBytes=2_000_000, backupCount=3,
                                      encoding="utf-8")])
    for noisy in ("httpx", "httpcore", "apscheduler"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="solar")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="keep the data up to date until you press Ctrl+C")
    backfill = commands.add_parser("backfill", help="load history; safe to stop and repeat")
    backfill.add_argument("--days", type=int, help="days of detailed data (default: from .env)")
    commands.add_parser("update", help="load the newest data once")
    commands.add_parser("sync-sites", help="reload sites, inverters and tariffs")
    commands.add_parser("backup", help="save a copy of the database")
    commands.add_parser("check-systems", help="show what each system returns")
    commands.add_parser("db-size", help="show the current database size")
    args = parser.parse_args()
    try:
        settings = get_settings()
        engine = make_engine(settings.database_url)
        if args.command == "check-systems":
            sys.exit(check_systems(settings))
        if args.command == "backup":
            print(f"Backup saved: {make_backup(settings)}")
            return
        if args.command == "db-size":
            with engine.connect() as conn:
                print(f"Database size: {database_size(conn)}")
            return
        set_up_logging()
        with VcomClient(settings) as client:
            collector = Collector(client, engine, settings)
            if args.command == "run":
                run(collector, engine, settings)
            elif args.command == "sync-sites":
                collector.sync_sites()
            elif args.command == "update":
                collector.update_live()
                collector.update_recent_daily()
                collector.refresh_analytics()
            elif args.command == "backfill":
                collector.sync_sites()
                collector.update_expected()
                collector.backfill_daily()
                collector.backfill(args.days or settings.backfill_days)
                collector.update_live()
                collector.refresh_analytics()
    except (ConfigError, VcomError, BackupError) as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        sys.exit("Stopped.")
    except SQLAlchemyError as error:
        sys.exit(f"Database error ({type(error).__name__}). Is PostgreSQL running, "
                 "and has 'alembic upgrade head' been run?")


if __name__ == "__main__":
    main()
