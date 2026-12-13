import os
import requests
import pandas as pd
import certifi

from datetime import datetime, timedelta
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

load_dotenv(".env", override=True)

# MTA API
API_URL = "https://data.ny.gov/resource/5wq4-mkjj.json"

# Match our historical traffic and weather data
START_DATE = datetime(2025, 11, 1)
END_DATE = datetime(2026, 12, 1)

# Connect to TiDB MySQL
url = URL.create(
    drivername="mysql+pymysql",
    username=os.getenv("MYSQL_USER"),
    password=os.getenv("MYSQL_PASSWORD"),
    host=os.getenv("MYSQL_HOST"),
    port=int(os.getenv("MYSQL_PORT")),
    database=os.getenv("MYSQL_DATABASE")
)

engine = create_engine(
    url,
    pool_pre_ping=True,
    connect_args={
        "ssl_ca": certifi.where(),
        "ssl_verify_cert": True,
        "ssl_verify_identity": True
    }
)

# Automatically retry failed API requests
session = requests.Session()

retry = Retry(
    total=3,
    backoff_factor=2,
    status_forcelist=[429, 500, 502, 503, 504]
)

session.mount("https://", HTTPAdapter(max_retries=retry))

# Create database tables
with engine.begin() as conn:

    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS subway_hourly (
            time_nyc DATETIME NOT NULL,
            borough VARCHAR(30) NOT NULL,
            total_ridership BIGINT NOT NULL,
            PRIMARY KEY (time_nyc, borough)
        )
    """))

    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS subway_collection_log (
            collection_date DATE PRIMARY KEY,
            rows_collected INT NOT NULL
        )
    """))

# Retrieve completed collection dates
with engine.connect() as conn:
    completed_dates = {
        str(row[0])
        for row in conn.execute(text("""
            SELECT collection_date
            FROM subway_collection_log
        """))
    }

# Collect historical data
current_date = START_DATE

try:
    while current_date < END_DATE:

        next_date = current_date + timedelta(days=1)
        date_string = current_date.strftime("%Y-%m-%d")

        # Skip previously collected dates
        if date_string in completed_dates:
            print(f"Skipping {date_string}")
            current_date = next_date
            continue

        print(f"Collecting {date_string}...", flush=True)

        # Aggregate ridership directly through the API
        params = {
            "$select": (
                "transit_timestamp, borough, "
                "sum(ridership) AS total_ridership"
            ),
            "$where": (
                f"transit_timestamp >= '{current_date.isoformat()}' "
                f"AND transit_timestamp < '{next_date.isoformat()}' "
                "AND transit_mode IN ('subway', 'staten_island_railway')"
            ),
            "$group": "transit_timestamp, borough",
            "$order": "transit_timestamp, borough",
            "$limit": 1000
        }

        response = session.get(
            API_URL,
            params=params,
            timeout=120
        )

        response.raise_for_status()

        df = pd.DataFrame(response.json())

        # Skip unavailable dates without marking them complete
        if df.empty:
            print(f"No data available for {date_string}")
            current_date = next_date
            continue

        # Clean and standardize columns
        df.rename(
            columns={"transit_timestamp": "time_nyc"},
            inplace=True
        )

        df["time_nyc"] = pd.to_datetime(df["time_nyc"])

        df["borough"] = df["borough"].str.strip().str.title()

        df["total_ridership"] = pd.to_numeric(
            df["total_ridership"],
            errors="coerce"
        )

        valid_boroughs = [
            "Bronx",
            "Brooklyn",
            "Manhattan",
            "Queens",
            "Staten Island"
        ]

        df = df[df["borough"].isin(valid_boroughs)]

        df = df.dropna()

        df = df[df["total_ridership"] >= 0]

        if df.empty:
            raise ValueError(f"No valid rows for {date_string}")

        df["total_ridership"] = df["total_ridership"].astype(int)

        # Insert or update hourly ridership
        with engine.begin() as conn:

            conn.execute(
                text("""
                    INSERT INTO subway_hourly
                    (time_nyc, borough, total_ridership)
                    VALUES
                    (:time_nyc, :borough, :total_ridership)
                    ON DUPLICATE KEY UPDATE
                    total_ridership = VALUES(total_ridership)
                """),
                df.to_dict("records")
            )

            # Record successful collection
            conn.execute(
                text("""
                    INSERT INTO subway_collection_log
                    (collection_date, rows_collected)
                    VALUES (:date, :rows)
                """),
                {
                    "date": date_string,
                    "rows": len(df)
                }
            )

        print(f"Saved {len(df)} rows for {date_string}")

        current_date = next_date

    print("MTA collection pass completed!")

finally:
    session.close()
    engine.dispose()