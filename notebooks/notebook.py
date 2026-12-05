import sqlite3
import numpy as np
import pandas as pd

# Adjust path if running from a different working directory
DB_PATH = (
    "data/pipeline.db"
    if __import__("os").path.exists("data/pipeline.db")
    else "../data/pipeline.db"
)

conn = sqlite3.connect(DB_PATH)
weather_df = pd.read_sql("SELECT * FROM weather_nyc_raw", conn)
conn.close()

# 1. Normalize timestamps to NYC local time
weather_df["time_nyc"] = pd.to_datetime(weather_df["time_nyc"])
now_nyc = pd.Timestamp.now(tz=weather_df["time_nyc"].dt.tz)
weather_df["hours_ahead"] = (
    weather_df["time_nyc"] - now_nyc
).dt.total_seconds() / 3600

# 2. Ensure optional OpenWeatherMap columns exist even during dry/calm forecasts
for col in ["rain.3h", "snow.3h", "wind.gust", "pop"]:
  if col not in weather_df.columns:
    weather_df[col] = 0.0
  weather_df[col] = weather_df[col].fillna(0.0)

# 3. Select the forecast step closest to +6 hours ahead per borough
future_df = weather_df[weather_df["hours_ahead"] >= 0].copy()
future_df["abs_diff_6h"] = (future_df["hours_ahead"] - 6.0).abs()

idx_6h = future_df.groupby("borough")["abs_diff_6h"].idxmin()
f6 = future_df.loc[idx_6h].copy()

# 4. Convert precipitation (mm over 3h -> inches) and compute stress indicators
f6["precip_3h_in"] = (f6["rain.3h"] + f6["snow.3h"]) / 25.4
f6["high_precip_flag"] = f6["precip_3h_in"] >= 0.10
f6["high_wind_flag"] = (f6["wind.speed"] >= 15.0) | (f6["wind.gust"] >= 25.0)
f6["freezing_flag"] = f6["main.temp"] <= 32.0
f6["high_prob_precip_flag"] = f6["pop"] >= 0.60

# Continuous stress score to spot compounding weather pressure
f6["weather_stress_index"] = (
    f6["precip_3h_in"] * 12.0
    + np.maximum(f6["wind.speed"] - 10.0, 0.0) * 0.25
    + np.maximum(f6["wind.gust"] - 20.0, 0.0) * 0.20
    + np.where(f6["main.temp"] <= 32.0, 2.0, 0.0)
)

# Non-linear tipping-point flag when multiple stress conditions compound
f6["tipping_point_flag"] = (
    f6["high_precip_flag"].astype(int)
    + f6["high_wind_flag"].astype(int)
    + f6["freezing_flag"].astype(int)
) >= 2

summary_cols = [
    "borough",
    "time_nyc",
    "hours_ahead",
    "weather_main",
    "main.temp",
    "wind.speed",
    "precip_3h_in",
    "pop",
    "high_precip_flag",
    "high_wind_flag",
    "freezing_flag",
    "weather_stress_index",
    "tipping_point_flag",
]

forecast_6h_summary = f6[summary_cols].sort_values("borough").reset_index(drop=True)
print(forecast_6h_summary.to_string(index=False))

with sqlite3.connect(DB_PATH) as conn:
  f6.to_sql(
      "weather_6h_features", conn, if_exists="replace", index=False
  )

  rename_map = {
    "main.temp": "temp_f",
    "main.feels_like": "feels_like_f",
    "main.humidity": "humidity_pct",
    "clouds.all": "clouds_pct",
    "visibility": "visibility_m",
    "wind.speed": "wind_speed_mph",
    "wind.gust": "wind_gust_mph",
    "rain.3h": "rain_3h_mm",
    "snow.3h": "snow_3h_mm",
}

handoff_df = f6.rename(columns=rename_map).copy()

desired_cols = [
    "borough",
    "time_nyc",
    "hours_ahead",
    "abs_diff_6h",
    "weather_main",
    "weather_desc",
    "temp_f",
    "feels_like_f",
    "humidity_pct",
    "clouds_pct",
    "visibility_m",
    "wind_speed_mph",
    "wind_gust_mph",
    "precip_3h_in",
    "pop",
    "rain_3h_mm",
    "snow_3h_mm",
    "high_precip_flag",
    "high_prob_precip_flag",
    "high_wind_flag",
    "freezing_flag",
    "weather_stress_index",
    "tipping_point_flag",
]

handoff_df = handoff_df[[c for c in desired_cols if c in handoff_df.columns]]

with sqlite3.connect(DB_PATH) as conn:
  handoff_df.to_sql(
      "weather_6h_features", conn, if_exists="replace", index=False
  )

print(
    handoff_df[[
        c
        for c in [
            "borough",
            "time_nyc",
            "hours_ahead",
            "weather_main",
            "temp_f",
            "wind_speed_mph",
            "precip_3h_in",
            "pop",
            "high_precip_flag",
            "high_wind_flag",
            "freezing_flag",
            "weather_stress_index",
            "tipping_point_flag",
        ]
        if c in handoff_df.columns
    ]].to_string(index=False)
)