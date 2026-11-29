"""Copy a SQLite data directory into PostgreSQL.

    STUDIO_DATABASE_URL=postgresql://... python scripts/migrate_to_postgres.py [--data .data]

* Applies the schema migrations first.
* Copies accounts (users, sessions, memberships, invitations) and every
  workspace database (users/<id>/studio.sqlite3, plus a legacy root
  studio.sqlite3) under its workspace key.
* Each workspace is copied in one transaction and verified by row counts.
  A workspace that already has data in PostgreSQL is skipped, so the script
  is safe to re-run.
* Audio, images and exports stay where they are on disk; keep STUDIO_DATA_DIR
  pointing at the same directory.

Run it with the studio stopped so nothing changes mid-copy.
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ACCOUNT_TABLES = ["users", "sessions", "project_memberships", "project_invitations"]
# Parent tables before children (foreign keys are checked immediately).
WORKSPACE_TABLES = [
    "projects", "scenes", "scene_movies", "scene_projects", "lines", "takes", "jobs",
    "markers", "reviews", "characters", "archived_characters", "voice_versions",
    "custom_sounds", "exports",
]
SKIP_COLUMNS = {"workspace_id", "seq"}
# Marker ids are per-database counters in SQLite; PostgreSQL assigns new ones.
GENERATED = {"markers": {"id"}}


def sqlite_rows(path, table):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            return [], []
        rows = db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
        cols = [c[1] for c in db.execute(f"PRAGMA table_info({table})")]
        return cols, [dict(r) for r in rows]
    finally:
        db.close()


def pg_columns(conn, table):
    return {r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=%s",
        (table,))}


def copy_table(conn, table, cols, rows):
    from psycopg import sql

    if not rows:
        return 0
    target = pg_columns(conn, table) - SKIP_COLUMNS - GENERATED.get(table, set())
    use = [c for c in cols if c in target]
    if table == "projects":
        # SQLite allowed any text; PostgreSQL checks the project kind.
        kinds = {"film", "series", "education", "advertising", "audiobook", "game", "podcast", "other"}
        for r in rows:
            r["kind"] = (r.get("kind") or "film").strip().lower()
            if r["kind"] not in kinds:
                r["kind"] = "other"
    statement = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING").format(
        sql.Identifier(table),
        sql.SQL(",").join(map(sql.Identifier, use)),
        sql.SQL(",").join(sql.Placeholder() * len(use)),
    )
    with conn.cursor() as cur:
        cur.executemany(statement, [tuple(r.get(c) for c in use) for r in rows])
    return len(rows)


def begin(conn, schema, workspace):
    from psycopg import sql

    conn.execute("SET LOCAL ROLE studio_app")
    conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(schema)))
    conn.execute("SELECT set_config('app.workspace_id', %s, true)", (workspace,))


def main():
    import psycopg
    from backend.db import migrate

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path(os.getenv("STUDIO_DATA_DIR") or ".data"))
    parser.add_argument("--url", default=os.getenv("STUDIO_DATABASE_URL", ""))
    parser.add_argument("--schema", default=os.getenv("STUDIO_DATABASE_SCHEMA", "studio"))
    args = parser.parse_args()
    if not args.url.startswith(("postgres://", "postgresql://")):
        parser.error("Set STUDIO_DATABASE_URL (or --url) to a PostgreSQL connection string.")
    data = args.data.resolve()
    auth_db = data / "auth.sqlite3"
    if not auth_db.is_file() and not (data / "studio.sqlite3").is_file():
        parser.error(f"No Voice Studio SQLite data found in {data}.")

    applied = migrate(args.url, args.schema)
    print(f"schema '{args.schema}': {'applied ' + ', '.join(applied) if applied else 'up to date'}")

    workspaces = []
    with psycopg.connect(args.url) as conn:
        if auth_db.is_file():
            with conn.transaction():
                begin(conn, args.schema, "")
                for table in ACCOUNT_TABLES:
                    cols, rows = sqlite_rows(auth_db, table)
                    n = copy_table(conn, table, cols, rows)
                    print(f"  accounts.{table}: {n}")
            _, users = sqlite_rows(auth_db, "users")
            workspaces = [u["workspace"] for u in users]
        if (data / "studio.sqlite3").is_file() and "." not in workspaces:
            workspaces.append(".")

        failures = 0
        for workspace in workspaces:
            source = (data / workspace / "studio.sqlite3").resolve()
            if not source.is_file():
                print(f"workspace {workspace}: no database yet (account never opened the studio)")
                continue
            try:
                with conn.transaction():
                    begin(conn, args.schema, workspace)
                    if conn.execute("SELECT 1 FROM scenes LIMIT 1").fetchone():
                        print(f"workspace {workspace}: already in PostgreSQL, skipped")
                        continue
                    copied = {}
                    for table in WORKSPACE_TABLES:
                        cols, rows = sqlite_rows(source, table)
                        copied[table] = copy_table(conn, table, cols, rows)
                    for table, n in copied.items():
                        have = conn.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
                        if have != n:
                            raise RuntimeError(f"{table}: copied {n} rows but found {have}")
                print(f"workspace {workspace}: " + ", ".join(f"{t} {n}" for t, n in copied.items() if n))
            except Exception as exc:  # report and continue with the next workspace
                failures += 1
                print(f"workspace {workspace}: FAILED, nothing copied ({type(exc).__name__}: {exc})")
    if failures:
        raise SystemExit(f"{failures} workspace(s) failed. Fix the data and re-run; finished ones are skipped.")
    print("Done. Start the studio with STUDIO_DATABASE_URL set; media stays in", data)


if __name__ == "__main__":
    main()
