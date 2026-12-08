"""MERGE: weather_hourly + traffic_hourly -> merged_hourly (one row per borough-hour).

    python -m src.etl.merge

Weather is the hourly spine; traffic is LEFT JOINed, so traffic columns are
NULL for hours/boroughs that haven't been loaded. Subway, LIRR and Citi Bike
will be joined here the same way once those parts are in the repo.

Added features:
  * calendar: day_of_week, is_weekday, is_holiday (US federal + Dec 24-Jan 1),
    day_type (workday/offday), is_rush_hour (workdays 07-10 and 16-19, same as
    weather_eda.py), month_num, winter_season ("2024-25" = Dec 2024-Feb 2025)
  * baseline_speed_index: the median speed_index for that borough, day type
    and hour of day in FAIR weather (no precipitation, above freezing)
  * speed_anomaly_pct: how much faster (+) or slower (-) traffic was than that
    baseline. This removes the daily rush-hour cycle, so weather effects aren't
    hidden by it (freezing hours are mostly at night, when roads are empty).
"""

import argparse

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from src.etl.db import get_engine, replace_table, run_log

MIN_BASELINE_HOURS = 5

MERGED_COLS = [
    "borough", "hour_nyc", "day_nyc", "hour_of_day", "day_of_week", "is_weekday", "is_holiday",
    "day_type", "is_rush_hour", "month_num", "winter_season",
    "temp_f", "feels_like_f", "precip_1h_in", "precip_3h_in", "snowfall_1h_in", "snowfall_6h_in",
    "wind_speed_mph", "wind_gust_mph", "freezing_flag", "high_precip_flag", "high_wind_flag",
    "weather_condition", "avg_speed_mph", "speed_index", "links_reporting", "low_coverage",
    "baseline_speed_index", "speed_anomaly_pct",
]


def add_calendar(df: pd.DataFrame) -> pd.DataFrame:
    t = df["hour_nyc"]
    df["day_nyc"] = t.dt.date
    df["hour_of_day"] = t.dt.hour
    df["day_of_week"] = t.dt.dayofweek
    df["is_weekday"] = (df["day_of_week"] < 5).astype(int)

    days = t.dt.normalize()
    fed = USFederalHolidayCalendar().holidays(start=days.min(), end=days.max())
    xmas_break = ((t.dt.month == 12) & (t.dt.day >= 24)) | ((t.dt.month == 1) & (t.dt.day == 1))
    df["is_holiday"] = (days.isin(fed) | xmas_break).astype(int)

    workday = (df["is_weekday"] == 1) & (df["is_holiday"] == 0)
    df["day_type"] = np.where(workday, "workday", "offday")
    rush = df["hour_of_day"].between(7, 10) | df["hour_of_day"].between(16, 19)
    df["is_rush_hour"] = (workday & rush).astype(int)
    df["month_num"] = t.dt.month

    start_year = np.where(t.dt.month == 12, t.dt.year, t.dt.year - 1)
    label = pd.Series(start_year, index=df.index).astype(str) + "-" + \
        pd.Series((start_year + 1) % 100, index=df.index).astype(str).str.zfill(2)
    df["winter_season"] = label.where(t.dt.month.isin([12, 1, 2]))
    return df


def add_anomaly(df: pd.DataFrame) -> pd.DataFrame:
    keys = ["borough", "day_type", "hour_of_day"]
    usable = df["speed_index"].notna() & (df["low_coverage"] != 1)
    fair = usable & (df["weather_condition"] == "fair")

    def median_with_count(mask):
        g = df[mask].groupby(keys)["speed_index"].agg(["median", "count"])
        return g[g["count"] >= MIN_BASELINE_HOURS]["median"]

    base_fair = median_with_count(fair).rename("b_fair")
    base_all = median_with_count(usable).rename("b_all")   # fallback if too few fair hours
    df = df.join(base_fair, on=keys).join(base_all, on=keys)
    df["baseline_speed_index"] = df["b_fair"].fillna(df["b_all"]).round(4)
    anomaly = 100 * (df["speed_index"] / df["baseline_speed_index"] - 1)
    df["speed_anomaly_pct"] = anomaly.where(usable).round(2)
    return df.drop(columns=["b_fair", "b_all"])


def build_merged(weather: pd.DataFrame, traffic: pd.DataFrame) -> pd.DataFrame:
    traffic = traffic[["borough", "hour_nyc", "avg_speed_mph", "speed_index", "links_reporting", "low_coverage"]]
    df = weather.merge(traffic, on=["borough", "hour_nyc"], how="left")
    df["hour_nyc"] = pd.to_datetime(df["hour_nyc"])
    df = add_calendar(df)
    df = add_anomaly(df)
    return df[MERGED_COLS].sort_values(["borough", "hour_nyc"]).reset_index(drop=True)


def main(argv=None) -> None:
    argparse.ArgumentParser(description=__doc__,
                            formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    engine = get_engine()
    with run_log(engine, "merge") as run:
        weather = pd.read_sql("SELECT * FROM weather_hourly", engine, parse_dates=["hour_nyc"])
        traffic = pd.read_sql("SELECT * FROM traffic_hourly", engine, parse_dates=["hour_nyc"])
        if weather.empty:
            raise SystemExit("weather_hourly is empty - run clean first")
        merged = build_merged(weather, traffic)
        replace_table(engine, "merged_hourly", merged)
        both = int(merged["speed_anomaly_pct"].notna().sum())
        run["rows_in"], run["rows_out"] = len(weather) + len(traffic), len(merged)
        run["message"] = f"hours_with_weather_and_traffic={both}"
    print(f"merge: {len(merged):,} borough-hours in merged_hourly, "
          f"{both:,} with both weather and usable traffic")


if __name__ == "__main__":
    main()
