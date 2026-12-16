"""live status columns, expected yield and analytics views

Names are written without a schema: upgrade() and the tests choose it with
search_path.
"""

import sqlalchemy as sa
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

VIEWS = [
    # Height of the sun above the horizon in degrees, accurate to a few degrees.
    """
    CREATE FUNCTION sun_elevation(moment timestamptz, lat float8, lon float8)
    RETURNS float8 LANGUAGE sql STABLE AS $$
        SELECT degrees(asin(sin(radians(lat)) * sin(tilt)
                            + cos(radians(lat)) * cos(tilt) * cos(turn)))
        FROM (SELECT
            radians(-23.44 * cos(radians(360.0 / 365
                * (extract(doy FROM moment AT TIME ZONE 'UTC') + 10)))) AS tilt,
            radians(15 * (extract(epoch FROM (moment AT TIME ZONE 'UTC')::time) / 3600
                + lon / 15 - 12)) AS turn) AS angles
    $$
    """,

    # Energy and number of readings per inverter and local day.
    """
    CREATE MATERIALIZED VIEW inverter_daily AS
    SELECT m.source, m.system_key, m.device_id,
           (m.timestamp_utc AT TIME ZONE s.timezone)::date AS day,
           sum(m.value) FILTER (WHERE m.abbreviation = 'E_INT') AS energy_kwh,
           count(*) FILTER (WHERE m.abbreviation = 'P_AC') AS power_readings
    FROM measurements m
    JOIN sites s USING (source, system_key)
    WHERE m.abbreviation IN ('E_INT', 'P_AC') AND m.device_id <> 'system'
      AND m.resolution = 'interval'
    GROUP BY 1, 2, 3, 4
    """,
    "CREATE UNIQUE INDEX uq_inverter_daily ON inverter_daily (source, system_key, device_id, day)",

    # Number of site energy readings per local day, for the data quality check.
    """
    CREATE MATERIALIZED VIEW site_readings_daily AS
    SELECT m.source, m.system_key,
           (m.timestamp_utc AT TIME ZONE s.timezone)::date AS day,
           count(*) AS energy_readings
    FROM measurements m
    JOIN sites s USING (source, system_key)
    WHERE m.abbreviation = 'E_Z_EVU' AND m.device_id = 'system' AND m.resolution = 'interval'
    GROUP BY 1, 2, 3
    """,
    "CREATE UNIQUE INDEX uq_site_readings_daily ON site_readings_daily (source, system_key, day)",

    # The sites are close together, so the middle satellite value of all sites is
    # a fair, sensor-independent measure of each day's sunlight.
    """
    CREATE VIEW reference_sunlight AS
    SELECT day, percentile_cont(0.5) WITHIN GROUP (ORDER BY value) / 1000 AS kwh_m2
    FROM daily_totals
    WHERE abbreviation = 'SAT_IRRADIATION' AND value > 0
    GROUP BY day
    """,

    # One row per site and finished day, from the first day with energy. Stored, because the
    # views below use it several times.
    """
    CREATE MATERIALIZED VIEW site_daily AS
    WITH totals AS (
        SELECT source, system_key, day,
               max(value) FILTER (WHERE abbreviation = 'E_Z_EVU') AS energy_kwh,
               max(value) FILTER (WHERE abbreviation = 'PR') AS pr,
               max(value) FILTER (WHERE abbreviation = 'VFG') AS availability,
               max(value) FILTER (WHERE abbreviation = 'CO2') AS co2_kg,
               max(value) FILTER (WHERE abbreviation = 'G_M') / 1000 AS sensor_kwh_m2
        FROM daily_totals GROUP BY 1, 2, 3
    ), first_day AS (
        SELECT source, system_key, min(day) AS day
        FROM totals WHERE energy_kwh > 0 GROUP BY 1, 2
    )
    SELECT t.source, t.system_key, s.name, s.kwp, t.day,
           t.energy_kwh, t.energy_kwh / s.kwp AS specific_yield,
           t.pr, t.availability, t.co2_kg, t.sensor_kwh_m2,
           r.kwh_m2 AS sunlight_kwh_m2,
           t.energy_kwh / nullif(s.kwp * r.kwh_m2, 0) AS output_ratio,
           t.sensor_kwh_m2 / nullif(r.kwh_m2, 0) AS sensor_ratio,
           t.energy_kwh * s.tariff::float8 AS saved_aed,
           (100.0 * q.energy_readings * s.interval_seconds / 86400)::float8 AS completeness_pct
    FROM totals t
    JOIN sites s USING (source, system_key)
    JOIN first_day f ON f.source = t.source AND f.system_key = t.system_key AND t.day >= f.day
    LEFT JOIN reference_sunlight r ON r.day = t.day
    LEFT JOIN site_readings_daily q
           ON q.source = t.source AND q.system_key = t.system_key AND q.day = t.day
    WHERE t.day < (now() AT TIME ZONE s.timezone)::date
    """,
    "CREATE UNIQUE INDEX uq_site_daily ON site_daily (source, system_key, day)",

    # How much each site normally produces for a given amount of sunlight.
    """
    CREATE VIEW site_reference AS
    SELECT source, system_key,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY output_ratio) AS normal_ratio,
           count(*) AS days_used
    FROM site_daily
    WHERE output_ratio IS NOT NULL AND day >= current_date - 365
    GROUP BY 1, 2
    HAVING count(*) >= 30
    """,

    # Expected energy, and lost energy on days at least 10% below expected.
    """
    CREATE VIEW site_losses AS
    SELECT e.*, CASE WHEN e.energy_kwh < 0.9 * e.expected_kwh
                     THEN e.expected_kwh - e.energy_kwh ELSE 0 END AS lost_kwh,
           CASE WHEN e.energy_kwh < 0.9 * e.expected_kwh
                THEN e.expected_kwh - e.energy_kwh ELSE 0 END * s.tariff::float8 AS lost_aed
    FROM (
        SELECT d.source, d.system_key, d.name, d.day, d.energy_kwh,
               d.kwp * d.sunlight_kwh_m2 * r.normal_ratio AS expected_kwh
        FROM site_daily d JOIN site_reference r USING (source, system_key)
        WHERE d.energy_kwh IS NOT NULL AND d.sunlight_kwh_m2 IS NOT NULL
    ) e
    JOIN sites s USING (source, system_key)
    """,

    # Each inverter over the last 7 full days, compared with its site's median.
    # Days on which it hardly reported are left out of its average.
    """
    CREATE VIEW inverter_performance AS
    WITH week AS (
        SELECT d.source, d.system_key, d.device_id, d.name, d.model, d.kwp,
               s.name AS site_name,
               avg(i.energy_kwh) FILTER (WHERE i.power_readings >= 0.5 * q.energy_readings)
                   / nullif(d.kwp, 0) AS daily_yield,
               coalesce(sum(i.power_readings) FILTER (WHERE i.day = t.today - 1), 0)
                   AS readings_yesterday
        FROM devices d
        JOIN sites s USING (source, system_key)
        CROSS JOIN LATERAL (SELECT (now() AT TIME ZONE s.timezone)::date AS today) t
        LEFT JOIN inverter_daily i
               ON i.source = d.source AND i.system_key = d.system_key
              AND i.device_id = d.device_id AND i.day BETWEEN t.today - 7 AND t.today - 1
        LEFT JOIN site_readings_daily q
               ON q.source = i.source AND q.system_key = i.system_key AND q.day = i.day
        WHERE d.type = 'inverter'
        GROUP BY 1, 2, 3, 4, 5, 6, 7
    ), medians AS (
        SELECT source, system_key, count(*) AS inverters,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY daily_yield) AS median_yield
        FROM week WHERE daily_yield > 0 GROUP BY 1, 2
    ), site_yesterday AS (
        SELECT q.source, q.system_key, q.day, q.energy_readings
        FROM site_readings_daily q JOIN sites s USING (source, system_key)
        WHERE q.day = (now() AT TIME ZONE s.timezone)::date - 1
    ), last_energy AS (
        SELECT source, system_key, device_id, max(day) AS last_energy_day
        FROM inverter_daily WHERE energy_kwh > 0 GROUP BY 1, 2, 3
    )
    SELECT w.source, w.system_key, w.site_name, w.device_id, w.name, w.model, w.kwp,
           w.daily_yield, m.median_yield, l.last_energy_day,
           CASE WHEN m.inverters > 1
                THEN 100 * w.daily_yield / nullif(m.median_yield, 0) END
               AS pct_of_median,
           CASE WHEN y.energy_readings IS NULL THEN 'Unknown'
                WHEN w.readings_yesterday < 0.1 * y.energy_readings
                     AND l.last_energy_day > y.day THEN 'Back today'
                WHEN w.readings_yesterday < 0.1 * y.energy_readings THEN 'No data'
                WHEN m.inverters > 1 AND w.daily_yield < 0.9 * m.median_yield
                    THEN 'Low'
                ELSE 'OK' END AS status
    FROM week w
    LEFT JOIN medians m USING (source, system_key)
    LEFT JOIN site_yesterday y USING (source, system_key)
    LEFT JOIN last_energy l USING (source, system_key, device_id)
    """,

    # Slow changes over the last 60 days, ignoring days with outages. A falling
    # output ratio is a sign of dust; a falling sensor ratio, of a sensor problem.
    """
    CREATE VIEW site_trends AS
    SELECT source, system_key, name, count(*) AS days_used,
           100 * 30 * regr_slope(output_ratio, day - date '2020-01-01')
               / nullif(avg(output_ratio), 0) AS output_pct_per_month,
           100 * 30 * regr_slope(sensor_ratio, day - date '2020-01-01')
               / nullif(avg(sensor_ratio), 0) AS sensor_pct_per_month
    FROM site_daily
    WHERE day >= current_date - 60 AND output_ratio IS NOT NULL
      AND coalesce(availability, 100) >= 99
    GROUP BY 1, 2, 3
    HAVING count(*) >= 20
    """,

    # Current state of each site.
    """
    CREATE VIEW site_now AS
    SELECT s.source, s.system_key, s.name, s.kwp, s.timezone, s.tariff::float8 AS tariff,
           s.last_data_at, s.checked_at,
           extract(epoch FROM now() - s.last_data_at) / 60 AS data_age_minutes,
           CASE WHEN s.checked_at IS NULL OR s.checked_at < now() - interval '20 minutes'
                    THEN 'Unknown'
                WHEN s.last_data_at >= now() - interval '30 minutes' THEN 'Online'
                WHEN s.last_data_at >= now() - interval '2 hours' THEN 'Delayed'
                ELSE 'Offline' END AS status,
           coalesce(sun_elevation(now(), s.latitude, s.longitude) > 10, true) AS is_daylight,
           p.timestamp_utc AS power_at,
           CASE WHEN p.timestamp_utc >= now() - interval '90 minutes'
                THEN p.value * 3600 / s.interval_seconds END AS power_kw,
           g.value AS irradiance,
           coalesce(today.kwh, 0) AS today_kwh,
           coalesce(past.month_kwh, 0) + coalesce(today.kwh, 0) AS month_kwh,
           coalesce(past.year_kwh, 0) + coalesce(today.kwh, 0) AS year_kwh,
           coalesce(past.total_kwh, 0) + coalesce(today.kwh, 0) AS lifetime_kwh,
           coalesce(past.co2_kg, 0) AS lifetime_co2_kg
    FROM sites s
    CROSS JOIN LATERAL (SELECT (now() AT TIME ZONE s.timezone)::date AS day) t
    LEFT JOIN LATERAL (
        SELECT timestamp_utc, value FROM measurements
        WHERE source = s.source AND system_key = s.system_key AND abbreviation = 'E_Z_EVU'
          AND device_id = 'system' AND resolution = 'interval'
        ORDER BY timestamp_utc DESC LIMIT 1) p ON true
    LEFT JOIN LATERAL (
        SELECT value FROM measurements
        WHERE source = s.source AND system_key = s.system_key AND abbreviation = 'G_M0'
          AND device_id = 'system' AND resolution = 'interval'
          AND timestamp_utc >= now() - interval '90 minutes'
        ORDER BY timestamp_utc DESC LIMIT 1) g ON true
    LEFT JOIN LATERAL (
        SELECT sum(value) AS kwh FROM measurements
        WHERE source = s.source AND system_key = s.system_key AND abbreviation = 'E_Z_EVU'
          AND device_id = 'system' AND resolution = 'interval'
          AND timestamp_utc >= t.day::timestamp AT TIME ZONE s.timezone) today ON true
    LEFT JOIN LATERAL (
        SELECT sum(value) FILTER (WHERE abbreviation = 'E_Z_EVU') AS total_kwh,
               sum(value) FILTER (WHERE abbreviation = 'E_Z_EVU'
                   AND day >= date_trunc('year', t.day::timestamp)) AS year_kwh,
               sum(value) FILTER (WHERE abbreviation = 'E_Z_EVU'
                   AND day >= date_trunc('month', t.day::timestamp)) AS month_kwh,
               sum(value) FILTER (WHERE abbreviation = 'CO2') AS co2_kg
        FROM daily_totals
        WHERE source = s.source AND system_key = s.system_key AND day < t.day) past ON true
    """,

    # Everything that currently needs attention.
    """
    CREATE VIEW alerts AS
    WITH recent AS (
        SELECT m.source, m.system_key, m.device_id, m.abbreviation,
               max(m.value) AS highest, avg(m.value) AS average, count(*) AS readings
        FROM measurements m JOIN site_now n USING (source, system_key)
        WHERE n.status = 'Online' AND m.resolution = 'interval'
          AND m.abbreviation IN ('E_Z_EVU', 'G_M0', 'P_AC')
          AND m.timestamp_utc > n.power_at - interval '45 minutes'
          AND m.timestamp_utc >= now() - interval '2 hours'
        GROUP BY 1, 2, 3, 4
    ), sunny AS (
        SELECT source, system_key, average FROM recent
        WHERE abbreviation = 'G_M0' AND average > 200
    ), last_week AS (
        SELECT d.source, d.system_key, d.name, avg(d.sensor_ratio) AS sensor_ratio,
               avg(d.pr) AS pr
        FROM site_daily d
        WHERE d.day >= current_date - 8
        GROUP BY 1, 2, 3
    ), latest_day AS (
        SELECT DISTINCT ON (source, system_key) * FROM site_losses
        WHERE day >= current_date - 4 ORDER BY source, system_key, day DESC
    )
    SELECT 'critical' AS severity, 'No data' AS kind, system_key, name AS site_name,
           NULL AS device, format('No data for %s minutes in daylight',
                                  round(data_age_minutes::numeric)) AS message
    FROM site_now
    WHERE status IN ('Delayed', 'Offline') AND is_daylight
    UNION ALL
    SELECT 'critical', 'Site at zero', n.system_key, n.name, NULL,
           format('No output although sunlight is %s W/m²', round(y.average::numeric))
    FROM site_now n JOIN sunny y USING (source, system_key)
    JOIN recent e ON e.source = n.source AND e.system_key = n.system_key
                 AND e.abbreviation = 'E_Z_EVU' AND e.highest <= 0
    UNION ALL
    SELECT 'critical', 'Inverter at zero', n.system_key, n.name, d.name,
           format('No output although sunlight is %s W/m²', round(y.average::numeric))
    FROM site_now n JOIN sunny y USING (source, system_key)
    JOIN recent p ON p.source = n.source AND p.system_key = n.system_key
                 AND p.abbreviation = 'P_AC' AND p.highest <= 0
    JOIN devices d ON d.source = p.source AND d.system_key = p.system_key
                  AND d.device_id = p.device_id
    UNION ALL
    SELECT 'critical', 'Inverter not reporting', system_key, site_name, name,
           coalesce('Last energy recorded on ' || to_char(last_energy_day, 'FMDD Mon YYYY'),
                    'No energy recorded in the loaded history')
    FROM inverter_performance WHERE status = 'No data'
    UNION ALL
    SELECT 'warning', 'Weak inverter', system_key, site_name, name,
           format('%s%% of the site''s typical inverter over the last 7 days',
                  round(pct_of_median::numeric))
    FROM inverter_performance WHERE status = 'Low'
    UNION ALL
    SELECT 'warning', 'Low output', system_key, name, NULL,
           format('%s%% of expected energy on %s', round((100 * energy_kwh / expected_kwh)::numeric),
                  to_char(day, 'FMDD Mon'))
    FROM latest_day WHERE energy_kwh < 0.8 * expected_kwh
    UNION ALL
    SELECT 'warning', 'Suspect sunlight sensor', system_key, name, NULL,
           format('Sensor shows %s%% of satellite sunlight; average PR %s%%',
                  round((100 * sensor_ratio)::numeric), round(pr::numeric))
    FROM last_week WHERE pr > 110 OR sensor_ratio NOT BETWEEN 0.6 AND 1.4
    UNION ALL
    SELECT 'warning', 'Missing readings', d.system_key, d.name, NULL,
           format('Only %s%% of readings received on %s', round(d.completeness_pct::numeric),
                  to_char(d.day, 'FMDD Mon'))
    FROM site_daily d JOIN sites s USING (source, system_key)
    WHERE d.day = (now() AT TIME ZONE s.timezone)::date - 1 AND d.completeness_pct < 95
    UNION ALL
    SELECT 'warning', 'Possible dust', system_key, name, NULL,
           format('Output for the same sunlight is falling by %s%% a month',
                  round((-output_pct_per_month)::numeric, 1))
    FROM site_trends WHERE output_pct_per_month < -5
    """,
]


