"""Run the whole pipeline: schema -> extract -> clean -> merge -> quality report.

    python -m src.etl.run_pipeline --winters 2024-2026          # weather + 2 winters of traffic, all boroughs (~20 min)
    python -m src.etl.run_pipeline --winters 2021-2026          # all 5 winters (~50 min the first time)
    python -m src.etl.run_pipeline                              # re-clean/merge what's already loaded
    python -m src.etl.run_pipeline --traffic-csv data/raw/nyc_traffic_latest.csv

Every step can also be run on its own (see ETL_README.md). Re-running is safe:
raw tables are upserted on their natural keys, clean/merged tables are rebuilt.
"""

import argparse

from src.etl import clean, extract_traffic, extract_weather, init_db, merge, quality_checks


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sqlite", help="weather source: a copy of pipeline.db (default: read it from the dev branch)")
    ap.add_argument("--skip-weather", action="store_true", help="don't re-copy weather from pipeline.db")
    ap.add_argument("--winters", metavar="YYYY-YYYY", help="download DOT traffic for every Dec-Feb in this range")
    ap.add_argument("--start", help="download DOT traffic from this day (with --end)")
    ap.add_argument("--end", help="last day for --start")
    ap.add_argument("--traffic-csv", help="also load a refresh_traffic.py readings CSV")
    ap.add_argument("--borough", default="all", help="traffic borough: 'all' (default) or one borough")
    args = ap.parse_args()

    print("== 1/5 schema"); init_db.main([])
    print("== 2/5 extract")
    if not args.skip_weather:
        extract_weather.main(["--sqlite", args.sqlite] if args.sqlite else [])
    if args.winters:
        extract_traffic.main(["--winters", args.winters, "--borough", args.borough])
    if args.start:
        extract_traffic.main(["--start", args.start, "--end", args.end or args.start, "--borough", args.borough])
    if args.traffic_csv:
        extract_traffic.main(["--from-csv", args.traffic_csv])
    print("== 3/5 clean"); clean.main([])
    print("== 4/5 merge"); merge.main([])
    print("== 5/5 quality report"); quality_checks.main([])


if __name__ == "__main__":
    main()
