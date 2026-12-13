import sqlite3
import time
import argparse
import requests
import pandas as pd
import numpy as np

from pathlib import Path
from io import StringIO

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "pipeline.db"

URL = "https://linkdata.nyctmc.org/data/LinkSpeedQuery.txt"

INTERVAL = 300

BOROUGHS = [
    "Bronx",
    "Brooklyn",
    "Manhattan",
    "Queens",
    "Staten Island"
]

MIN_SAMPLING_BUCKETS = 10


# Get current New York time
def current_time():

    return pd.Timestamp.now(
        tz="America/New_York"
    ).tz_localize(None)


# Initialize database tables
def initialize_database():

    DB_PATH.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with sqlite3.connect(DB_PATH, timeout=60) as con:

        con.execute("""
            CREATE TABLE IF NOT EXISTS traffic_live_raw (
                link_id TEXT NOT NULL,
                data_as_of TEXT NOT NULL,
                borough TEXT NOT NULL,
                speed REAL NOT NULL,
                travel_time REAL NOT NULL,
                PRIMARY KEY (link_id, data_as_of)
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS traffic_live_hourly (
                hour TEXT NOT NULL,
                borough TEXT NOT NULL,
                mean_speed REAL,
                mean_travel_time REAL,
                valid_observations INTEGER,
                PRIMARY KEY (hour, borough)
            )
        """)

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
            CREATE TABLE IF NOT EXISTS traffic_live_integration_log (
                hour TEXT NOT NULL,
                borough TEXT NOT NULL,
                integrated_at TEXT NOT NULL,
                sampling_buckets INTEGER NOT NULL,
                PRIMARY KEY (hour, borough)
            )
        """)


# Fetch real-time NYC DOT traffic
def fetch_live_traffic():

    response = requests.get(
        URL,
        timeout=30
    )

    response.raise_for_status()

    df = pd.read_csv(
        StringIO(response.text),
        sep="\t",
        dtype=str
    )

    df.columns = df.columns.str.strip().str.lower()

    df = df.rename(columns={
        "linkid": "link_id",
        "dataasof": "data_as_of",
        "traveltime": "travel_time"
    })

    required = [
        "link_id",
        "data_as_of",
        "borough",
        "speed",
        "travel_time",
        "status"
    ]

    if not set(required).issubset(df.columns):

        raise ValueError(
            "Unexpected DOT feed structure."
        )

    return df[required].copy()


# Clean invalid and stale traffic readings
def clean_traffic(df):

    df["data_as_of"] = pd.to_datetime(
        df["data_as_of"],
        format="%m/%d/%Y %H:%M:%S",
        errors="coerce"
    )

    for column in ["speed", "travel_time", "status"]:

        df[column] = pd.to_numeric(
            df[column],
            errors="coerce"
        )

    df["borough"] = df["borough"].str.strip()
    df["link_id"] = df["link_id"].str.strip()

    now = current_time()

    df = df[
        df["data_as_of"].notna() &
        df["link_id"].notna() &
        df["link_id"].ne("") &
        df["borough"].isin(BOROUGHS) &
        df["status"].eq(0) &
        np.isfinite(df["speed"]) &
        np.isfinite(df["travel_time"]) &
        df["speed"].ge(0) &
        df["travel_time"].gt(0) &
        df["data_as_of"].ge(
            now - pd.Timedelta(minutes=15)
        ) &
        df["data_as_of"].le(now)
    ].copy()

    df["data_as_of"] = df["data_as_of"].dt.strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    return df


# Save unique sensor readings
def save_traffic(df):

    records = list(df[
        [
            "link_id",
            "data_as_of",
            "borough",
            "speed",
            "travel_time"
        ]
    ].itertuples(index=False, name=None))

    with sqlite3.connect(DB_PATH, timeout=60) as con:

        before = con.total_changes

        con.executemany("""
            INSERT OR IGNORE INTO traffic_live_raw (
                link_id,
                data_as_of,
                borough,
                speed,
                travel_time
            )
            VALUES (?, ?, ?, ?, ?)
        """, records)

        inserted = con.total_changes - before

    return inserted


# Calculate hourly traffic averages
def aggregate_traffic():

    with sqlite3.connect(DB_PATH, timeout=60) as con:

        con.execute("""
            INSERT INTO traffic_live_hourly (
                hour,
                borough,
                mean_speed,
                mean_travel_time,
                valid_observations
            )

            SELECT
                substr(data_as_of, 1, 13) || ':00:00',
                borough,
                AVG(speed),
                AVG(travel_time),
                COUNT(*)

            FROM traffic_live_raw

            GROUP BY
                substr(data_as_of, 1, 13),
                borough

            ON CONFLICT(hour, borough)
            DO UPDATE SET
                mean_speed = excluded.mean_speed,
                mean_travel_time = excluded.mean_travel_time,
                valid_observations = excluded.valid_observations
        """)


# Integrate completed hourly records into Model B inputs
def integrate_historical_traffic():

    now = current_time()

    # Allow late sensor readings to arrive
    cutoff = (
        now - pd.Timedelta(minutes=15)
    ).floor("h").strftime("%Y-%m-%d %H:%M:%S")

    integrated_at = now.strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    inserted = 0

    with sqlite3.connect(DB_PATH, timeout=60) as con:

        # Prevent simultaneous database writers
        con.execute("BEGIN IMMEDIATE")

        # Check five-minute sampling coverage
        coverage = pd.read_sql_query("""
            SELECT
                substr(data_as_of, 1, 13) || ':00:00'
                    AS hour,

                borough,

                COUNT(DISTINCT
                    CAST(substr(data_as_of, 15, 2)
                    AS INTEGER) / 5
                ) AS sampling_buckets,

                COUNT(DISTINCT link_id)
                    AS unique_sensors

            FROM traffic_live_raw

            WHERE data_as_of < ?

            GROUP BY
                substr(data_as_of, 1, 13),
                borough

        """, con, params=(cutoff,))

        if coverage.empty:

            print("No completed live hours available.")
            return 0

        # Require sufficient readings across each hour
        coverage = coverage[
            coverage["sampling_buckets"].ge(
                MIN_SAMPLING_BUCKETS
            ) &
            coverage["unique_sensors"].ge(3)
        ]

        # Require all five boroughs
        complete_hours = (
            coverage.groupby("hour")["borough"]
            .nunique()
        )

        complete_hours = complete_hours[
            complete_hours == len(BOROUGHS)
        ].index

        coverage = coverage[
            coverage["hour"].isin(complete_hours)
        ]

        for row in coverage.itertuples(index=False):

            # Preserve official historical records
            result = con.execute("""
                INSERT INTO traffic_historical (
                    hour,
                    borough,
                    mean_speed,
                    mean_travel_time,
                    valid_observations
                )

                SELECT
                    hour,
                    borough,
                    mean_speed,
                    mean_travel_time,
                    valid_observations

                FROM traffic_live_hourly

                WHERE hour = ?
                AND borough = ?

                ON CONFLICT(hour, borough)
                DO NOTHING

            """, (row.hour, row.borough))

            if result.rowcount > 0:

                inserted += 1

                con.execute("""
                    INSERT OR IGNORE INTO
                        traffic_live_integration_log (
                            hour,
                            borough,
                            integrated_at,
                            sampling_buckets
                        )

                    VALUES (?, ?, ?, ?)

                """, (
                    row.hour,
                    row.borough,
                    integrated_at,
                    int(row.sampling_buckets)
                ))

    print(
        f"New historical traffic records integrated: "
        f"{inserted}"
    )

    return inserted


# Display database summary
def show_summary():

    with sqlite3.connect(DB_PATH, timeout=60) as con:

        summary = pd.read_sql_query("""
            SELECT
                COUNT(*) AS total_records,
                MIN(data_as_of) AS earliest,
                MAX(data_as_of) AS latest,
                COUNT(DISTINCT borough) AS boroughs
            FROM traffic_live_raw
        """, con)

        hourly = pd.read_sql_query("""
            SELECT *
            FROM traffic_live_hourly
            ORDER BY hour DESC, borough
            LIMIT 10
        """, con)

        historical = pd.read_sql_query("""
            SELECT
                COUNT(*) AS total_records,
                MAX(hour) AS latest
            FROM traffic_historical
        """, con)

        integrated = pd.read_sql_query("""
            SELECT
                COUNT(*) AS integrated_records,
                MAX(hour) AS latest_integrated_hour
            FROM traffic_live_integration_log
        """, con)

    print("\nLive traffic database summary:")
    print(summary.to_string(index=False))

    print("\nLatest hourly traffic:")
    print(hourly.to_string(index=False))

    print("\nHistorical traffic database:")
    print(historical.to_string(index=False))

    print("\nLive traffic integration summary:")
    print(integrated.to_string(index=False))


# Execute one collection cycle
def collect():

    print("\nFetching real-time NYC traffic...")

    raw = fetch_live_traffic()

    print(f"Raw sensor readings: {len(raw)}")

    cleaned = clean_traffic(raw)

    print(f"Valid recent readings: {len(cleaned)}")

    if cleaned.empty:

        raise RuntimeError(
            "No fresh valid traffic readings available."
        )

    print(
        "Latest source timestamp:",
        cleaned["data_as_of"].max()
    )

    inserted = save_traffic(cleaned)

    print(f"New readings inserted: {inserted}")

    aggregate_traffic()

    integrate_historical_traffic()

    show_summary()


# Main execution
def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--once",
        action="store_true"
    )

    parser.add_argument(
        "--integrate-only",
        action="store_true"
    )

    args = parser.parse_args()

    initialize_database()

    if args.integrate_only:

        aggregate_traffic()
        integrate_historical_traffic()
        show_summary()
        return

    if args.once:

        collect()
        return

    print("Live traffic collector started.")
    print("Collection interval: 5 minutes.")
    print("Historical integration enabled.")

    try:

        while True:

            try:

                collect()

            except Exception as error:

                print(f"Collection failed: {error}")

            print(
                "\nWaiting 5 minutes...",
                flush=True
            )

            time.sleep(INTERVAL)

    except KeyboardInterrupt:

        print("\nLive traffic collector stopped.")


if __name__ == "__main__":

    main()