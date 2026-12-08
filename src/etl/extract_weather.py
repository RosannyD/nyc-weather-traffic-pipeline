"""EXTRACT weather: copy the Weather role's historical table into raw_weather_hourly.

    python -m src.etl.extract_weather                  # data/pipeline.db from the dev branch, read with git
    python -m src.etl.extract_weather --sqlite other.db

Source: table weather_historical in data/pipeline.db, which the Weather role keeps on the
dev branch (src/pipeline/fetch_historical_weather.py: Open-Meteo archive, all five boroughs,
hourly, Dec 2021 - Nov 2026). This branch doesn't hold that file: if data/pipeline.db isn't
in your folder, it is read from origin/dev with git into a temp file, so nothing is added to
your branch. Values are copied as-is; cleaning happens in clean.py.
"""

import argparse
import os
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import pandas as pd

from src.etl.db import ROOT, get_engine, run_log, upsert

RAW_COLS = ["borough", "time_nyc", "temp_f", "feels_like_f", "humidity_pct", "precip_1h_in",
            "rain_1h_in", "snowfall_1h_in", "clouds_pct", "wind_speed_mph", "wind_gust_mph"]
LOCAL_SQLITE = ROOT / "data" / "pipeline.db"
DEV_REF, DEV_PATH = "origin/dev", "data/pipeline.db"


def _git(*args, timeout=180):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}   # never hang on a login prompt
    try:
        return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None


def sqlite_from_dev() -> str:
    """Copy data/pipeline.db from origin/dev into a temp file and return its path."""
    _git("fetch", "--quiet", "origin", "dev")          # get the newest copy; fine if offline
    blob = _git("show", f"{DEV_REF}:{DEV_PATH}")
    if blob is None or blob.returncode != 0 or not blob.stdout:
        raise SystemExit(f"Weather data not found: {LOCAL_SQLITE} doesn't exist and {DEV_REF}:{DEV_PATH} "
                         "couldn't be read.\nRun this inside your clone of the repo (git fetch origin dev), "
                         "or pass --sqlite PATH to a copy of pipeline.db.")
    path = Path(tempfile.gettempdir()) / "nyc_pipeline_weather_from_dev.db"
    path.write_bytes(blob.stdout)
    print(f"extract_weather: read {DEV_PATH} from {DEV_REF} ({len(blob.stdout) / 1e6:.1f} MB)")
    return str(path)


def resolve_sqlite(arg: str | None) -> tuple[str, str]:
    """(path to open, label for the run log)."""
    if arg:
        return arg, arg
    if LOCAL_SQLITE.is_file():
        return str(LOCAL_SQLITE), str(LOCAL_SQLITE)
    return sqlite_from_dev(), f"{DEV_REF}:{DEV_PATH}"


def read_sqlite(path: str) -> pd.DataFrame:
    if not Path(path).is_file():
        raise SystemExit(f"SQLite file not found: {path}")
    with sqlite3.connect(path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "weather_historical" not in tables:
            raise SystemExit(f"{path} has no weather_historical table. The Weather role creates it with "
                             "src/pipeline/fetch_historical_weather.py on the dev branch.")
        return pd.read_sql("SELECT * FROM weather_historical", conn)


def to_raw(df: pd.DataFrame, source: str) -> pd.DataFrame:
    out = df.copy()
    for c in RAW_COLS:
        if c not in out.columns:
            out[c] = pd.NA
    out = out[RAW_COLS]
    out["borough"] = out["borough"].astype(str)
    out["time_nyc"] = out["time_nyc"].astype(str)
    out["source"] = source
    # the raw table is keyed on (borough, time_nyc) and MySQL compares text case-insensitively,
    # so 'manhattan' and 'Manhattan' at the same time are the same row: keep the last copy
    key = out["borough"].str.strip().str.lower() + "|" + out["time_nyc"]
    return out[~key.duplicated(keep="last")]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sqlite", help="a copy of pipeline.db (default: data/pipeline.db, else the one on dev)")
    args = ap.parse_args(argv)

    engine = get_engine()
    path, label = resolve_sqlite(args.sqlite)
    src = read_sqlite(path)
    raw = to_raw(src, "pipeline.db:weather_historical")
    with run_log(engine, "extract_weather", label) as run:
        run["rows_in"] = len(src)
        run["rows_out"] = upsert(engine, "raw_weather_hourly", raw, ["borough", "time_nyc"])
        run["message"] = f"{len(src) - len(raw)} duplicate rows dropped"
    print(f"extract_weather: {run['rows_out']:,} rows -> raw_weather_hourly "
          f"({raw['time_nyc'].min()} to {raw['time_nyc'].max()}, {run['message']})")


if __name__ == "__main__":
    main()
