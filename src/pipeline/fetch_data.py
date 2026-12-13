import os
from pathlib import Path
import sqlite3
import pandas as pd
import requests
from dotenv import load_dotenv

load_dotenv()

# Anchored to project root: src/pipeline/fetch_data.py -> parents[2] is project root
BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "pipeline.db"

BOROUGHS = {
    "Manhattan": (40.7831, -73.9712),
    "Brooklyn": (40.6782, -73.9442),
    "Queens": (40.7282, -73.7949),
    "Bronx": (40.8448, -73.8648),
    "Staten Island": (40.5795, -74.1502),
}


def fetch_forecast_json(lat: float, lon: float, api_key: str) -> dict:
  url = "https://api.openweathermap.org/data/2.5/forecast"
  params = {"lat": lat, "lon": lon, "appid": api_key, "units": "imperial"}
  response = requests.get(url, params=params, timeout=15)
  response.raise_for_status()
  return response.json()


def fetch_nyc_weather(api_key: str) -> pd.DataFrame:
  frames = []

  for borough, (lat, lon) in BOROUGHS.items():
    data = fetch_forecast_json(lat, lon, api_key)
    df = pd.json_normalize(data["list"])

    df["borough"] = borough
    time_nyc = pd.to_datetime(df["dt"], unit="s", utc=True).dt.tz_convert(
        "America/New_York"
    )

    if "weather" in df.columns:
      df["weather_main"] = df["weather"].apply(
          lambda items: items[0].get("main")
          if isinstance(items, list) and len(items) > 0
          else None
      )
      df["weather_desc"] = df["weather"].apply(
          lambda items: items[0].get("description")
          if isinstance(items, list) and len(items) > 0
          else None
      )
      df = df.drop(columns=["weather"])

    # Store normalized NYC timestamp as ISO string for SQLite compatibility
    df["time_nyc"] = time_nyc.dt.strftime("%Y-%m-%d %H:%M:%S%z")
    frames.append(df)

  nyc_weather_df = pd.concat(frames, ignore_index=True)

  DB_PATH.parent.mkdir(parents=True, exist_ok=True)
  conn = sqlite3.connect(DB_PATH)
  try:
    nyc_weather_df.to_sql(
        "weather_nyc_raw", conn, if_exists="replace", index=False
    )
  finally:
    conn.close()

  return nyc_weather_df


def main() -> None:
  api_key = os.getenv("OPENWEATHER_API_KEY")
  if not api_key:
    raise RuntimeError(
        "Missing OPENWEATHER_API_KEY environment variable. Set it in your"
        " shell or .env before running fetch_data.py."
    )

  print("Fetching NYC-wide OpenWeatherMap forecasts...")
  df = fetch_nyc_weather(api_key)
  print(f"Saved {len(df)} rows to 'weather_nyc_raw' in {DB_PATH}.")


if __name__ == "__main__":
  main()