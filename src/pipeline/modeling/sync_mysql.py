import sqlite3
import os
import pandas as pd
import certifi

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

# Load environment variables
load_dotenv(".env", override=True)

# Connect to SQLite
sqlite_conn = sqlite3.connect("data/pipeline.db")

# Configure MySQL connection
url = URL.create(
    drivername="mysql+pymysql",
    username=os.getenv("MYSQL_USER"),
    password=os.getenv("MYSQL_PASSWORD"),
    host=os.getenv("MYSQL_HOST"),
    port=int(os.getenv("MYSQL_PORT")),
    database=os.getenv("MYSQL_DATABASE")
)

# Create MySQL engine with SSL
engine = create_engine(
    url,
    connect_args={
        "ssl_ca": certifi.where(),
        "ssl_verify_cert": True,
        "ssl_verify_identity": True
    }
)

# Tables to synchronize
tables = [
    "prediction_results",
    "model_comparison",
    "ab_test_results",
    "forecast_results"
]

try:
    for table in tables:

        # Read modeling results from SQLite
        df = pd.read_sql_query(
            f"SELECT * FROM {table}",
            sqlite_conn
        )

        if df.empty:
            raise ValueError(f"{table} is empty")

        # Create table if it does not exist
        df.head(0).to_sql(
            table,
            engine,
            if_exists="append",
            index=False
        )

        # Refresh existing data within a transaction
        with engine.begin() as conn:
            conn.execute(text(f"DELETE FROM `{table}`"))

            df.to_sql(
                table,
                conn,
                if_exists="append",
                index=False,
                chunksize=1000,
                method="multi"
            )

        print(f"{table}: {len(df)} rows synchronized")

    print("All modeling results synchronized successfully!")

finally:
    sqlite_conn.close()
    engine.dispose()