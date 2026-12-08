"""Shared helpers: database connection, borough names, upserts, run logging."""

import os
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

BOROUGHS = ("Bronx", "Brooklyn", "Manhattan", "Queens", "Staten Island")
_BOROUGH_LOOKUP = {b.lower(): b for b in BOROUGHS}
_BOROUGH_LOOKUP.update({"the bronx": "Bronx", "staten is": "Staten Island"})


def database_name() -> str:
    return os.getenv("MYSQL_DATABASE", "nyc_pipeline")


def _ssl_args() -> dict:
    """TLS for a hosted database (TiDB Cloud etc.). Off for a local server.

    MYSQL_SSL=true turns it on. MYSQL_SSL_CA may point at a downloaded CA file;
    if empty, the standard public CA bundle is used (works for TiDB Cloud).
    """
    if os.getenv("MYSQL_SSL", "false").strip().lower() not in ("1", "true", "yes"):
        return {}
    import certifi

    return {
        "ssl_ca": os.getenv("MYSQL_SSL_CA") or certifi.where(),
        "ssl_verify_cert": True,
        "ssl_verify_identity": True,
    }


def get_engine(with_database: bool = True) -> Engine:
    url = URL.create(
        "mysql+pymysql",
        username=os.getenv("MYSQL_USER", "etl"),
        password=os.getenv("MYSQL_PASSWORD", "etlpass"),
        host=os.getenv("MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        database=database_name() if with_database else None,
        query={"charset": "utf8mb4"},
    )
    return create_engine(url, pool_pre_ping=True, pool_recycle=280, connect_args=_ssl_args())


def normalize_borough(values: pd.Series) -> pd.Series:
    """'MANHATTAN ', 'staten island' -> canonical name; anything else -> NaN."""
    return values.astype("string").str.strip().str.lower().map(_BOROUGH_LOOKUP)


def upsert(engine: Engine, table: str, df: pd.DataFrame, key_cols: list[str], chunk: int = 5000) -> int:
    """Insert rows; when the key already exists, overwrite the other columns.

    Re-running a step for the same dates therefore updates rows instead of duplicating them.
    """
    if df.empty:
        return 0
    cols = list(df.columns)
    col_sql = ", ".join(f"`{c}`" for c in cols)
    val_sql = ", ".join(f":{c}" for c in cols)
    updates = [c for c in cols if c not in key_cols]
    if updates:
        upd_sql = ", ".join(f"`{c}` = VALUES(`{c}`)" for c in updates)
        sql = f"INSERT INTO `{table}` ({col_sql}) VALUES ({val_sql}) ON DUPLICATE KEY UPDATE {upd_sql}"
    else:
        sql = f"INSERT IGNORE INTO `{table}` ({col_sql}) VALUES ({val_sql})"
    records = df.astype(object).where(df.notna(), None).to_dict("records")
    stmt = text(sql)
    with engine.begin() as conn:
        for i in range(0, len(records), chunk):
            conn.execute(stmt, records[i : i + chunk])
    return len(records)


def replace_table(engine: Engine, table: str, df: pd.DataFrame, chunk: int = 5000) -> int:
    """Empty a table and insert df (used for derived tables that are rebuilt every run)."""
    with engine.begin() as conn:
        conn.execute(text(f"DELETE FROM `{table}`"))
    return upsert(engine, table, df, key_cols=list(df.columns)[:2], chunk=chunk)


@contextmanager
def run_log(engine: Engine, step: str, params: str = ""):
    """Record each step in etl_runs.

        with run_log(engine, "clean_weather") as run:
            run["rows_in"] = ...; run["rows_out"] = ...; run["message"] = "..."
    """
    run = {"rows_in": None, "rows_out": None, "message": None}
    with engine.begin() as conn:
        run_id = conn.execute(
            text("INSERT INTO etl_runs (step, params, status, started_at) VALUES (:s, :p, 'running', :t)"),
            {"s": step, "p": params[:255], "t": datetime.now()},
        ).lastrowid
    try:
        yield run
    except Exception as exc:
        _finish(engine, run_id, run, "failed", repr(exc)[:2000])
        raise
    _finish(engine, run_id, run, "ok", run["message"])


def _finish(engine, run_id, run, status, message):
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE etl_runs SET rows_in = :ri, rows_out = :ro, status = :st, message = :m, "
                 "finished_at = :t WHERE run_id = :id"),
            {"ri": run["rows_in"], "ro": run["rows_out"], "st": status, "m": message,
             "t": datetime.now(), "id": run_id},
        )
