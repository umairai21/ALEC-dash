"""Copies data from VCOM into the database.

- sync_sites()     sites, inverters and tariffs
- backfill()       5 or 15-minute history; can be stopped and started again
- update_live()    the most recent readings, filling any gap since the last run
- update_daily()   daily totals: energy, PR, availability, CO2, sunlight
"""

import logging
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, func, insert, select, text, update

from solar.config import Settings
from solar.db.models import (daily_totals, devices, ingestion_runs, measurements,
                             monthly_expected, sites)
from solar.db.store import log_api_usage, upsert
from solar.vcom.bulk import SOURCE, parse_bulk
from solar.vcom.client import DailyBudgetReached, VcomAuthError, VcomClient, VcomError

log = logging.getLogger(__name__)

RESOLUTION = "interval"
MEASUREMENTS = "E_Z_EVU,G_M0,REV_1,P_AC,E_INT"
PORTFOLIO_TOTALS = ("E_Z_EVU", "PR", "VFG", "G_M", "CO2")
SATELLITE = "SAT_IRRADIATION"  # our own name for VCOM's satellite sunlight, in Wh/m2
OVERLAP = timedelta(minutes=60)  # re-read the last hour so late data is filled in
BULK_SPAN = timedelta(hours=24)  # VCOM's limit per call
DAILY_SPAN = timedelta(days=59)
STOP_ERRORS = (VcomAuthError, DailyBudgetReached)  # no point trying the next site


def local_midnight(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time(), zone)


