"""Database backends: SQLite for local development, PostgreSQL for production.

Selected by STUDIO_DATABASE_URL:

* unset            -> one SQLite file per database (the original local layout)
* postgresql://... -> shared PostgreSQL schema (STUDIO_DATABASE_SCHEMA, default
                      "studio"), migrated on first use, with row-level security
                      isolating workspaces.

Both expose the same interface the application already uses:

    with database.connection(write=True) as db:
        row = db.execute("SELECT * FROM lines WHERE id=?", (line_id,)).fetchone()
        row["text"], row[0], dict(row)

Application SQL is written once, in the SQLite dialect with ? placeholders.
For PostgreSQL a small, cached translator rewrites the handful of SQLite-only
constructs (see _translate). Write transactions take a per-workspace advisory
lock, matching SQLite's one-writer-per-database semantics the code relies on.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
APP_ROLE = "studio_app"
INTERNAL_COLUMNS = frozenset({"workspace_id", "seq"})


def database_url() -> str:
    return os.getenv("STUDIO_DATABASE_URL", "").strip()


def is_postgres() -> bool:
    return database_url().startswith(("postgres://", "postgresql://"))


def _data_root() -> Path:
    from .store import ROOT  # local import: store imports this module

    return Path(os.getenv("STUDIO_DATA_DIR") or (ROOT / ".data")).resolve()


def workspace_key(directory: Path) -> str:
    """Stable tenant key: the workspace path relative to the data directory.

    For accounts this is exactly the auth layer's workspace ("users/<id>", or
    "." for the legacy first account), so keys survive moving the data dir.
    """
    return os.path.relpath(Path(directory).resolve(), _data_root())


def open_database(directory: Path, filename: str, tenant: bool):
    """Database for a workspace (tenant=True) or for global account tables."""
    if is_postgres():
        schema = os.getenv("STUDIO_DATABASE_SCHEMA", "studio").strip() or "studio"
        if schema == "auto":
            # Test isolation: one schema per directory, migrated on first use.
            root = str(Path(directory).resolve())
            schema = "t_" + hashlib.sha1(root.encode()).hexdigest()[:16]
        return PostgresDatabase(database_url(), schema, workspace_key(directory) if tenant else None)
    return SQLiteDatabase(Path(directory) / filename)


# --------------------------------------------------------------------- SQLite

class SQLiteDatabase:
    dialect = "sqlite"

    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def connection(self, write: bool = False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()


# ----------------------------------------------------------------- PostgreSQL

class Row(dict):
    """Dict row that also supports positional access like sqlite3.Row."""

    __slots__ = ("_values",)

    def __init__(self, names, values):
        pairs = [(n, v) for n, v in zip(names, values) if n not in INTERNAL_COLUMNS]
        super().__init__(pairs)
        self._values = [v for _, v in pairs]

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def _row_factory(cursor):
    names = [c.name for c in cursor.description] if cursor.description else []
    return lambda values: Row(names, values)


class _NoRows:
    rowcount = 0
    description = None

    def fetchone(self):
        return None

    def fetchall(self):
        return []

    def __iter__(self):
        return iter(())


_SKIP = re.compile(r"^\s*(PRAGMA\b|BEGIN(\s+(IMMEDIATE|DEFERRED|EXCLUSIVE))?\s*;?\s*$)", re.I)
_INSERT_OR_IGNORE = re.compile(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", re.I)
_NOCASE_EQ = re.compile(r"\b([\w.]+)\s*=\s*\?\s+COLLATE\s+NOCASE\b", re.I)
_ROWID = re.compile(r"\browid\b", re.I)
_CONFLICT = re.compile(r"\bON\s+CONFLICT\s*\((?!\s*workspace_id)", re.I)


@lru_cache(maxsize=1024)
def _translate(sql: str, tenant: bool) -> str | None:
    """SQLite-dialect statement -> PostgreSQL. None means 'no-op here'."""
    if _SKIP.match(sql):
        return None
    out = sql
    if _INSERT_OR_IGNORE.search(out):
        out = _INSERT_OR_IGNORE.sub("INSERT INTO", out).rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    out = _NOCASE_EQ.sub(r"lower(\1)=lower(?)", out)
    out = _ROWID.sub("seq", out)
    if tenant:
        # Uniqueness in workspace tables is per workspace.
        out = _CONFLICT.sub("ON CONFLICT(workspace_id,", out)
    # Placeholders: ? -> %s outside quoted literals; escape literal %.
    result, quote = [], None
    for ch in out:
        if quote:
            result.append("%%" if ch == "%" else ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            result.append(ch)
        elif ch == "?":
            result.append("%s")
        elif ch == "%":
            result.append("%%")
        else:
            result.append(ch)
    return "".join(result)


class _PgConnection:
    def __init__(self, conn, tenant: bool):
        self._conn = conn
        self._tenant = tenant

    def execute(self, sql, params=()):
        statement = _translate(sql, self._tenant)
        if statement is None:
            return _NoRows()
        cur = self._conn.cursor(row_factory=_row_factory)
        cur.execute(statement, tuple(params) if params else None)
        return cur

    def executescript(self, script):
        raise NotImplementedError("PostgreSQL schema changes go in backend/migrations/.")


_pools: dict[str, object] = {}
_migrated: set[str] = set()
_lock = threading.Lock()


def _pool(url: str):
    from psycopg_pool import ConnectionPool

    with _lock:
        pool = _pools.get(url)
        if pool is None:
            size = int(os.getenv("STUDIO_DATABASE_POOL", "8"))
            pool = ConnectionPool(url, min_size=1, max_size=max(2, size), open=True,
                                  kwargs={"autocommit": True})
            _pools[url] = pool
        return pool


def migrate(url: str, schema: str) -> list[str]:
    """Apply pending migrations to a schema. Safe to call concurrently."""
    import psycopg
    from psycopg import sql

    applied_now = []
    with psycopg.connect(url, autocommit=False) as conn:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                         ("studio-migrate:" + schema,))
            conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(schema)))
            conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations(
                version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
            done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
            for path in sorted(MIGRATIONS.glob("*.sql")):
                if path.stem in done:
                    continue
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (path.stem,))
                applied_now.append(path.stem)
            # The application runs as a role without BYPASSRLS so policies apply
            # even when the login user owns the tables or is a superuser.
            conn.execute(f"""DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                    CREATE ROLE {APP_ROLE} NOLOGIN NOBYPASSRLS;
                END IF;
            END $$""")
            conn.execute(sql.SQL("GRANT {} TO CURRENT_USER").format(sql.Identifier(APP_ROLE)))
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                sql.Identifier(schema), sql.Identifier(APP_ROLE)))
            conn.execute(sql.SQL(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {} TO {}"
            ).format(sql.Identifier(schema), sql.Identifier(APP_ROLE)))
            conn.execute(sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(
                sql.Identifier(schema), sql.Identifier(APP_ROLE)))
    return applied_now


class PostgresDatabase:
    dialect = "postgres"

    def __init__(self, url: str, schema: str, workspace: str | None):
        self.url, self.schema, self.workspace = url, schema, workspace
        key = url + "#" + schema
        if key not in _migrated:
            with _lock:
                if key not in _migrated:
                    migrate(url, schema)
                    _migrated.add(key)

    @contextmanager
    def connection(self, write: bool = False):
        from psycopg import sql

        with _pool(self.url).connection() as conn:
            with conn.transaction():
                conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(APP_ROLE)))
                conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(self.schema)))
                conn.execute("SELECT set_config('app.workspace_id', %s, true)",
                             (self.workspace or "",))
                if write:
                    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                                 (f"studio:{self.schema}:{self.workspace or '<accounts>'}",))
                yield _PgConnection(conn, tenant=self.workspace is not None)
