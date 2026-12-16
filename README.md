# ALEC solar dashboard

Collects data for our solar systems from the meteocontrol VCOM API, stores it in a local
PostgreSQL database, and shows it in a dashboard with analytics and alerts.

## Daily use

Double-click `start-solar.bat`. It opens two windows: the **collector**, which loads new data
every 5 minutes, and the **dashboard**, at <http://localhost:8501>. Close a window to stop it.

Data is only collected while the collector runs and the PC is awake. After a break it loads what
it missed, up to `BACKFILL_DAYS`.

## How it works

```
VCOM API --(read-only)--> collector --> PostgreSQL --> SQL views --> dashboard
```

- `solar/config.py` reads settings from `.env`.
- `solar/vcom/` talks to VCOM. It can only read: its one POST request is the login.
- `solar/collector.py` copies data into the database; `solar/scheduler.py` decides when.
- `solar/db/` defines the tables and writes to them.
- `migrations/` holds every change to the tables, and the SQL views with the analytics.
- `dashboard/` is the Streamlit dashboard. It only reads from the database. `drill.py` holds the
  drill-downs, `explain.py` the step-by-step calculations, and `maps.py` the maps. The background
  of the maps is loaded from CARTO over the internet; everything else works offline.

| When | What the collector does |
|---|---|
| Every 5 minutes | Loads the last hour of readings for each site |
| Every hour | Updates daily totals and the analytics |
| Every night at 00:40 | Reloads sites, tariffs and the last 3 days, then saves a backup |

## Setup on Windows

Needs Python 3.12 or newer and PostgreSQL running on this PC.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
copy .env.example .env                           # then fill in the VCOM settings
.venv\Scripts\python scripts\setup_local_db.py   # creates the 'solar' database
.venv\Scripts\alembic upgrade head               # creates the tables
.venv\Scripts\solar backfill                     # loads history, about 15 minutes
```

Only run `setup_local_db.py` for a first setup: it gives the database login a new password and
updates `.env`.

## Commands

Run these as `.venv\Scripts\solar <command>`.

| Command | What it does |
|---|---|
| `run` | Keeps the data up to date until you press Ctrl+C |
| `backfill` | Loads 90 days of detailed data and all daily totals. Safe to stop and repeat |
| `backfill --days 365` | The same, with more detailed history |
| `update` | Loads the newest data once |
| `sync-sites` | Reloads sites, inverters and tariffs, for example after changing `TARIFFS` |
| `backup` | Saves a copy of the database |
| `check-systems` | Shows what each system returned yesterday |
| `db-size` | Shows the database size |

Run the tests with `.venv\Scripts\python -m pytest`. They never contact VCOM.

## How the analytics work

- **Expected energy** = site size × sunlight × what the site normally produces for that sunlight.
  *Sunlight* is the middle satellite value of all sites, because the sites are close together and
  their own sensors aren't all reliable. *Normally* is the site's middle value over the last year.
- **Lost energy** is the difference, counted only on days at least 10% below expected. It is an
  estimate. **Lost AED** = lost energy × tariff.
- **Inverters** are compared by daily kWh per kWp with the middle inverter of their site.
- **Trends** show whether output for the same sunlight is slowly falling, a sign of dust.
- **Data quality** shows missing readings and sensors that disagree with the satellite.

The SQL is in `migrations/versions/0002_analytics.py`, with a comment above each view.

## Backups

Backups go to the `backups` folder, or to `BACKUP_DIR` in `.env`. Another drive is safer. The
newest 14 are kept. To restore one into an empty `solar` database:

```powershell
& "C:\Program Files\PostgreSQL\13\bin\pg_restore.exe" -h localhost -U solar_app -d solar backups\solar-....dump
```

## Tables (schema `solar`)

| Table | Contents |
|---|---|
| `sites` | One row per solar system |
| `devices` | Inverters, with the panel power connected to each |
| `measurements` | One row per value. `device_id = 'system'` means the whole site |
| `daily_totals` | One row per site, measure and local day |
| `api_usage_log` | Our API calls per day, and the calls left on the shared key |
| `monthly_expected` | VCOM's simulated energy per month, where a site has one |
| `ingestion_runs` | What was loaded and when, so loading can resume |

Every table has a `source` column (`vcom` for now) so other platforms can be added. Loading the
same data twice updates the existing rows instead of duplicating them.

## Solar terms

| VCOM name | Meaning | Unit |
|---|---|---|
| `E_Z_EVU` | Energy produced by the site, per interval | kWh |
| `G_M0` | Sunlight hitting the panels (irradiance) | W/m² |
| `P_AC` | Inverter output power | W (not kW) |
| `E_INT` | Energy produced by one inverter, per interval | kWh |
| `REV_1` | Revenue; only Dubai Science Park has it | AED |
| `PR` | Performance ratio: actual output compared with what the sunlight allowed | % |
| `VFG` | Availability: share of time the system was able to produce | % |

- **kWp** is the size of a system: its panels' rated power.
- **kWh/kWp** is energy divided by size, which makes large and small systems comparable.

## Good to know

- Times are stored in UTC. Sites are in Asia/Dubai (UTC+4), so a Dubai day starts at 20:00 UTC.
- Sites report every 5 minutes, except Labour Camp 11 and 12, which report every 15.
- The API key is shared. The client makes at most 60 calls a minute and stops when 20,000 calls
  are left for the day. Both limits can be changed in `.env`.
- This VCOM account has no access to alarms, tickets or the solar forecast. The alerts are our own.
- Only Dubai Science Park has a tariff in VCOM (0.44 AED/kWh). Add the others with `TARIFFS` in
  `.env`, then run `solar sync-sites`.
- The dashboard can only be opened on this PC.
- Never commit `.env`: it holds the passwords.
