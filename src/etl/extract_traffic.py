"""EXTRACT traffic: NYC DOT speed readings -> traffic_links + raw_traffic_link_hourly.

Same source as refresh_traffic.py on the data/Traffic_Citi branch (NYC Open Data
i4gi-tjb9), but for any date range, all five boroughs, and counted per sensor link
per hour by the API itself, so years of data stay small (~3,000 rows/day citywide).

    python -m src.etl.extract_traffic --winters 2024-2026          # Dec-Feb of 2024-25 and 2025-26
    python -m src.etl.extract_traffic --start 2025-01-13 --end 2025-01-19
    python -m src.etl.extract_traffic --winters 2021-2026 --borough Manhattan
    python -m src.etl.extract_traffic --from-csv data/processed/nyc_traffic_latest_clean.csv

Each 3-day window = 3 API requests (link list, counts by status, valid-reading averages).
Expect ~10 minutes per winter for all boroughs. Set NYC_APP_TOKEN in .env: without
it the API often answers 503 and the retries slow everything down.

A reading counts as valid if status = 0, 0 < speed <= 80 mph and travel_time > 0.
"""

import argparse
import os
import time
from datetime import date, datetime, timedelta

import pandas as pd
import requests
from sqlalchemy import text

from src.etl.db import get_engine, run_log, upsert

URL = "https://data.cityofnewyork.us/resource/i4gi-tjb9.json"
PAGE = 50_000
WINDOW_DAYS = 3
MAX_SPEED = 80
VALID_SOQL = f"status = '0' AND speed::number > 0 AND speed::number <= {MAX_SPEED} AND travel_time::number > 0"
SESSION = requests.Session()


# ------------------------------------------------------------------ API

def get_json(params: dict, retries: int = 6) -> list:
    headers = {"X-App-Token": os.environ["NYC_APP_TOKEN"]} if os.getenv("NYC_APP_TOKEN") else {}
    for attempt in range(retries):
        r = SESSION.get(URL, params=params, headers=headers, timeout=180)
        if r.status_code == 200:
            return r.json()
        if r.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
            wait = 3 * 2 ** attempt
            print(f"    NYC Open Data answered {r.status_code}; retrying in {wait}s")
            time.sleep(wait)
            continue
        raise RuntimeError(f"i4gi-tjb9 query failed ({r.status_code}): {r.text[:300]}")
    raise RuntimeError("unreachable")


def get_all(params: dict) -> pd.DataFrame:
    """Run a query, following $offset pages until a short page comes back."""
    frames, offset = [], 0
    while True:
        rows = get_json({**params, "$limit": PAGE, "$offset": offset})
        frames.append(pd.DataFrame(rows))
        if len(rows) < PAGE:
            return pd.concat(frames, ignore_index=True)
        offset += PAGE


