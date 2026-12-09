"""Collect MTA subway ridership and LIRR occupancy into data/pipeline.db (same style as refresh_traffic.py).

    python refresh_mta.py inspect --source lirr          # print real column names + 3 rows (run this first)
    python refresh_mta.py collect --source both --start 2025-11-01 --end 2026-12-01
    python refresh_mta.py collect --source lirr --lirr-time-col <col> --lirr-occ-col <col>

Tables written (upserted, safe to re-run; finished windows are skipped via mta_collection_log):
    subway_hourly(hour, ridership, stations)          hourly entries at the corridor stations (STATION_LIKE)
    lirr_hourly(hour, mean_occupancy, max_occupancy, trips)   hourly aggregate of trip-level maximum occupancy
Set NYC_APP_TOKEN in .env (already used by the traffic collector) to avoid 429/503 responses.
"""
import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd
import requests

try:
    from dotenv import load_dotenv
    load_dotenv(".env")
except ImportError:
    pass

PROJECT_DIR = Path(__file__).resolve().parent
DB_PATH = PROJECT_DIR / "data" / "pipeline.db"
SODA_URL = "https://data.ny.gov/resource/{}.json"
PAGE_LIMIT = 50000

# MTA Subway Hourly Ridership: 2020-2024, then "Beginning 2025" (ids from data.ny.gov; confirm with `inspect`)
SUBWAY_DATASETS = [("wujg-7c2s", pd.Timestamp("2020-01-01"), pd.Timestamp("2025-01-01")),
                   ("5wq4-mkjj", pd.Timestamp("2025-01-01"), pd.Timestamp("2100-01-01"))]
# Station-complex name fragments along the E-train / Jamaica corridor (matched case-insensitively; verify names)
STATION_LIKE = ["JAMAICA", "SUTPHIN", "BRIARWOOD", "KEW GARDENS"]
# MTA LIRR Trip-Level Occupancy: Beginning July 2022 (maximum customer occupancy per revenue trip)
LIRR_DATASET = "73th-g5ad"


def get_json(dataset, params):
    headers = {"X-App-Token": os.environ["NYC_APP_TOKEN"]} if os.getenv("NYC_APP_TOKEN") else {}
    for attempt in range(3):
        try:
            r = requests.get(SODA_URL.format(dataset), params=params, headers=headers, timeout=120)
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            if not r.ok:
                print(r.text)
            r.raise_for_status()
            result = r.json()
            if not isinstance(result, list):
                raise ValueError("Invalid API response.")
            return result
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def paged(dataset, params):
    rows, offset = [], 0
    while True:
        batch = get_json(dataset, {**params, "$limit": PAGE_LIMIT, "$offset": offset})
        rows.extend(batch)
        if len(batch) < PAGE_LIMIT:
            return pd.DataFrame(rows)
        offset += len(batch)


def initialize_database():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=60)
    con.executescript("""
        CREATE TABLE IF NOT EXISTS subway_hourly (hour TEXT PRIMARY KEY, ridership REAL NOT NULL, stations TEXT);
        CREATE TABLE IF NOT EXISTS lirr_hourly (hour TEXT PRIMARY KEY, mean_occupancy REAL NOT NULL,
                                                max_occupancy REAL NOT NULL, trips INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS mta_collection_log (source TEXT, window_start TEXT, raw_records INTEGER,
                                                       hourly_records INTEGER, PRIMARY KEY (source, window_start));
    """)
    con.commit()
    return con


# ------------------------------------------------------------------ subway
def fetch_subway(dataset, start, end):
    stations = " OR ".join(f"upper(station_complex) like '%{s}%'" for s in STATION_LIKE)
    df = paged(dataset, {
        "$select": "transit_timestamp, sum(ridership) AS ridership",
        "$where": f"transit_timestamp >= '{start.isoformat()}' AND transit_timestamp < '{end.isoformat()}' AND ({stations})",
        "$group": "transit_timestamp", "$order": "transit_timestamp"})
    if df.empty:
        return df
    df["hour"] = pd.to_datetime(df["transit_timestamp"], errors="coerce").dt.floor("h")
    df["ridership"] = pd.to_numeric(df["ridership"], errors="coerce")
    return df.dropna(subset=["hour", "ridership"]).groupby("hour", as_index=False)["ridership"].sum()


# -------------------------------------------------------------------- LIRR
def detect_lirr_columns(sample, time_col=None, occ_col=None):
    cols = list(sample.columns)
    if time_col is None:
        # Several columns can look like timestamps (service date at midnight, departure, arrival...).
        # Pick the one whose values spread over the most hours of the day: a service date has only hour 0.
        best, best_spread = None, 1
        for c in cols:
            if not any(k in c.lower() for k in ("time", "date", "depart", "arriv")):
                continue
            parsed = pd.to_datetime(sample[c], errors="coerce")
            if parsed.notna().mean() <= 0.9:
                continue
            spread = parsed.dt.hour.nunique()
            if spread > best_spread or (spread == best_spread and best is not None and "depart" in c.lower()):
                best, best_spread = c, spread
        time_col = best
    if occ_col is None:
        pref = [c for c in cols if "occup" in c.lower()]
        occ_col = next((c for c in pref if any(k in c.lower() for k in ("pct", "percent", "peak", "max"))),
                       pref[0] if pref else None)
    if time_col is None or occ_col is None:
        sys.exit(f"Could not detect the LIRR time/occupancy columns (the time column must vary by hour, not be a "
                 f"date only). Available: {cols}\n"
                 "Re-run with --lirr-time-col and --lirr-occ-col.")
    return time_col, occ_col


