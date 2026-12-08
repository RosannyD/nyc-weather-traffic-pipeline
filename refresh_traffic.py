from pathlib import Path
import time

import pandas as pd
import requests

TRAFFIC_URL = "https://data.cityofnewyork.us/resource/i4gi-tjb9.json"
PROJECT_DIR = Path(__file__).resolve().parent
RAW_DIR = PROJECT_DIR / "data" / "raw"
PROCESSED_DIR = PROJECT_DIR / "data" / "processed"
PAGE_LIMIT = 50_000
TRAFFIC_COLUMNS = [
    "id",
    "speed",
    "travel_time",
    "status",
    "data_as_of",
    "link_id",
    "borough",
    "link_name",
]


def get_json(params):
    for attempt in range(3):
        response = requests.get(TRAFFIC_URL, params=params, timeout=30)
        if response.status_code != 503 or attempt == 2:
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, list):
                raise ValueError("NYC OpenData returned a non-list response.")
            return result
        time.sleep(2**attempt)

    raise RuntimeError("NYC OpenData request failed after retries.")


def fetch_latest_snapshot():
    latest_rows = get_json(
        {
            "$select": "data_as_of",
            "$order": "data_as_of DESC",
            "$limit": 1,
        }
    )
    if not latest_rows:
        raise ValueError("NYC OpenData returned no traffic records.")

    timestamp = latest_rows[0]["data_as_of"]
    records = get_json(
        {
            "$select": ",".join(TRAFFIC_COLUMNS),
            "$where": f"data_as_of = '{timestamp}'",
            "$order": "link_id",
            "$limit": PAGE_LIMIT,
        }
    )
    if not records:
        raise ValueError(f"No traffic observations found for {timestamp}.")
    return timestamp, pd.DataFrame.from_records(records)


def clean_traffic(traffic):
    missing = set(TRAFFIC_COLUMNS).difference(traffic.columns)
    if missing:
        raise ValueError(f"NYC OpenData response is missing columns: {sorted(missing)}")

    traffic = traffic[TRAFFIC_COLUMNS].copy()
    traffic["data_as_of"] = pd.to_datetime(traffic["data_as_of"], errors="coerce")
    traffic["speed"] = pd.to_numeric(traffic["speed"], errors="coerce")
    traffic["travel_time"] = pd.to_numeric(traffic["travel_time"], errors="coerce")
    traffic["status"] = pd.to_numeric(traffic["status"], errors="coerce")
    traffic["borough"] = traffic["borough"].fillna("Unknown")
    traffic["hour"] = traffic["data_as_of"].dt.floor("h")
    traffic["is_valid"] = (
        traffic["data_as_of"].notna()
        & traffic["link_id"].notna()
        & traffic["status"].eq(0)
        & traffic["speed"].ge(0)
        & traffic["travel_time"].gt(0)
    )
    return traffic


def main():
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    timestamp, raw_traffic = fetch_latest_snapshot()
    cleaned_traffic = clean_traffic(raw_traffic)
    valid_traffic = cleaned_traffic[cleaned_traffic["is_valid"]]

    hourly = (
        valid_traffic.groupby("hour")
        .agg(
            valid_observations=("link_id", "size"),
            mean_speed=("speed", "mean"),
            mean_travel_time=("travel_time", "mean"),
        )
        .reset_index()
    )
    borough_hourly = (
        valid_traffic.groupby(["hour", "borough"])
        .agg(
            valid_observations=("link_id", "size"),
            mean_speed=("speed", "mean"),
            mean_travel_time=("travel_time", "mean"),
        )
        .reset_index()
    )

    raw_traffic.to_csv(RAW_DIR / "nyc_traffic_latest.csv", index=False)
    cleaned_traffic.to_csv(
        PROCESSED_DIR / "nyc_traffic_latest_clean.csv", index=False
    )
    hourly.to_csv(PROCESSED_DIR / "nyc_traffic_latest_hourly.csv", index=False)
    borough_hourly.to_csv(
        PROCESSED_DIR / "nyc_traffic_latest_hourly_by_borough.csv", index=False
    )

    print(f"Fetched {len(raw_traffic):,} rows; latest data_as_of: {timestamp}")
    print(f"Cleaned {int(cleaned_traffic['is_valid'].sum()):,} valid rows.")
    print(f"Saved latest raw data to {RAW_DIR / 'nyc_traffic_latest.csv'}")
    print(f"Saved cleaned data under {PROCESSED_DIR}")


if __name__ == "__main__":
    main()
