#%%
import os
import sqlite3
import pandas as pd

# Connect to your SQLite database
conn = sqlite3.connect("../data/pipeline.db" if os.path.exists("../data/pipeline.db") else "data/pipeline.db")

# Read the raw weather table into a DataFrame
weather_df = pd.read_sql("SELECT * FROM weather_raw", conn)
conn.close()

# Renders the rich interactive table view
weather_df
# %%
#%%
import pandas as pd
import sqlite3

# Connect to your SQLite database (using ../ to go from notebooks/ to the root data/ folder)
conn = sqlite3.connect("../data/pipeline.db")

# Query sqlite_master to get all table names
tables_df = pd.read_sql(
    "SELECT name FROM sqlite_master WHERE type='table';", conn
)

# Display the tables
print(tables_df)

# Close the connection
conn.close()
# %%
#%%
import pandas as pd
import sqlite3

# Connect to the database
conn = sqlite3.connect("../data/pipeline.db")

# Preview Weather table
print("--- Weather RAW PREVIEW ---")
weather_df = pd.read_sql("SELECT * FROM weather_raw LIMIT 3", conn)
display(weather_df)

# Preview Traffic Speeds table
print("--- TRAFFIC RAW PREVIEW ---")
traffic_df = pd.read_sql("SELECT * FROM traffic_raw LIMIT 3", conn)
display(traffic_df)

# Preview MTA Subway Delays table
print("\n--- SUBWAY RAW PREVIEW ---")
subway_df = pd.read_sql("SELECT * FROM subway_raw LIMIT 3", conn)
display(subway_df)

conn.close()
# %%
