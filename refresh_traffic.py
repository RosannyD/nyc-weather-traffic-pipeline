
from pathlib import Path
import sqlite3
import time
import sys

import pandas as pd
import requests


# Configuration
TRAFFIC_URL = "https://data.cityofnewyork.us/resource/i4gi-tjb9.json"

PROJECT_DIR = Path(__file__).resolve().parent
DB_PATH = PROJECT_DIR / "data" / "pipeline.db"

START_DATE = "2025-11-01"

PAGE_LIMIT = 50000

BOROUGHS = [
    "Bronx",
    "Brooklyn",
    "Manhattan",
    "Queens",
    "Staten Island"
]

TRAFFIC_COLUMNS = [
    "id",
    "speed",
    "travel_time",
    "status",
    "data_as_of",
    "link_id",
    "borough",
    "link_name"
]


# Retrieve data directly from NYC OpenData API
def get_json(params):

    for attempt in range(3):

        try:

            response = requests.get(
                TRAFFIC_URL,
                params=params,
                timeout=120
            )

            if response.status_code in [429, 500, 502, 503, 504]:

                if attempt < 2:
                    time.sleep(2 ** attempt)
                    continue

            if not response.ok:
                print(response.text)

            response.raise_for_status()

            result = response.json()

            if not isinstance(result, list):
                raise ValueError("Invalid API response.")

            return result

        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError
        ):

            if attempt == 2:
                raise

            time.sleep(2 ** attempt)


# Connect to the existing SQLite database
def initialize_database():

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(DB_PATH, timeout=60)

    con.execute("""
        CREATE TABLE IF NOT EXISTS traffic_historical (
            hour TEXT NOT NULL,
            borough TEXT NOT NULL,
            mean_speed REAL NOT NULL,
            mean_travel_time REAL NOT NULL,
            valid_observations INTEGER NOT NULL,
            PRIMARY KEY (hour, borough)
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS traffic_collection_log (
            collection_date TEXT PRIMARY KEY,
            raw_records INTEGER NOT NULL,
            hourly_records INTEGER NOT NULL
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS traffic_latest_hourly (
            hour TEXT NOT NULL,
            borough TEXT NOT NULL,
            mean_speed REAL NOT NULL,
            mean_travel_time REAL NOT NULL,
            valid_observations INTEGER NOT NULL,
            PRIMARY KEY (hour, borough)
        )
    """)

    con.commit()

    return con


# Retrieve all traffic records within a time range
def fetch_traffic(start, end):

    records = []
    offset = 0

    while True:

        batch = get_json({
            "$select": ",".join(TRAFFIC_COLUMNS),

            "$where": (
                f"data_as_of >= '{start.isoformat()}' "
                f"AND data_as_of < '{end.isoformat()}'"
            ),

            "$order": "data_as_of ASC, :id ASC",
            "$limit": PAGE_LIMIT,
            "$offset": offset
        })

        records.extend(batch)

        if len(batch) < PAGE_LIMIT:
            break

        offset += len(batch)

    return pd.DataFrame(records)


# Clean invalid traffic observations
def clean_traffic(traffic):

    traffic = traffic.copy()

    traffic["data_as_of"] = pd.to_datetime(
        traffic["data_as_of"],
        errors="coerce"
    )

    for column in ["speed", "travel_time", "status"]:

        traffic[column] = pd.to_numeric(
            traffic[column],
            errors="coerce"
        )

    traffic["borough"] = traffic["borough"].str.strip()

    traffic = traffic[
        traffic["data_as_of"].notna()
        & traffic["link_id"].notna()
        & traffic["status"].eq(0)
        & traffic["speed"].ge(0)
        & traffic["speed"].lt(float("inf"))
        & traffic["travel_time"].gt(0)
        & traffic["travel_time"].lt(float("inf"))
        & traffic["borough"].isin(BOROUGHS)
    ].copy()

    traffic["hour"] = traffic["data_as_of"].dt.floor("h")

    return traffic


# Calculate hourly averages for each borough
def aggregate_traffic(traffic):

    hourly = (
        traffic.groupby(["hour", "borough"])
        .agg(
            mean_speed=("speed", "mean"),
            mean_travel_time=("travel_time", "mean"),
            valid_observations=("link_id", "size")
        )
        .reset_index()
    )

    hourly["hour"] = hourly["hour"].dt.strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    return hourly


