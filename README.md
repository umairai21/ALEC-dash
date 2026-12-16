# ALEC solar dashboard

Collects data for our solar systems from the meteocontrol VCOM API, stores it in a local
PostgreSQL database, and will show it in a dashboard.

**Status:** the foundation is ready (API client, database tables, tests). Loading data, the
dashboard and the analytics come next.

## How it works

```
VCOM API  --(read-only)-->  solar/vcom  -->  PostgreSQL  -->  dashboard (later)
```

- `solar/config.py` reads settings from `.env`.
- `solar/vcom/client.py` talks to VCOM. It can only read: its one POST request is the login.
- `solar/vcom/bulk.py` turns VCOM answers into table rows.
- `solar/db/models.py` defines the tables, `solar/db/store.py` writes to them.
- `migrations/` holds the history of table changes (Alembic).

## Setup on Windows

Needs Python 3.12 or newer and PostgreSQL running on this PC.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
copy .env.example .env                           # then fill in the VCOM settings
.venv\Scripts\python scripts\setup_local_db.py   # creates the 'solar' database
.venv\Scripts\alembic upgrade head               # creates the tables
```

Only run `setup_local_db.py` for a first setup: it gives the database login a new password and
updates `.env`.

## Commands

| Command | What it does |
|---|---|
| `.venv\Scripts\solar check-systems` | Shows what each system returned yesterday. Saves only the API call count. |
| `.venv\Scripts\solar db-size` | Shows the database size |
| `.venv\Scripts\python -m pytest` | Runs the tests, without contacting VCOM |

## Tables (schema `solar`)

| Table | Contents |
|---|---|
| `sites` | One row per solar system |
| `devices` | Inverters, with the panel power connected to each |
| `measurements` | One row per value. `device_id = 'system'` means the whole site |
| `daily_totals` | One row per site, measure and local day |
| `api_usage_log` | Our API calls per day, and the calls left on the shared key |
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
- This VCOM account has no access to alarms, tickets or the solar forecast.
- Never commit `.env`: it holds the passwords.
