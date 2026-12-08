"""Export tables from the database to CSV (for Tableau Public, Excel, or anyone offline).

    python -m src.etl.export_csv                    # merged_hourly only
    python -m src.etl.export_csv --all              # every table
    python -m src.etl.export_csv --since 2024-12-01 # only rows from that date on

Files go to reports/exports/.
"""

import argparse

import pandas as pd
from sqlalchemy import text

from src.etl.db import ROOT, get_engine

TABLES = ["merged_hourly", "weather_hourly", "traffic_hourly"]
DATE_COL = {}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true", help="export every table, not just merged_hourly")
    ap.add_argument("--since", help="YYYY-MM-DD: only rows on or after this date")
    args = ap.parse_args()

    out = ROOT / "reports" / "exports"
    out.mkdir(parents=True, exist_ok=True)
    engine = get_engine()
    for t in TABLES if args.all else TABLES[:1]:
        sql, params = f"SELECT * FROM {t}", {}
        if args.since:
            sql += f" WHERE {DATE_COL.get(t, 'hour_nyc')} >= :since"
            params = {"since": args.since}
        df = pd.read_sql(text(sql), engine, params=params)
        path = out / f"{t}.csv"
        df.to_csv(path, index=False)
        print(f"{t}: {len(df):,} rows -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