def fetch_window(start: date, end: date, borough: str | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    where = f"data_as_of >= '{start.isoformat()}T00:00:00' AND data_as_of < '{end.isoformat()}T00:00:00'"
    if borough:
        where += f" AND borough = '{borough}'"
    hour = "date_trunc_ymd(data_as_of) AS day, date_extract_hh(data_as_of) AS hr"

    links = get_all({"$select": "link_id, borough, link_name, min(data_as_of) AS first_seen, "
                                "max(data_as_of) AS last_seen",
                     "$where": where, "$group": "link_id, borough, link_name", "$order": "link_id"})
    counts = get_all({"$select": f"{hour}, link_id, status, count(*) AS n",
                      "$where": where, "$group": "day, hr, link_id, status",
                      "$order": "day, hr, link_id, status"})
    valid = get_all({"$select": f"{hour}, link_id, avg(speed::number) AS avg_speed_valid, "
                                "avg(travel_time::number) AS avg_travel_time_valid, count(*) AS readings_valid",
                     "$where": f"{where} AND {VALID_SOQL}", "$group": "day, hr, link_id",
                     "$order": "day, hr, link_id"})
    return links, link_hours_from_api(counts, valid)


# ------------------------------------------------------------------ shaping

def _hour(df: pd.DataFrame) -> pd.Series:
    return pd.to_datetime(df["day"]).dt.normalize() + pd.to_timedelta(df["hr"].astype(int), unit="h")


def link_hours_from_api(counts: pd.DataFrame, valid: pd.DataFrame) -> pd.DataFrame:
    cols = ["link_id", "hour_nyc", "readings_total", "readings_status_ok", "readings_valid",
            "avg_speed_valid", "avg_travel_time_valid", "source"]
    if counts.empty:
        return pd.DataFrame(columns=cols)
    c = counts.assign(hour_nyc=_hour(counts), n=pd.to_numeric(counts["n"]))
    c["ok"] = c["n"].where(c["status"].astype(str).str.strip() == "0", 0)
    lh = c.groupby(["link_id", "hour_nyc"], as_index=False).agg(readings_total=("n", "sum"),
                                                                 readings_status_ok=("ok", "sum"))
    if not valid.empty:
        v = valid.assign(hour_nyc=_hour(valid))[["link_id", "hour_nyc", "readings_valid",
                                                 "avg_speed_valid", "avg_travel_time_valid"]]
        lh = lh.merge(v, on=["link_id", "hour_nyc"], how="left")
    else:
        lh[["readings_valid", "avg_speed_valid", "avg_travel_time_valid"]] = pd.NA
    lh["readings_valid"] = pd.to_numeric(lh["readings_valid"]).fillna(0).astype(int)
    lh["avg_speed_valid"] = pd.to_numeric(lh["avg_speed_valid"]).round(3)
    lh["avg_travel_time_valid"] = pd.to_numeric(lh["avg_travel_time_valid"]).round(2)
    lh["source"] = "api"
    return lh[cols]


def link_hours_from_readings(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Single readings (refresh_traffic.py CSV) -> the same links + link-hour shape, same rules."""
    df = df.copy()
    df["data_as_of"] = pd.to_datetime(df["data_as_of"], errors="coerce")
    df = df.dropna(subset=["data_as_of", "link_id"])
    df["link_id"] = df["link_id"].astype(str).str.replace(r"\.0$", "", regex=True)
    df = df.drop_duplicates(subset=["link_id", "data_as_of"], keep="last")
    speed = pd.to_numeric(df["speed"], errors="coerce")
    tt = pd.to_numeric(df["travel_time"], errors="coerce")
    ok = pd.to_numeric(df["status"], errors="coerce").eq(0)
    valid = ok & (speed > 0) & (speed <= MAX_SPEED) & (tt > 0)
    df = df.assign(hour_nyc=df["data_as_of"].dt.floor("h"), ok=ok.astype(int), valid=valid.astype(int),
                   vs=speed.where(valid), vt=tt.where(valid))
    lh = (df.groupby(["link_id", "hour_nyc"], as_index=False)
            .agg(readings_total=("ok", "size"), readings_status_ok=("ok", "sum"),
                 readings_valid=("valid", "sum"), avg_speed_valid=("vs", "mean"),
                 avg_travel_time_valid=("vt", "mean")))
    lh["source"] = "csv"
    links = (df.groupby("link_id", as_index=False)
               .agg(borough=("borough", "last"), link_name=("link_name", "last"),
                    first_seen=("data_as_of", "min"), last_seen=("data_as_of", "max")))
    return links, lh


def windows(start: date, end: date, days: int = WINDOW_DAYS):
    cur, stop = start, end + timedelta(days=1)
    while cur < stop:
        nxt = min(cur + timedelta(days=days), stop)
        yield cur, nxt
        cur = nxt


def winter_ranges(spec: str):
    """'2024-2026' -> (2024-12-01, 2025-02-28), (2025-12-01, 2026-02-28)."""
    first, last = (int(x) for x in spec.split("-"))
    for y in range(first, last):
        yield date(y, 12, 1), date(y + 1, 3, 1) - timedelta(days=1)


# ------------------------------------------------------------------ saving

def save_links(engine, links: pd.DataFrame) -> None:
    if links.empty:
        return
    links = links.copy()
    links["first_seen"] = pd.to_datetime(links["first_seen"])
    links["last_seen"] = pd.to_datetime(links["last_seen"])
    sql = text("""
        INSERT INTO traffic_links (link_id, borough, link_name, first_seen, last_seen)
        VALUES (:link_id, :borough, :link_name, :first_seen, :last_seen)
        ON DUPLICATE KEY UPDATE
            borough    = VALUES(borough),
            link_name  = VALUES(link_name),
            first_seen = LEAST(COALESCE(first_seen, VALUES(first_seen)), VALUES(first_seen)),
            last_seen  = GREATEST(COALESCE(last_seen, VALUES(last_seen)), VALUES(last_seen))
    """)
    records = links[["link_id", "borough", "link_name", "first_seen", "last_seen"]]
    records = records.astype(object).where(records.notna(), None).to_dict("records")
    with engine.begin() as conn:
        conn.execute(sql, records)


def save_link_hours(engine, lh: pd.DataFrame, overwrite: bool) -> int:
    """API data overwrites (it is complete for the hour); CSV snapshots never overwrite API hours."""
    if lh.empty:
        return 0
    if overwrite:
        return upsert(engine, "raw_traffic_link_hourly", lh, ["link_id", "hour_nyc"])
    return upsert(engine, "raw_traffic_link_hourly", lh, list(lh.columns))   # all keys -> INSERT IGNORE


# ------------------------------------------------------------------ main

def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--winters", metavar="YYYY-YYYY", help="every Dec-Feb between these years, e.g. 2021-2026")
    src.add_argument("--start", help="first day YYYY-MM-DD (use with --end)")
    src.add_argument("--from-csv", metavar="PATH", help="readings CSV written by refresh_traffic.py")
    ap.add_argument("--end", help="last day YYYY-MM-DD, inclusive")
    ap.add_argument("--borough", default="all", help="'all' (default) or one borough name")
    args = ap.parse_args(argv)

    engine = get_engine()
    if args.from_csv:
        links, lh = link_hours_from_readings(pd.read_csv(args.from_csv, dtype=str))
        with run_log(engine, "extract_traffic", f"csv {args.from_csv}") as run:
            save_links(engine, links)
            run["rows_in"] = int(lh["readings_total"].sum()) if not lh.empty else 0
            run["rows_out"] = save_link_hours(engine, lh, overwrite=False)
        print(f"extract_traffic: {run['rows_in']:,} readings -> {run['rows_out']:,} link-hours from {args.from_csv} "
              "(hours already loaded from the API are kept, not overwritten)")
        return

    if args.start:
        if not args.end:
            ap.error("--start needs --end")
        ranges = [(datetime.strptime(args.start, "%Y-%m-%d").date(),
                   datetime.strptime(args.end, "%Y-%m-%d").date())]
    else:
        ranges = list(winter_ranges(args.winters))

    borough = None if args.borough.lower() == "all" else args.borough
    for first, last in ranges:
        with run_log(engine, "extract_traffic", f"{first}..{last} {args.borough}") as run:
            run["rows_in"] = run["rows_out"] = 0
            for w_start, w_end in windows(first, last):
                links, lh = fetch_window(w_start, w_end, borough)
                save_links(engine, links)
                n = save_link_hours(engine, lh, overwrite=True)
                readings = int(lh["readings_total"].sum()) if not lh.empty else 0
                run["rows_in"] += readings
                run["rows_out"] += n
                print(f"  {w_start}: {readings:,} readings -> {n:,} link-hours")
        print(f"extract_traffic: {run['rows_in']:,} readings -> {run['rows_out']:,} link-hours "
              f"for {first}..{last} ({args.borough})")


if __name__ == "__main__":
    main()
