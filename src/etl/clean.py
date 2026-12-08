"""CLEAN: raw tables -> weather_hourly, traffic_link_baseline, traffic_hourly.

    python -m src.etl.clean            # both
    python -m src.etl.clean weather    # or just one
    python -m src.etl.clean traffic

Weather (pandas):
  * borough names standardised, unknown boroughs dropped
  * timestamps parsed to NYC local hour; duplicate hours dropped
  * impossible values (e.g. temp > 115 F, negative rain) set to NULL
  * missing hours added back; gaps of up to 3 hours interpolated (is_imputed = 1)
  * derived: precip_3h_in, snowfall_6h_in, flags (same thresholds as
    fetch_historical_weather.py) and a single weather_condition label

Traffic (SQL, runs inside MySQL on raw_traffic_link_hourly):
  * valid readings were already counted by extract_traffic.py
    (status = 0, 0 < speed <= 80 mph, travel_time > 0 - the team rule)
  * each link's typical speed = its average valid speed over everything loaded
    (traffic_link_baseline); links with < 50 valid readings are left out of the index
  * per borough-hour: reading counts, links reporting, mean speed, and
    speed_index = mean of (link speed / that link's typical speed), weighted by
    readings. The index stays comparable when sensors go offline, which happens a lot
  * low_coverage = 1 when fewer than MIN_LINKS links report, or when an hour has
    under 40% of the borough's usual valid readings (a partial feed outage)
"""

import argparse

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.etl.db import get_engine, normalize_borough, replace_table, run_log

MIN_LINKS = 3            # Brooklyn only has ~10 links, so this stays low
MIN_LINK_READINGS = 50
THIN_HOUR_SHARE = 0.4   # an hour with < 40% of the borough's usual valid readings = partial outage

RANGES = {  # plausible physical limits; anything outside becomes NULL
    "temp_f": (-30, 115), "feels_like_f": (-60, 130), "humidity_pct": (0, 100),
    "precip_1h_in": (0, 5), "rain_1h_in": (0, 5), "snowfall_1h_in": (0, 10),
    "clouds_pct": (0, 100), "wind_speed_mph": (0, 100), "wind_gust_mph": (0, 150),
}
INTERPOLATE = ["temp_f", "feels_like_f", "humidity_pct", "wind_speed_mph", "wind_gust_mph"]
FILL_ZERO_IF_IMPUTED = ["precip_1h_in", "snowfall_1h_in"]


# ================================================================ weather

def to_nyc_hour(values: pd.Series) -> pd.Series:
    """Timestamp text with or without a UTC offset -> NYC local hour, no offset."""
    s = values.astype(str)
    if s.str.contains(r"[+-]\d{2}:?\d{2}$", regex=True).any():
        t = pd.to_datetime(s, utc=True, errors="coerce").dt.tz_convert("America/New_York").dt.tz_localize(None)
    else:
        t = pd.to_datetime(s, errors="coerce")
    return t.dt.floor("h")


def weather_condition(df: pd.DataFrame) -> pd.Series:
    freezing = df["temp_f"] <= 32
    wet = df["precip_3h_in"] > 0
    snowing = df["snowfall_6h_in"] > 0
    return pd.Series(np.select(
        [snowing, wet & freezing, wet, freezing],
        ["snow", "freezing_precip", "rain", "freezing_dry"],
        default="fair"), index=df.index)