# Insert or update historical traffic records
def save_historical(con, hourly):

    con.executemany("""
        INSERT INTO traffic_historical (
            hour,
            borough,
            mean_speed,
            mean_travel_time,
            valid_observations
        )

        VALUES (?, ?, ?, ?, ?)

        ON CONFLICT(hour, borough)

        DO UPDATE SET
            mean_speed = excluded.mean_speed,
            mean_travel_time = excluded.mean_travel_time,
            valid_observations = excluded.valid_observations

    """, hourly.itertuples(index=False, name=None))


# Collect historical traffic in daily batches
def fetch_historical_traffic(con):

    # Get the current New York time
    now = pd.Timestamp.now(
        tz="America/New_York"
    ).tz_localize(None)

    today = now.normalize()

    # Only collect completed hours
    cutoff = now.floor("h")

    # Recollect the previous two days and today
    recent_start = today - pd.Timedelta(days=2)

    dates = pd.date_range(
        START_DATE,
        today + pd.Timedelta(days=1)
    )

    for start, end in zip(dates[:-1], dates[1:]):

        date = str(start.date())

        completed = con.execute("""
            SELECT 1
            FROM traffic_collection_log
            WHERE collection_date = ?
        """, (date,)).fetchone()

        # Skip older dates that were already collected
        if completed and start < recent_start:
            continue

        # Exclude the currently unfinished hour
        end = min(end, cutoff)

        if end <= start:
            continue

        print(f"Fetching {date}...", flush=True)

        raw = fetch_traffic(start, end)

        if raw.empty:

            print(f"No records found for {date}.")
            continue

        cleaned = clean_traffic(raw)

        hourly = aggregate_traffic(cleaned)

        if hourly.empty:

            print(f"No valid records for {date}.")
            continue

        # Save or update traffic and collection progress
        with con:

            save_historical(con, hourly)

            con.execute("""
                INSERT INTO traffic_collection_log
                VALUES (?, ?, ?)

                ON CONFLICT(collection_date)

                DO UPDATE SET
                    raw_records = excluded.raw_records,
                    hourly_records = excluded.hourly_records

            """, (date, len(raw), len(hourly)))

        total = con.execute("""
            SELECT COUNT(*)
            FROM traffic_historical
        """).fetchone()[0]

        print(
            f"Completed {date} | "
            f"Raw records: {len(raw):,} | "
            f"Total database rows: {total:,}",
            flush=True
        )


# Refresh the latest available traffic hour
def refresh_live_traffic(con):

    records = get_json({
        "$select": "data_as_of",
        "$order": "data_as_of DESC",
        "$limit": 1
    })

    if not records:

        raise ValueError("No live traffic data available.")

    latest = pd.Timestamp(records[0]["data_as_of"])

    start = latest.floor("h")
    end = start + pd.Timedelta(hours=1)

    raw = fetch_traffic(start, end)

    if raw.empty:

        print("No traffic records available.")
        return

    cleaned = clean_traffic(raw)

    hourly = aggregate_traffic(cleaned)

    if hourly.empty:

        print("No valid live traffic records.")
        return

    with con:

        con.execute("DELETE FROM traffic_latest_hourly")

        con.executemany("""
            INSERT INTO traffic_latest_hourly
            VALUES (?, ?, ?, ?, ?)
        """, hourly.itertuples(index=False, name=None))

    print("Latest traffic hour:", start)
    print(hourly)
    print("Live traffic saved to SQLite.")


# Display historical database statistics
def show_database_summary(con):

    summary = pd.read_sql_query("""
        SELECT
            COUNT(*) AS total_records,
            MIN(hour) AS earliest,
            MAX(hour) AS latest,
            COUNT(DISTINCT borough) AS boroughs
        FROM traffic_historical
    """, con)

    print("\nHistorical traffic database summary:")

    print(summary.to_string(index=False))


# Execute the traffic pipeline
def main():

    con = initialize_database()

    try:

        if "--live" in sys.argv:

            refresh_live_traffic(con)

        else:

            fetch_historical_traffic(con)

            show_database_summary(con)

    except KeyboardInterrupt:

        print("\nCollection stopped. Completed days are saved.")

    finally:

        con.close()


if __name__ == "__main__":
    main()