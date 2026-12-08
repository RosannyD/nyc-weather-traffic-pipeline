"""Data-quality report across the raw, clean and merged layers.

    python -m src.etl.quality_checks

Prints and saves reports/quality_report.txt:
  1. rows in every table
  2. weather cleaning results (duplicates, out-of-range values, imputed hours)
  3. traffic readings kept vs dropped, per borough
  4. sensor health: % valid readings per borough per month, and links that went dark
  5. traffic coverage: missing hours (feed outages) and low-coverage hours
  6. merged table: hours with both weather and traffic, by borough and winter
  7. last 15 pipeline steps
"""

import argparse
import io
from contextlib import redirect_stdout

import pandas as pd
from sqlalchemy import text

from src.etl.db import ROOT, get_engine

TABLES = ["raw_weather_hourly", "raw_traffic_link_hourly", "traffic_links", "weather_hourly",
          "traffic_link_baseline", "traffic_hourly", "merged_hourly"]


def q(engine, sql: str) -> pd.DataFrame:
    return pd.read_sql(text(sql), engine)


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def table_counts(engine):
    section("1. ROWS PER TABLE")
    rows = [{"table": t, "rows": int(q(engine, f"SELECT COUNT(*) AS n FROM {t}")["n"].iloc[0])} for t in TABLES]
    print(pd.DataFrame(rows).to_string(index=False))


def weather_cleaning(engine):
    section("2. WEATHER CLEANING (latest clean_weather run)")
    df = q(engine, "SELECT rows_in, rows_out, message FROM etl_runs WHERE step='clean_weather' "
                   "AND status='ok' ORDER BY run_id DESC LIMIT 1")
    print(df.to_string(index=False) if not df.empty else "clean_weather hasn't run yet")
    df = q(engine, """SELECT borough, MIN(hour_nyc) AS first_hour, MAX(hour_nyc) AS last_hour,
                             COUNT(*) AS hours, SUM(is_imputed) AS imputed,
                             SUM(temp_f IS NULL) AS temp_missing
                      FROM weather_hourly GROUP BY borough""")
    print(df.to_string(index=False))


def traffic_drop_reasons(engine):
    section("3. TRAFFIC READINGS: KEPT VS DROPPED")
    df = q(engine, """SELECT l.borough,
                             SUM(r.readings_total)                          AS readings,
                             SUM(r.readings_total - r.readings_status_ok)   AS dropped_bad_status,
                             SUM(r.readings_status_ok - r.readings_valid)   AS dropped_bad_value,
                             SUM(r.readings_valid)                          AS kept_valid
                      FROM raw_traffic_link_hourly r JOIN traffic_links l ON l.link_id = r.link_id
                      GROUP BY l.borough ORDER BY l.borough""")
    if df.empty:
        print("no traffic loaded yet")
        return
    df["valid_pct"] = (100 * df["kept_valid"] / df["readings"]).round(1)
    print(df.to_string(index=False))
    print("bad_status = DOT flagged the reading (status -101); bad_value = speed 0 or > 80 mph, or no travel time")


