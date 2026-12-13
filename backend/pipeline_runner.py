import subprocess
import sys
import sqlite3
import shutil
import os
import math

from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "pipeline.db"

R_SCRIPT = (
    os.getenv("RSCRIPT_PATH")
    or shutil.which("Rscript")
    or r"C:\Program Files\R\R-4.6.2\bin\Rscript.exe"
)


def execute(command, name):

    print(f"\nRunning: {name}", flush=True)

    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        errors="replace"
    )

    print(result.stdout, flush=True)

    if result.stderr:
        print(result.stderr, flush=True)

    if result.returncode != 0:

        if "yesterday's traffic is incomplete" in result.stderr:

            raise RuntimeError(
                "Required traffic data is unavailable. "
                "Previous forecast preserved. "
                "Try Historical Demonstration mode."
            )

        raise RuntimeError(f"{name} failed.")


def run_pipeline(start=None):

    mode = "historical" if start else "live"

    # Update official historical traffic
    execute(
        [sys.executable, "refresh_traffic.py"],
        "Historical Traffic ETL"
    )

    # Integrate completed real-time traffic hours
    execute(
        [
            sys.executable,
            "refresh_live_traffic.py",
            "--integrate-only"
        ],
        "Live Traffic Integration"
    )

    # Prepare weather collection command
    weather_command = [
        sys.executable,
        "src/pipeline/fetch_hourly_forecast.py"
    ]

    if start:
        weather_command.extend(["--start", start])

    # Validate yesterday's traffic and collect weather
    execute(
        weather_command,
        "Weather ETL"
    )

    # Back up existing predictions
    with sqlite3.connect(DB_PATH, timeout=60) as con:

        existing_forecast = con.execute("""
            SELECT 1
            FROM sqlite_master
            WHERE type = 'table'
            AND name = 'forecast_results'
        """).fetchone()

        con.execute(
            "DROP TABLE IF EXISTS forecast_backup"
        )

        if existing_forecast:

            con.execute("""
                CREATE TABLE forecast_backup AS
                SELECT * FROM forecast_results
            """)

    try:

        # Execute original R models
        execute(
            [
                R_SCRIPT,
                "src/pipeline/modeling/forecast.R"
            ],
            "R Statistical Analysis"
        )

        # Validate Model B predictions
        with sqlite3.connect(DB_PATH, timeout=60) as con:

            rows = con.execute("""
                SELECT
                    borough,
                    time_nyc,
                    predicted_B,
                    yesterday_traffic
                FROM forecast_results
            """).fetchall()

        valid = (
            len(rows) == 30
            and len({row[0] for row in rows}) == 5
            and len({row[1] for row in rows}) == 6
            and len({(row[0], row[1]) for row in rows}) == 30
            and all(
                row[2] is not None
                and row[3] is not None
                and math.isfinite(row[2])
                and math.isfinite(row[3])
                for row in rows
            )
        )

        if not valid:

            raise RuntimeError(
                "Incomplete Model B predictions."
            )

    except Exception:

        # Restore previous forecast if modeling fails
        with sqlite3.connect(DB_PATH, timeout=60) as con:

            con.execute(
                "DROP TABLE IF EXISTS forecast_results"
            )

            if existing_forecast:

                con.execute("""
                    CREATE TABLE forecast_results AS
                    SELECT * FROM forecast_backup
                """)

        raise

    # Synchronize predictions with TiDB
    execute(
        [
            sys.executable,
            "src/pipeline/modeling/sync_mysql.py"
        ],
        "TiDB Synchronization"
    )

    print("\nCompleted successfully", flush=True)

    return {
        "status": "success",
        "mode": mode,
        "message": (
            "Historical demonstration updated successfully"
            if start else
            "Live forecast updated successfully"
        ),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }


if __name__ == "__main__":

    print(run_pipeline())