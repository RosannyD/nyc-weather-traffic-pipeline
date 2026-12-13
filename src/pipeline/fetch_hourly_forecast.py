import argparse
import sqlite3
import pandas as pd
import requests

from fetch_data import BOROUGHS, DB_PATH

URL = "https://api.open-meteo.com/v1/forecast"

# Optional historical forecast window
parser = argparse.ArgumentParser()

parser.add_argument(
    "--start",
    type=str,
    default=None
)

args = parser.parse_args()

now = pd.Timestamp.now(
    tz="America/New_York"
).tz_localize(None)

# Select forecast mode
if args.start:

    start = pd.Timestamp(args.start)

    if start != start.floor("h"):
        raise ValueError("Start time must be a whole hour.")

    mode = "Historical Demonstration"

else:

    start = now.floor("h") + pd.Timedelta(hours=1)

    mode = "Live Forecast"

end = start + pd.Timedelta(hours=6)

# Use a reference time before the first prediction
reference_time = (
    start - pd.Timedelta(hours=1)
    if args.start else now
)

print(f"\nMode: {mode}")
print(f"Start: {start}")
print(f"End: {end - pd.Timedelta(hours=1)}")

# Validate yesterday's traffic before forecasting
required_hours = pd.date_range(
    start=start - pd.Timedelta(days=1),
    periods=6,
    freq="h"
)

with sqlite3.connect(DB_PATH) as con:

    traffic = pd.read_sql_query("""
        SELECT hour, borough, mean_speed
        FROM traffic_historical
        WHERE hour >= ? AND hour <= ?
    """, con, params=(
        required_hours[0].strftime("%Y-%m-%d %H:%M:%S"),
        required_hours[-1].strftime("%Y-%m-%d %H:%M:%S")
    ))

traffic["hour"] = pd.to_datetime(traffic["hour"])

expected = {
    (hour, borough)
    for hour in required_hours
    for borough in BOROUGHS
}

available = set(
    traffic.dropna(subset=["mean_speed"])[
        ["hour", "borough"]
    ].itertuples(index=False, name=None)
)

missing = expected - available

if missing:

    print("\nMissing historical traffic records:")

    for hour, borough in sorted(missing):
        print(hour, borough)

    raise ValueError(
        "Model B cannot run: yesterday's traffic is incomplete."
    )

print("\nAll 30 historical traffic records available.")

# Weather variables required by our models
HOURLY_VARS = [
    "temperature_2m",
    "apparent_temperature",
    "relative_humidity_2m",
    "precipitation",
    "snowfall",
    "cloud_cover",
    "wind_speed_10m",
    "wind_gusts_10m"
]

frames = []

# Include previous weather for rolling calculations
past_days = max(
    1,
    (now.normalize() - start.normalize()).days + 1
)

# Retrieve hourly weather for each borough
for borough, (lat, lon) in BOROUGHS.items():

    response = requests.get(
        URL,
        params={
            "latitude": lat,
            "longitude": lon,
            "hourly": ",".join(HOURLY_VARS),
            "temperature_unit": "fahrenheit",
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timezone": "America/New_York",
            "past_days": past_days,
            "forecast_days": 2
        },
        timeout=30
    )

    response.raise_for_status()

    df = pd.DataFrame(response.json()["hourly"])

    df = df.rename(columns={
        "time": "time_nyc",
        "temperature_2m": "temp_f",
        "apparent_temperature": "feels_like_f",
        "relative_humidity_2m": "humidity_pct",
        "cloud_cover": "clouds_pct",
        "wind_speed_10m": "wind_speed_mph",
        "wind_gusts_10m": "wind_gust_mph"
    })

    df["borough"] = borough

    df["time_nyc"] = pd.to_datetime(df["time_nyc"])

    df = df.sort_values("time_nyc")

    # Match the historical training features
    df["precip_3h_in"] = (
        df["precipitation"].rolling(3).sum()
    )

    df["snow_3h_mm"] = (
        df["snowfall"].rolling(3).sum() * 25.4
    )

    df["high_precip_flag"] = (
        df["precip_3h_in"] >= 0.25
    ).astype(int)

    df["high_wind_flag"] = (
        (df["wind_speed_mph"] >= 20) |
        (df["wind_gust_mph"] >= 30)
    ).astype(int)

    df["freezing_flag"] = (
        df["temp_f"] <= 32
    ).astype(int)

    # Select the requested six-hour window
    df = df[
        (df["time_nyc"] >= start) &
        (df["time_nyc"] < end)
    ].copy()

    df["hours_ahead"] = (
        df["time_nyc"] - reference_time
    ).dt.total_seconds() / 3600

    frames.append(df)

forecast = pd.concat(frames, ignore_index=True)

columns = [
    "borough",
    "time_nyc",
    "hours_ahead",
    "temp_f",
    "feels_like_f",
    "humidity_pct",
    "clouds_pct",
    "wind_speed_mph",
    "wind_gust_mph",
    "precip_3h_in",
    "snow_3h_mm",
    "high_precip_flag",
    "high_wind_flag",
    "freezing_flag"
]

forecast = forecast[columns]

# Validate before replacing existing forecast
if (
    len(forecast) != 30
    or forecast.isna().any().any()
    or forecast.duplicated(
        subset=["borough", "time_nyc"]
    ).any()
):

    raise ValueError(
        "Incomplete hourly weather forecast."
    )

forecast["time_nyc"] = forecast["time_nyc"].dt.strftime(
    "%Y-%m-%d %H:%M:%S"
)

# Save weather features for the existing R models
with sqlite3.connect(DB_PATH) as con:

    forecast.to_sql(
        "weather_6h_features",
        con,
        if_exists="replace",
        index=False
    )

print(forecast[
    ["borough", "time_nyc", "temp_f", "hours_ahead"]
].to_string(index=False))

print(f"\nSaved {len(forecast)} hourly weather records.")
print(f"Mode: {mode}")