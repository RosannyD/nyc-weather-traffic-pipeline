import sqlite3
import os
import pandas as pd
import certifi

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

# Load environment variables
load_dotenv(".env", override=True)

# Connect to SQLite with read-only access
sqlite_conn = sqlite3.connect(
    "file:data/pipeline.db?mode=ro",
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
    # Automatically retrieve all SQLite tables
    tables = [
        row[0] for row in sqlite_conn.execute("""
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
            AND name NOT LIKE 'sqlite_%'
            ORDER BY name
        """).fetchall()
    ]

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