class Collector:
    def __init__(self, client: VcomClient, engine: Engine, settings: Settings, now=None):
        self.client, self.engine, self.settings = client, engine, settings
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._calls_logged = 0

    # --- Sites and inverters -------------------------------------------------

    def sync_sites(self) -> None:
        for system in self.client.get("systems"):
            key = system["key"]
            try:
                self._sync_site(key)
            except STOP_ERRORS:
                raise
            except VcomError as error:
                log.warning("%s skipped: %s", key, error)
        self._log_usage()

    def _sync_site(self, key: str) -> None:
        info = self.client.get(f"systems/{key}")
        technical = self.client.get(f"systems/{key}/technical-data")
        inverters = [self.client.get(f"systems/{key}/inverters/{item['id']}")
                     for item in self.client.get(f"systems/{key}/inverters")]
        place = info.get("coordinates") or {}
        site = {
            "source": SOURCE, "system_key": key, "name": info["name"].strip(),
            "kwp": technical["nominalPower"], "timezone": info["timezone"]["name"],
            "commissioning_date": date.fromisoformat(info["commissionDate"])
            if info.get("commissionDate") else None,
            "latitude": place.get("latitude"), "longitude": place.get("longitude"),
            "currency": info.get("currency"), "tariff": self._tariff(key, info),
            "metadata": {"address": info.get("address"), "panels": technical.get("panels"),
                         "inverters": technical.get("inverters"),
                         "ac_power_kw": technical.get("nominalAcPower")},
        }
        rows = [{"source": SOURCE, "system_key": key, "device_id": item["id"],
                 "type": "inverter", "name": item["name"].strip(), "model": item.get("model"),
                 "kwp": item.get("scaleFactor"),
                 "metadata": {"vendor": item.get("vendor"), "serial": item.get("serial")}}
                for item in inverters]
        with self.engine.begin() as conn:
            upsert(conn, sites, [site])
            upsert(conn, devices, rows)
        log.info("%s: %s, %d inverters", key, site["name"], len(rows))

    def _tariff(self, key: str, info: dict) -> float | None:
        """Price per kWh: from .env if given, else worked out from VCOM revenue."""
        if key in self.settings.tariffs:
            return self.settings.tariffs[key]
        zone = ZoneInfo(info["timezone"]["name"])
        today = self._now().astimezone(zone).date()
        span = {"from_": local_midnight(today - timedelta(days=30), zone).isoformat(),
                "to": local_midnight(today, zone).isoformat(), "resolution": "day"}
        base = f"systems/{key}/basics/abbreviations"
        if "REV_1" not in self.client.get(base):
            return None
        totals = []
        for name in ("REV_1", "E_Z_EVU"):
            data = self.client.get(f"{base}/{name}/measurements", **span)
            points = data.get(name) or [] if isinstance(data, dict) else []
            totals.append(sum(point["value"] or 0 for point in points))
        revenue, energy = totals
        return round(revenue / energy, 4) if revenue and energy else None

    def _sites(self) -> list:
        with self.engine.begin() as conn:
            return conn.execute(select(sites).where(sites.c.source == SOURCE)
                                .order_by(sites.c.system_key)).all()

    # --- 5 and 15-minute readings --------------------------------------------

    def load_range(self, site, start: datetime, end: datetime, job: str) -> int:
        """Load up to 24 hours for one site and record the run."""
        zone = ZoneInfo(site.timezone)
        with self.engine.begin() as conn:
            run_id = conn.execute(insert(ingestion_runs).values(
                source=SOURCE, job=job, system_key=site.system_key, range_start=start,
                range_end=end, status="running").returning(ingestion_runs.c.id)).scalar_one()
        try:
            data = self.client.get(
                f"systems/{site.system_key}/bulk/measurements", resolution=RESOLUTION,
                from_=start.astimezone(zone).isoformat(timespec="seconds"),
                to=end.astimezone(zone).isoformat(timespec="seconds"),
                abbreviations=MEASUREMENTS, includeInterval=1)
            rows = parse_bulk(site.system_key, data, RESOLUTION)
            with self.engine.begin() as conn:
                count = upsert(conn, measurements, rows)
                basics = data.get("basics") or {}
                seconds = next((v["INTERVAL"] for v in basics.values() if v.get("INTERVAL")), None)
                if seconds:
                    conn.execute(self._update_site(site).values(interval_seconds=int(seconds)))
                self._finish_run(conn, run_id, "ok", rows=count)
            return count
        except Exception as error:
            with self.engine.begin() as conn:
                self._finish_run(conn, run_id, "failed",
                                 error=f"{type(error).__name__}: {error}"[:500])
            raise

    def backfill(self, days: int) -> None:
        """Load the last days, newest first. Finished days are skipped."""
        for site in self._sites():
            zone = ZoneInfo(site.timezone)
            today = self._now().astimezone(zone).date()
            with self.engine.begin() as conn:
                done = set(conn.execute(select(ingestion_runs.c.range_start).where(
                    ingestion_runs.c.source == SOURCE, ingestion_runs.c.status == "ok",
                    ingestion_runs.c.job.in_(["backfill", "recheck"]),
                    ingestion_runs.c.system_key == site.system_key)).scalars())
            total = 0
            for age in range(1, days + 1):
                start = local_midnight(today - timedelta(days=age), zone)
                if start in done:
                    continue
                total += self._try_load(site, start, start + BULK_SPAN - timedelta(seconds=1),
                                        "backfill")
            log.info("%s: backfill finished, %s values", site.system_key, f"{total:,}")
        self._log_usage()

    def recheck(self, days: int = 3) -> None:
        """Load the last full days again, in case a site sent data late."""
        for site in self._sites():
            zone = ZoneInfo(site.timezone)
            today = self._now().astimezone(zone).date()
            for age in range(1, days + 1):
                start = local_midnight(today - timedelta(days=age), zone)
                self._try_load(site, start, start + BULK_SPAN - timedelta(seconds=1), "recheck")
        self._log_usage()

    def update_live(self) -> None:
        now = self._now()
        for site in self._sites():
            with self.engine.begin() as conn:
                last_end = conn.execute(select(func.max(ingestion_runs.c.range_end)).where(
                    ingestion_runs.c.source == SOURCE, ingestion_runs.c.status == "ok",
                    ingestion_runs.c.system_key == site.system_key)).scalar()
            start = min(last_end or now, now) - OVERLAP
            start = max(start, now - timedelta(days=self.settings.backfill_days))
            while start < now:
                end = min(start + BULK_SPAN, now)
                try:
                    self.load_range(site, start, end, "live")
                except STOP_ERRORS:
                    raise
                except VcomError as error:
                    log.warning("%s: %s", site.system_key, error)
                    break  # keep the gap, so the next run tries it again
                start = end
            self._update_last_data(site)
        self._log_usage()

    def _try_load(self, site, start: datetime, end: datetime, job: str) -> int:
        try:
            return self.load_range(site, start, end, job)
        except STOP_ERRORS:
            raise
        except VcomError as error:
            log.warning("%s %s: %s", site.system_key, start.date(), error)
            return 0

    def _update_last_data(self, site) -> None:
        try:
            answer = self.client.get(f"systems/{site.system_key}/technical-data/last-data-input")
        except STOP_ERRORS:
            raise
        except VcomError as error:
            log.warning("%s: %s", site.system_key, error)
            return
        stamp = answer.get("timestamp")
        with self.engine.begin() as conn:
            conn.execute(self._update_site(site).values(
                last_data_at=datetime.fromisoformat(stamp) if stamp else None,
                checked_at=self._now()))

    # --- Daily totals --------------------------------------------------------

    def update_daily(self, start: date, end: date) -> int:
        """Load daily totals for all sites, both days included."""
        known = {site.system_key: site for site in self._sites()}
        count = 0
        while start <= end:
            stop = min(start + DAILY_SPAN, end)
            rows = []
            zone = ZoneInfo(self.settings.portfolio_timezone)
            span = {"from_": local_midnight(start, zone).isoformat(),
                    "to": (local_midnight(stop + timedelta(days=1), zone)
                           - timedelta(seconds=1)).isoformat(),
                    "resolution": "day"}
            for name in PORTFOLIO_TOTALS:
                for item in self.client.get(f"systems/abbreviations/{name}/measurements", **span):
                    if item["systemKey"] in known:
                        rows += self._daily_rows(item["systemKey"], name, item.get(name))
            for key in known:
                try:
                    points = self.client.get(f"systems/{key}/satellite/irradiance", **span)
                    rows += self._daily_rows(key, SATELLITE, points)
                except STOP_ERRORS:
                    raise
                except VcomError as error:
                    log.warning("%s satellite: %s", key, error)
            with self.engine.begin() as conn:
                count += upsert(conn, daily_totals, rows)
            start = stop + timedelta(days=1)
        self._log_usage()
        return count

    @staticmethod
    def _daily_rows(key: str, name: str, points: list | None) -> list[dict]:
        # The first ten characters are the site's local date.
        return [{"source": SOURCE, "system_key": key, "abbreviation": name,
                 "day": date.fromisoformat(point["timestamp"][:10]), "value": point["value"]}
                for point in points or [] if point["value"] is not None]

    def backfill_daily(self) -> None:
        """Load daily totals since the first year with energy in VCOM."""
        zone = ZoneInfo(self.settings.portfolio_timezone)
        today = self._now().astimezone(zone).date()
        yearly = self.client.get(
            "systems/abbreviations/E_Z_EVU/measurements", resolution="year",
            from_=local_midnight(date(2010, 1, 1), zone).isoformat(),
            to=local_midnight(today, zone).isoformat())
        years = [int(point["timestamp"][:4]) for item in yearly
                 for point in item.get("E_Z_EVU") or [] if point["value"]]
        first = date(min(years, default=today.year), 1, 1)
        log.info("Daily totals since %s: %s values", first, f"{self.update_daily(first, today):,}")

    def update_recent_daily(self, days: int = 3) -> None:
        """Load the last days again, going further back if some are missing."""
        today = self._now().astimezone(ZoneInfo(self.settings.portfolio_timezone)).date()
        with self.engine.begin() as conn:
            newest = conn.execute(select(func.max(daily_totals.c.day)).where(
                daily_totals.c.source == SOURCE)).scalar()
        self.update_daily(min(newest or today, today) - timedelta(days=days), today)

    def update_expected(self) -> None:
        """VCOM's simulated monthly yield. Only some sites have one (others return 0)."""
        for site in self._sites():
            zone = ZoneInfo(site.timezone)
            year = self._now().astimezone(zone).year
            try:
                points = self.client.get(
                    f"systems/{site.system_key}/forecasts/yield/specific-energy",
                    from_=local_midnight(date(year, 1, 1), zone).isoformat(),
                    to=(local_midnight(date(year + 1, 1, 1), zone)
                        - timedelta(seconds=1)).isoformat())
            except STOP_ERRORS:
                raise
            except VcomError as error:
                log.warning("%s expected yield: %s", site.system_key, error)
                continue
            rows = [{"source": SOURCE, "system_key": site.system_key,
                     "month": date.fromisoformat(point["timestamp"][:10]),
                     "kwh": point["value"] * site.kwp}
                    for point in points if point["value"]]
            with self.engine.begin() as conn:
                upsert(conn, monthly_expected, rows)
        self._log_usage()

    # --- Housekeeping --------------------------------------------------------

    def refresh_analytics(self) -> None:
        with self.engine.begin() as conn:
            for view in ("inverter_daily", "site_readings_daily", "site_daily"):
                conn.execute(text(f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view}"))

    def prune_runs(self, days: int = 30) -> None:
        """Delete old log rows of the 5-minute job. No plant data is deleted."""
        with self.engine.begin() as conn:
            conn.execute(ingestion_runs.delete().where(
                ingestion_runs.c.job == "live",
                ingestion_runs.c.started_at < self._now() - timedelta(days=days)))

    def _update_site(self, site):
        return update(sites).where(sites.c.source == site.source,
                                   sites.c.system_key == site.system_key)

    def _finish_run(self, conn, run_id: int, status: str, rows: int = 0,
                    error: str | None = None) -> None:
        conn.execute(update(ingestion_runs).where(ingestion_runs.c.id == run_id).values(
            status=status, rows_written=rows, error=error, finished_at=func.now()))

    def _log_usage(self) -> None:
        new_calls = self.client.calls_made - self._calls_logged
        with self.engine.begin() as conn:
            log_api_usage(conn, SOURCE, new_calls, self.client.limit_day,
                          self.client.remaining_day)
        self._calls_logged = self.client.calls_made
