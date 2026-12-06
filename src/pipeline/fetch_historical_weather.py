import argparse
import calendar
from datetime import date
import sqlite3
import time
import pandas as pd
import requests

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

BOROUGHS = {
    "Manhattan": (40.7831, -73.9712),
    "Brooklyn": (40.6782, -73.9442),
    "Queens": (40.7282, -73.7949),
    "Bronx": (40.8448, -73.8648),
    "Staten Island": (40.5795, -74.1502),
}

HOURLY_VARS = [
    "temperature_2m",
    "apparent_temperature",
    "relative_humidity_2m",
    "precipitation",
    "rain",
    "snowfall",
    "cloud_cover",
    "wind_speed_10m",
    "wind_gusts_10m",
]


def iter_month_windows(start_year: int, start_month: int, end_year: int, end_month: int):
    year, month = start_year, start_month
    while (year, month) <= (end_year, end_month):
        last_day = calendar.monthrange(year, month)[1]
        yield date(year, month, 1).isoformat(), date(year, month, last_day).isoformat()
        if month == 12:
            year += 1
            month = 1
        else:
            month += 1


def fetch_borough_monthly(
    borough: str,
    lat: float,
    lon: float,
    month_windows: list[tuple[str, str]],
    pause_sec: float = 0.25,
) -> pd.DataFrame:
    chunks = []
    for start_date, end_date in month_windows:
        params = {
            "latitude": lat,
            "longitude": lon,
            "start_date": start_date,
            "end_date": end_date,
            "hourly": HOURLY_VARS,
            "temperature_unit": "fahrenheit",
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timezone": "America/New_York",
        }
        resp = requests.get(ARCHIVE_URL, params=params, timeout=30)
        resp.raise_for_status()
        payload = resp.json().get("hourly", {})
        df_month = pd.DataFrame(payload)
        if not df_month.empty:
            df_month.insert(0, "borough", borough)
            chunks.append(df_month)
        time.sleep(pause_sec)

    if not chunks:
        return pd.DataFrame()

    df = pd.concat(chunks, ignore_index=True).rename(
        columns={
            "time": "time_nyc",
            "temperature_2m": "temp_f",
            "apparent_temperature": "feels_like_f",
            "relative_humidity_2m": "humidity_pct",
            "precipitation": "precip_1h_in",
            "rain": "rain_1h_in",
            "snowfall": "snowfall_1h_in",
            "cloud_cover": "clouds_pct",
            "wind_speed_10m": "wind_speed_mph",
            "wind_gusts_10m": "wind_gust_mph",
        }
    )

    df["time_nyc"] = pd.to_datetime(df["time_nyc"])
    df = (
        df.sort_values("time_nyc")
        .drop_duplicates(subset=["borough", "time_nyc"])
        .reset_index(drop=True)
    )

    df["precip_3h_in"] = df["precip_1h_in"].rolling(3, min_periods=1).sum()
    df["high_precip_flag"] = (df["precip_3h_in"] >= 0.25).astype(int)
    df["high_wind_flag"] = (
        (df["wind_speed_mph"] >= 20) | (df["wind_gust_mph"] >= 30)
    ).astype(int)
    df["freezing_flag"] = (df["temp_f"] <= 32).astype(int)
    df["time_nyc"] = df["time_nyc"].astype(str)
    return df


def main():
    parser = argparse.ArgumentParser(
        description="Fetch monthly historical NYC borough weather from Open-Meteo into SQLite."
    )
    parser.add_argument("--start-year", type=int, default=2021)
    parser.add_argument("--start-month", type=int, default=12)
    parser.add_argument("--end-year", type=int, default=2026)
    parser.add_argument("--end-month", type=int, default=11)
    parser.add_argument("--db-path", type=str, default="data/pipeline.db")
    parser.add_argument("--table", type=str, default="weather_historical")
    parser.add_argument("--pause", type=float, default=0.25)
    args = parser.parse_args()

    month_windows = list(
        iter_month_windows(args.start_year, args.start_month, args.end_year, args.end_month)
    )
    print(
        f"Fetching {len(month_windows)} monthly window(s) "
        f"({args.start_year}-{args.start_month:02d} to {args.end_year}-{args.end_month:02d}) "
        f"for {len(BOROUGHS)} boroughs..."
    )

    all_frames = []
    for borough, (lat, lon) in BOROUGHS.items():
        df_borough = fetch_borough_monthly(
            borough=borough,
            lat=lat,
            lon=lon,
            month_windows=month_windows,
            pause_sec=args.pause,
        )
        print(f"  {borough}: {len(df_borough)} rows")
        all_frames.append(df_borough)

    historical_df = pd.concat(all_frames, ignore_index=True)

    conn = sqlite3.connect(args.db_path)
    try:
        historical_df.to_sql(args.table, conn, if_exists="replace", index=False)
        conn.execute(
            f"CREATE INDEX IF NOT EXISTS idx_{args.table}_borough_time "
            f"ON {args.table} (borough, time_nyc)"
        )
        conn.commit()
    finally:
        conn.close()

    print(f"Wrote {len(historical_df)} total rows to '{args.table}' in '{args.db_path}'.")


if __name__ == "__main__":
    main()