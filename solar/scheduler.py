"""Keeps the database up to date for as long as this program runs."""

import logging

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy import Engine, text

from solar.backup import make_backup
from solar.collector import Collector
from solar.config import ConfigError, Settings

log = logging.getLogger(__name__)
LOCK_ID = 7_365_001  # any fixed number; identifies our lock in PostgreSQL


def hourly(collector: Collector) -> None:
    collector.update_recent_daily()
    collector.refresh_analytics()


def nightly(collector: Collector, settings: Settings) -> None:
    collector.sync_sites()
    collector.update_expected()
    collector.recheck()
    collector.refresh_analytics()
    collector.prune_runs()
    log.info("Backup saved: %s", make_backup(settings))


def run(collector: Collector, engine: Engine, settings: Settings) -> None:
    # The lock is held by this connection until the program ends.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock:
        if not lock.execute(text("SELECT pg_try_advisory_lock(:id)"), {"id": LOCK_ID}).scalar():
            raise ConfigError("The collector is already running.")
        # One worker: jobs wait for each other and share the API limits safely.
        scheduler = BlockingScheduler(
            timezone=settings.portfolio_timezone,
            executors={"default": ThreadPoolExecutor(1)},
            job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 3600})
        scheduler.add_job(collector.update_live, "cron", minute="*/5", second=20)
        scheduler.add_job(hourly, "cron", minute=7, args=[collector])
        scheduler.add_job(nightly, "cron", hour=0, minute=40, args=[collector, settings])
        # Catch up straight away after the PC was off.
        scheduler.add_job(collector.update_live)
        scheduler.add_job(hourly, args=[collector])
        log.info("Collector running. Press Ctrl+C to stop.")
        try:
            scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            log.info("Collector stopped.")