def transform_weather(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    stats = {"rows_in": len(raw)}
    df = raw.drop(columns=["source", "loaded_at"], errors="ignore").copy()
    df["borough"] = normalize_borough(df["borough"])
    stats["unknown_borough"] = int(df["borough"].isna().sum())
    df["hour_nyc"] = to_nyc_hour(df.pop("time_nyc"))
    stats["bad_timestamp"] = int(df["hour_nyc"].isna().sum())
    df = df.dropna(subset=["borough", "hour_nyc"])
    before = len(df)
    df = df.sort_values("hour_nyc").drop_duplicates(subset=["borough", "hour_nyc"], keep="last")
    stats["duplicate_hours"] = before - len(df)

    stats["out_of_range"] = 0
    for col, (lo, hi) in RANGES.items():
        if col in df:
            df[col] = pd.to_numeric(df[col], errors="coerce")
            bad = ~df[col].between(lo, hi) & df[col].notna()
            stats["out_of_range"] += int(bad.sum())
            df.loc[bad, col] = np.nan

    parts = []
    for borough, g in df.groupby("borough"):
        g = g.set_index("hour_nyc").sort_index()
        full = pd.date_range(g.index.min(), g.index.max(), freq="h")
        g = g.reindex(full)
        g.index.name = "hour_nyc"
        g["is_imputed"] = g["borough"].isna().astype(int)
        g["borough"] = borough
        g[INTERPOLATE] = g[INTERPOLATE].interpolate(limit=3, limit_area="inside")
        for c in FILL_ZERO_IF_IMPUTED:
            g.loc[g["is_imputed"] == 1, c] = g.loc[g["is_imputed"] == 1, c].fillna(0)
        g["precip_3h_in"] = g["precip_1h_in"].rolling(3, min_periods=1).sum().round(3)
        g["snowfall_6h_in"] = g["snowfall_1h_in"].rolling(6, min_periods=1).sum().round(3)
        parts.append(g.reset_index())
    out = pd.concat(parts, ignore_index=True)
    stats["hours_imputed"] = int(out["is_imputed"].sum())

    out["freezing_flag"] = (out["temp_f"] <= 32).astype(int)
    out["high_precip_flag"] = (out["precip_3h_in"] >= 0.25).astype(int)
    out["high_wind_flag"] = ((out["wind_speed_mph"] >= 20) | (out["wind_gust_mph"] >= 30)).astype(int)
    out["weather_condition"] = weather_condition(out)

    cols = ["borough", "hour_nyc", "temp_f", "feels_like_f", "humidity_pct", "precip_1h_in",
            "precip_3h_in", "snowfall_1h_in", "snowfall_6h_in", "wind_speed_mph", "wind_gust_mph",
            "freezing_flag", "high_precip_flag", "high_wind_flag", "weather_condition", "is_imputed"]
    stats["rows_out"] = len(out)
    return out[cols], stats


def clean_weather(engine) -> None:
    with run_log(engine, "clean_weather") as run:
        raw = pd.read_sql("SELECT * FROM raw_weather_hourly", engine)
        if raw.empty:
            raise SystemExit("raw_weather_hourly is empty - run extract_weather first")
        clean, stats = transform_weather(raw)
        replace_table(engine, "weather_hourly", clean)
        run["rows_in"], run["rows_out"] = stats["rows_in"], stats["rows_out"]
        run["message"] = ", ".join(f"{k}={v}" for k, v in stats.items() if k not in ("rows_in", "rows_out"))
    print(f"clean_weather: {stats['rows_in']:,} raw -> {stats['rows_out']:,} clean rows ({run['message']})")


# ================================================================ traffic

BASELINE_SQL = """
INSERT INTO traffic_link_baseline (link_id, avg_speed_mph, valid_readings)
SELECT link_id,
       SUM(avg_speed_valid * readings_valid) / SUM(readings_valid),
       SUM(readings_valid)
FROM raw_traffic_link_hourly
WHERE readings_valid > 0
GROUP BY link_id
"""

HOURLY_SQL = f"""
INSERT INTO traffic_hourly (borough, hour_nyc, readings_total, readings_valid, links_reporting,
                            avg_speed_mph, avg_travel_time_s, speed_index, low_coverage)
SELECT
    b.borough,
    r.hour_nyc,
    SUM(r.readings_total)                                                        AS readings_total,
    SUM(r.readings_valid)                                                        AS readings_valid,
    SUM(r.readings_valid > 0)                                                    AS links_reporting,
    ROUND(SUM(r.avg_speed_valid * r.readings_valid) / NULLIF(SUM(r.readings_valid), 0), 2)       AS avg_speed_mph,
    ROUND(SUM(r.avg_travel_time_valid * r.readings_valid) / NULLIF(SUM(r.readings_valid), 0), 1) AS avg_travel_time_s,
    ROUND(SUM(CASE WHEN lb.valid_readings >= {MIN_LINK_READINGS}
                   THEN r.avg_speed_valid / lb.avg_speed_mph * r.readings_valid END)
          / NULLIF(SUM(CASE WHEN lb.valid_readings >= {MIN_LINK_READINGS}
                            THEN r.readings_valid END), 0), 4)                   AS speed_index,
    SUM(r.readings_valid > 0) < {MIN_LINKS}                                      AS low_coverage
FROM raw_traffic_link_hourly r
JOIN traffic_links l               ON l.link_id = r.link_id
JOIN boroughs b                    ON LOWER(b.borough) = LOWER(TRIM(l.borough))
LEFT JOIN traffic_link_baseline lb ON lb.link_id = r.link_id
GROUP BY b.borough, r.hour_nyc
"""


def clean_traffic(engine) -> None:
    with run_log(engine, "clean_traffic") as run:
        with engine.begin() as conn:
            run["rows_in"] = conn.execute(text("SELECT COUNT(*) FROM raw_traffic_link_hourly")).scalar()
            if not run["rows_in"]:
                raise SystemExit("raw_traffic_link_hourly is empty - run extract_traffic first")
            conn.execute(text("DELETE FROM traffic_link_baseline"))
            conn.execute(text(BASELINE_SQL))
            conn.execute(text("DELETE FROM traffic_hourly"))
            conn.execute(text(HOURLY_SQL))
            # partial feed outages: hours with far fewer valid readings than that borough's norm
            typical = conn.execute(text(
                "SELECT borough, AVG(readings_valid) FROM traffic_hourly GROUP BY borough")).fetchall()
            for borough, avg_valid in typical:
                conn.execute(text("UPDATE traffic_hourly SET low_coverage = 1 "
                                  "WHERE borough = :b AND readings_valid < :cut"),
                             {"b": borough, "cut": THIN_HOUR_SHARE * float(avg_valid)})
            run["rows_out"] = conn.execute(text("SELECT COUNT(*) FROM traffic_hourly")).scalar()
            valid = conn.execute(text("SELECT COALESCE(SUM(readings_valid), 0) FROM traffic_hourly")).scalar()
            low = conn.execute(text("SELECT COALESCE(SUM(low_coverage), 0) FROM traffic_hourly")).scalar()
        run["message"] = f"valid_readings={int(valid)}, low_coverage_hours={int(low)}"
    print(f"clean_traffic: {run['rows_in']:,} link-hours -> {run['rows_out']:,} borough-hours "
          f"({int(valid):,} valid readings, {int(low)} low-coverage hours)")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", nargs="?", choices=["weather", "traffic", "all"], default="all")
    args = ap.parse_args(argv)
    engine = get_engine()
    if args.what in ("weather", "all"):
        clean_weather(engine)
    if args.what in ("traffic", "all"):
        clean_traffic(engine)


if __name__ == "__main__":
    main()