def fetch_lirr(start, end, time_col, occ_col):
    df = paged(LIRR_DATASET, {
        "$select": f"{time_col}, {occ_col}",
        "$where": f"{time_col} >= '{start.isoformat()}' AND {time_col} < '{end.isoformat()}'",
        "$order": time_col})
    if df.empty:
        return df, df
    df["hour"] = pd.to_datetime(df[time_col], errors="coerce").dt.floor("h")
    df["occ"] = pd.to_numeric(df[occ_col], errors="coerce")
    df = df.dropna(subset=["hour", "occ"])
    hourly = df.groupby("hour").agg(mean_occupancy=("occ", "mean"), max_occupancy=("occ", "max"),
                                    trips=("occ", "size")).reset_index()
    return df, hourly


# ---------------------------------------------------------------- orchestration
def windows(start, end, days):
    edges = set(pd.date_range(start, end, freq=f"{days}D")) | {start, end}
    edges |= {b for _, b, _ in SUBWAY_DATASETS if start < b < end}      # never straddle the dataset switch
    edges = sorted(edges)
    return list(zip(edges[:-1], edges[1:]))


def done(con, source, start):
    return con.execute("SELECT 1 FROM mta_collection_log WHERE source=? AND window_start=?",
                       (source, str(start.date()))).fetchone() is not None


def collect(args):
    con = initialize_database()
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    sources = ["subway", "lirr"] if args.source == "both" else [args.source]
    lirr_cols = None
    for w0, w1 in windows(start, end, args.batch_days):
        for src in sources:
            if done(con, src, w0):
                print(f"Skipping {src} {w0.date()}: already collected.")
                continue
            print(f"Fetching {src} {w0.date()} -> {w1.date()} ...", flush=True)
            if src == "subway":
                ds = next(d for d, a, b in SUBWAY_DATASETS if a <= w0 < b)
                hourly = fetch_subway(ds, w0, w1)
                raw_n = len(hourly)
                rows = [(h.strftime("%Y-%m-%d %H:%M:%S"), float(r), ",".join(STATION_LIKE))
                        for h, r in zip(hourly.get("hour", []), hourly.get("ridership", []))]
                sql = ("INSERT INTO subway_hourly VALUES (?,?,?) ON CONFLICT(hour) DO UPDATE SET "
                       "ridership=excluded.ridership, stations=excluded.stations")
            else:
                if lirr_cols is None:
                    sample = pd.DataFrame(get_json(LIRR_DATASET, {"$limit": 50}))
                    lirr_cols = detect_lirr_columns(sample, args.lirr_time_col, args.lirr_occ_col)
                    print(f"  LIRR columns: time={lirr_cols[0]!r}, occupancy={lirr_cols[1]!r}")
                raw, hourly = fetch_lirr(w0, w1, *lirr_cols)
                raw_n = len(raw)
                rows = [(h.strftime("%Y-%m-%d %H:%M:%S"), float(m), float(x), int(n)) for h, m, x, n in
                        zip(hourly.get("hour", []), hourly.get("mean_occupancy", []),
                            hourly.get("max_occupancy", []), hourly.get("trips", []))]
                sql = ("INSERT INTO lirr_hourly VALUES (?,?,?,?) ON CONFLICT(hour) DO UPDATE SET "
                       "mean_occupancy=excluded.mean_occupancy, max_occupancy=excluded.max_occupancy, trips=excluded.trips")
            if not rows:
                print(f"  No records for {src} in this window.")
                continue
            with con:
                con.executemany(sql, rows)
                con.execute("INSERT OR REPLACE INTO mta_collection_log VALUES (?,?,?,?)",
                            (src, str(w0.date()), raw_n, len(rows)))
            print(f"  Saved {len(rows):,} hourly rows ({raw_n:,} source rows).", flush=True)
    for t in ("subway_hourly", "lirr_hourly"):
        print(t, con.execute(f"SELECT COUNT(*), MIN(hour), MAX(hour) FROM {t}").fetchone())


def inspect(args):
    ds = LIRR_DATASET if args.source == "lirr" else SUBWAY_DATASETS[-1][0]
    df = pd.DataFrame(get_json(ds, {"$limit": 3}))
    print(f"Dataset {ds}: columns = {list(df.columns)}")
    print(df.to_string())


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--source", choices=["subway", "lirr", "both"], default="both")
    c.add_argument("--start", default="2025-11-01")
    c.add_argument("--end", default=str(pd.Timestamp.today().date()))
    c.add_argument("--batch-days", type=int, default=7)
    c.add_argument("--lirr-time-col")
    c.add_argument("--lirr-occ-col")
    c.set_defaults(fn=collect)
    i = sub.add_parser("inspect")
    i.add_argument("--source", choices=["subway", "lirr"], default="lirr")
    i.set_defaults(fn=inspect)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
