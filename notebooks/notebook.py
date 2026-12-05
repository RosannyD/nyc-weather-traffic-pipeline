#%%
# import os
# import sqlite3
# import pandas as pd

# # Connect to your SQLite database
# conn = sqlite3.connect("../data/pipeline.db" if os.path.exists("../data/pipeline.db") else "data/pipeline.db")

# # Read the raw weather table into a DataFrame
# weather_df = pd.read_sql("SELECT * FROM weather_raw", conn)
# conn.close()

# # Renders the rich interactive table view
# weather_df
# # %%
# #%%
# import pandas as pd
# import sqlite3

# # Connect to your SQLite database (using ../ to go from notebooks/ to the root data/ folder)
# conn = sqlite3.connect("../data/pipeline.db")

# # Query sqlite_master to get all table names
# tables_df = pd.read_sql(
#     "SELECT name FROM sqlite_master WHERE type='table';", conn
# )

# # Display the tables
# print(tables_df)

# # Close the connection
# conn.close()
# # %%
# #%%
# import pandas as pd
# import sqlite3

# # Connect to the database
# conn = sqlite3.connect("../data/pipeline.db")

# # Preview Weather table
# print("--- Weather RAW PREVIEW ---")
# weather_df = pd.read_sql("SELECT * FROM weather_raw LIMIT 3", conn)
# display(weather_df)

# # Preview Traffic Speeds table
# print("--- TRAFFIC RAW PREVIEW ---")
# traffic_df = pd.read_sql("SELECT * FROM traffic_raw LIMIT 3", conn)
# display(traffic_df)

# # Preview MTA Subway Delays table
# print("\n--- SUBWAY RAW PREVIEW ---")
# subway_df = pd.read_sql("SELECT * FROM subway_raw LIMIT 3", conn)
# display(subway_df)

# conn.close()
# # %%
import sqlite3
import numpy as np
import pandas as pd

conn = sqlite3.connect(
    "../data/pipeline.db"
)  # Use "data/pipeline.db" from project root
df = pd.read_sql("SELECT * FROM weather_nyc_raw", conn)
conn.close()

# Parse NYC timestamps and filter to forecasts ~6 hours ahead
df["time_nyc"] = pd.to_datetime(df["time_nyc"])
now_nyc = pd.Timestamp.now(tz=df["time_nyc"].dt.tz)
df["hours_ahead"] = (df["time_nyc"] - now_nyc).dt.total_seconds() / 3600

# OpenWeatherMap 3-hour steps: select the forecast closest to +6 hours per borough
idx_6h = (
    df[df["hours_ahead"] >= 0]
    .assign(dist_6h=(df["hours_ahead"] - 6).abs())
    .groupby("borough")["dist_6h"]
    .idxmin()
)
forecast_6h = df.loc[idx_6h].copy()

# Normalize optional precipitation columns (rain.3h / snow.3h may not exist when dry)
for col in ["rain.3h", "snow.3h", "wind.gust"]:
  if col not in forecast_6h.columns:
    forecast_6h[col] = 0.0
  forecast_6h[col] = forecast_6h[col].fillna(0.0)

# Define simple weather stress flags for the 6-hour congestion model
forecast_6h["precip_3h_in"] = (forecast_6h["rain.3h"] + forecast_6h["snow.3h"]) / 25.4
forecast_6h["high_wind_flag"] = forecast_6h["wind.speed"] >= 15
forecast_6h["precip_flag"] = forecast_6h["precip_3h_in"] > 0.05
forecast_6h["weather_stress_score"] = (
    forecast_6h["precip_3h_in"] * 10
    + np.maximum(forecast_6h["wind.speed"] - 10, 0) * 0.2
)

cols = [
    "borough",
    "time_nyc",
    "weather_main",
    "main.temp",
    "wind.speed",
    "precip_3h_in",
    "high_wind_flag",
    "precip_flag",
    "weather_stress_score",
]
print(forecast_6h[cols].sort_values("borough").to_string(index=False))