def sensor_health(engine):
    section("4. SENSOR HEALTH")
    df = q(engine, """SELECT l.borough, DATE_FORMAT(r.hour_nyc, '%Y-%m') AS month,
                             ROUND(100 * SUM(r.readings_valid) / SUM(r.readings_total)) AS valid_pct,
                             COUNT(DISTINCT CASE WHEN r.readings_valid > 0 THEN r.link_id END) AS working_links
                      FROM raw_traffic_link_hourly r JOIN traffic_links l ON l.link_id = r.link_id
                      GROUP BY l.borough, month""")
    if df.empty:
        return
    with pd.option_context("display.width", 250, "display.max_columns", 40):
        print("% of readings valid, by borough and month:")
        print(df.pivot_table(index="borough", columns="month", values="valid_pct").fillna(-1)
                .astype(int).replace(-1, "").to_string())
        print("\nLinks with at least one valid reading, by borough and month:")
        print(df.pivot_table(index="borough", columns="month", values="working_links").fillna(0)
                .astype(int).to_string())
    dark = q(engine, """SELECT l.borough, l.link_name,
                               ROUND(100 * SUM(r.readings_valid) / SUM(r.readings_total)) AS valid_pct_last_30_days
                        FROM raw_traffic_link_hourly r JOIN traffic_links l ON l.link_id = r.link_id
                        WHERE r.hour_nyc >= (SELECT MAX(hour_nyc) FROM raw_traffic_link_hourly) - INTERVAL 30 DAY
                        GROUP BY l.borough, l.link_name
                        HAVING valid_pct_last_30_days < 10 ORDER BY l.borough, l.link_name""")
    print(f"\nLinks under 10% valid in the last 30 loaded days: {len(dark)}")
    if not dark.empty:
        print(dark.to_string(index=False))
    print("speed_index compares each link with its own typical speed, so dark links don't skew it.")


def traffic_coverage(engine):
    section("5. TRAFFIC COVERAGE PER BOROUGH")
    df = q(engine, """SELECT borough, MIN(hour_nyc) AS first_hour, MAX(hour_nyc) AS last_hour,
                             COUNT(*) AS hours_with_data, SUM(low_coverage) AS low_coverage_hours,
                             ROUND(AVG(links_reporting), 1) AS avg_links
                      FROM traffic_hourly GROUP BY borough""")
    print(df.to_string(index=False) if not df.empty else "traffic_hourly is empty")
    gaps = q(engine, """SELECT m.borough, m.winter_season,
                               SUM(m.avg_speed_mph IS NULL) AS hours_without_traffic,
                               COUNT(*) AS hours_in_season
                        FROM merged_hourly m
                        WHERE m.winter_season IS NOT NULL
                          AND m.borough IN (SELECT DISTINCT borough FROM traffic_hourly)
                        GROUP BY m.borough, m.winter_season ORDER BY m.borough, m.winter_season""")
    if not gaps.empty:
        print("\nWinter hours with no traffic at all (feed outages, or seasons not downloaded):")
        print(gaps.to_string(index=False))


def merged_overlap(engine):
    section("6. MERGED: HOURS USABLE FOR ANALYSIS (weather + traffic, not low coverage)")
    df = q(engine, """SELECT borough, COALESCE(winter_season, 'outside Dec-Feb') AS season,
                             COUNT(speed_anomaly_pct) AS usable_hours,
                             SUM(speed_anomaly_pct IS NOT NULL AND freezing_flag = 1) AS freezing_hours,
                             SUM(speed_anomaly_pct IS NOT NULL AND weather_condition = 'snow') AS snow_hours
                      FROM merged_hourly GROUP BY borough, season HAVING usable_hours > 0
                      ORDER BY borough, season""")
    print(df.to_string(index=False) if not df.empty else "no hours with both weather and traffic yet")


def recent_runs(engine):
    section("7. LAST 15 PIPELINE STEPS")
    df = q(engine, "SELECT run_id, step, params, rows_in, rows_out, status, message, started_at "
                   "FROM etl_runs ORDER BY run_id DESC LIMIT 15")
    with pd.option_context("display.max_colwidth", 70, "display.width", 250):
        print(df.to_string(index=False) if not df.empty else "no runs yet")


def main(argv=None) -> None:
    argparse.ArgumentParser(description=__doc__,
                            formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    engine = get_engine()
    buf = io.StringIO()
    with redirect_stdout(buf):
        for fn in (table_counts, weather_cleaning, traffic_drop_reasons, sensor_health,
                   traffic_coverage, merged_overlap, recent_runs):
            fn(engine)
    report = buf.getvalue()
    print(report)
    out = ROOT / "reports" / "quality_report.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report)
    print(f"Saved to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
