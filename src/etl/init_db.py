"""Create the database (if missing) and all tables.

    python -m src.etl.init_db
    python -m src.etl.init_db --create-reader PREFIX.reader --reader-password '...'

Works for a MySQL server you run yourself and hosted MySQL-compatible databases (TiDB Cloud).
--create-reader also makes a read-only account for teammates (R, Tableau).
"""

import argparse
import re

from src.etl.db import ROOT, database_name, get_engine

SCHEMA = ROOT / "sql" / "schema.sql"


def statements(sql: str):
    """Split schema.sql into single statements (it has no procedures, so ';' is enough)."""
    # drop "-- comments" (whole-line and end-of-line) first, so a ';' or quote inside one can't break the split
    lines = [re.sub(r"(^|\s)--\s.*$", "", ln) for ln in sql.splitlines()]
    for stmt in "\n".join(lines).split(";"):
        if stmt.strip():
            yield stmt.strip()


def ensure_database() -> None:
    db = database_name()
    if not re.fullmatch(r"[A-Za-z0-9_]+", db):
        raise SystemExit(f"MYSQL_DATABASE must be letters, digits or _ only (got {db!r})")
    with get_engine(with_database=False).begin() as conn:
        conn.exec_driver_sql(f"CREATE DATABASE IF NOT EXISTS `{db}`")


def create_reader(user: str, password: str) -> None:
    db = database_name()
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", user):
        raise SystemExit(f"Reader user name has unexpected characters: {user!r}")
    with get_engine().begin() as conn:
        conn.exec_driver_sql(f"CREATE USER IF NOT EXISTS '{user}'@'%%' IDENTIFIED BY %s", (password,))
        conn.exec_driver_sql(f"ALTER USER '{user}'@'%%' IDENTIFIED BY %s", (password,))
        conn.exec_driver_sql(f"GRANT SELECT ON `{db}`.* TO '{user}'@'%%'")
    print(f"Read-only user {user} can now SELECT from every table and view in {db}.")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--create-reader", metavar="USER", help="also create/update a read-only user")
    ap.add_argument("--reader-password", help="password for --create-reader")
    args = ap.parse_args(argv)
    if args.create_reader and not args.reader_password:
        ap.error("--create-reader needs --reader-password")

    ensure_database()
    engine = get_engine()
    stmts = list(statements(SCHEMA.read_text()))
    with engine.begin() as conn:
        for stmt in stmts:
            conn.exec_driver_sql(stmt)
        tables = [r[0] for r in conn.exec_driver_sql("SHOW FULL TABLES")]
    print(f"Applied {len(stmts)} statements from {SCHEMA.name} to database {database_name()}.")
    print("Objects now in the database:", ", ".join(sorted(tables)))

    if args.create_reader:
        create_reader(args.create_reader, args.reader_password)


if __name__ == "__main__":
    main()
