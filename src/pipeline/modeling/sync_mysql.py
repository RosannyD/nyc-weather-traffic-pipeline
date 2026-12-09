import sqlite3
import os
import sys
import pandas as pd
import certifi

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

# Load environment variables
load_dotenv(".env", override=True)

# Connect to SQLite with read-only access
sqlite_conn = sqlite3.connect(
    "file:data/pipeline.db?mode=rw" if "--pull-mta" in sys.argv else "file:data/pipeline.db?mode=ro",
    uri=True
)

# Configure MySQL connection
url = URL.create(
    drivername="mysql+pymysql",
    username=os.getenv("MYSQL_USER"),
    password=os.getenv("MYSQL_PASSWORD"),
    host=os.getenv("MYSQL_HOST"),
    port=int(os.getenv("MYSQL_PORT")),
    database="nyc_modeling"
)

# Create secure MySQL connection
engine = create_engine(
    url,
    connect_args={
        "ssl_ca": certifi.where(),
        "ssl_verify_cert": True,
        "ssl_verify_identity": True
    }
)

try:
    if "--pull-mta" in sys.argv:
        df = pd.read_sql_query(text("SELECT time_nyc, borough, total_ridership FROM subway_hourly"), engine)
        if df.empty:
            raise ValueError("subway_hourly is empty")
        df["time_nyc"] = pd.to_datetime(df["time_nyc"]).dt.strftime("%Y-%m-%d %H:%M:%S")
        df.to_sql("mta_model_cache", sqlite_conn, if_exists="replace", index=False)
        print(f"Cached {len(df):,} MTA rows for R")
        sys.exit(0)

    tables = ["prediction_results", "model_comparison", "ab_test_results", "forecast_results",
              "mta_model_comparison", "mta_prediction_results", "mta_test_results",
              "subway_model_comparison", "subway_prediction_results", "mta_forecast_results"]

    print(f"Found {len(tables)} tables")

    total_rows = 0
    synced_tables = 0

    for table in tables:

        print(f"\nSynchronizing {table}...")

        # Safely format table names
        sqlite_table = table.replace('"', '""')
        mysql_table = table.replace("`", "``")

        # Read data from SQLite
        df = pd.read_sql_query(
            f'SELECT * FROM "{sqlite_table}"',
            sqlite_conn
        )

        # Skip empty tables
        if df.empty:
            print(f"{table}: skipped (empty)")
            continue

        # Create MySQL table if it does not exist
        df.head(0).to_sql(
            table,
            engine,
            if_exists="append",
            index=False
        )

        # Refresh existing data within a transaction
        with engine.begin() as conn:

            conn.execute(
                text(f"DELETE FROM `{mysql_table}`")
            )

            df.to_sql(
                table,
                conn,
                if_exists="append",
                index=False,
                chunksize=1000,
                method="multi"
            )

        total_rows += len(df)
        synced_tables += 1

        print(f"{table}: {len(df):,} rows synchronized")

    print("\nSynchronization completed successfully!")
    print(f"Tables synchronized: {synced_tables}")
    print(f"Total rows transferred: {total_rows:,}")

finally:
    sqlite_conn.close()
    engine.dispose()