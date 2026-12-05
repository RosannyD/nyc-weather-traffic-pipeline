import os
import sqlite3
import pandas as pd
import requests
from dotenv import load_dotenv

load_dotenv()

OPENWEATHER_KEY = os.getenv("OPENWEATHER_API_KEY") or os.getenv("API_KEY")

NYC_LOCATIONS = {
    "Manhattan": (40.7831, -73.9712),
    "Bronx": (40.8448, -73.8648),
    "Brooklyn": (40.6782, -73.9442),
    "Queens": (40.7282, -73.7949),
    "Staten Island": (40.5795, -74.1502),
}


def fetch_nyc_weather(api_key: str) -> pd.DataFrame:
  print("Fetching NYC-wide OpenWeatherMap forecasts...")
  if not api_key:
    raise ValueError(
        "Missing OPENWEATHER_API_KEY (or API_KEY) in environment variables."
    )

  url = "https://api.openweathermap.org/data/2.5/forecast"
  frames = []

  for borough, (lat, lon) in NYC_LOCATIONS.items():
    params = {
        "lat": lat,
        "lon": lon,
        "appid": api_key,
        "units": "imperial",
    }
    response = requests.get(url, params=params, timeout=30)
    response.raise_for_status()
    payload = response.json()

    df = pd.json_normalize(payload["list"])
    df["borough"] = borough
    df["lat"] = lat
    df["lon"] = lon
    df["time_nyc"] = pd.to_datetime(
        df["dt"], unit="s", utc=True
    ).dt.tz_convert("America/New_York")
    df["weather_main"] = df["weather"].apply(
        lambda items: items[0].get("main") if items else None
    )
    df["weather_desc"] = df["weather"].apply(
        lambda items: items[0].get("description") if items else None
    )
    frames.append(df)

  return pd.concat(frames, ignore_index=True)


def main():
  os.makedirs("../data", exist_ok=True)
  os.makedirs("data", exist_ok=True)

  db_path = (
      "../data/pipeline.db"
      if os.path.exists("../data")
      else "data/pipeline.db"
  )
  conn = sqlite3.connect(db_path)

  try:
    nyc_weather_df = fetch_nyc_weather(OPENWEATHER_KEY)
    nyc_weather_df.to_sql(
        "weather_nyc_raw", conn, if_exists="replace", index=False
    )
    print("✔ NYC-wide weather table updated successfully.")
  except Exception as e:
    print(f"✖ Error saving NYC-wide weather data: {e}")

  conn.close()
  print("\nPipeline execution complete!")


if __name__ == "__main__":
  main()