def upgrade() -> None:
    for name, kind in (("latitude", sa.Float()), ("longitude", sa.Float()),
                       ("interval_seconds", sa.Integer()),
                       ("last_data_at", sa.DateTime(timezone=True)),
                       ("checked_at", sa.DateTime(timezone=True))):
        op.add_column("sites", sa.Column(name, kind), schema="solar")
    op.create_table(
        "monthly_expected",
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("system_key", sa.Text(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("kwh", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),
        sa.ForeignKeyConstraint(["source", "system_key"],
                                ["solar.sites.source", "solar.sites.system_key"],
                                name="fk_monthly_expected_sites"),
        sa.PrimaryKeyConstraint("source", "system_key", "month", name="pk_monthly_expected"),
        schema="solar")
    op.execute("SET LOCAL search_path TO solar")
    for statement in VIEWS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("SET LOCAL search_path TO solar")
    for view in ("alerts", "site_now", "site_trends", "inverter_performance", "site_losses",
                 "site_reference"):
        op.execute(f"DROP VIEW {view}")
    op.execute("DROP MATERIALIZED VIEW site_daily")
    op.execute("DROP VIEW reference_sunlight")
    op.execute("DROP MATERIALIZED VIEW site_readings_daily")
    op.execute("DROP MATERIALIZED VIEW inverter_daily")
    op.execute("DROP FUNCTION sun_elevation(timestamptz, float8, float8)")
    op.drop_table("monthly_expected", schema="solar")
    for name in ("checked_at", "last_data_at", "interval_seconds", "longitude", "latitude"):
        op.drop_column("sites", name, schema="solar")
