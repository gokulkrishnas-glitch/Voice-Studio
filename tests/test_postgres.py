"""PostgreSQL backend: translation, tenancy and row-level security.

The translator tests always run. The database tests run when
STUDIO_DATABASE_URL points at PostgreSQL, e.g. via scripts/test_postgres.sh.
"""

import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from backend.db import _translate, is_postgres, migrate


class TranslatorTests(unittest.TestCase):
    def test_sqlite_dialect_is_rewritten_for_postgres(self):
        cases = {
            "SELECT * FROM t WHERE id=?": "SELECT * FROM t WHERE id=%s",
            "SELECT * FROM jobs ORDER BY rowid LIMIT 1": "SELECT * FROM jobs ORDER BY seq LIMIT 1",
            "SELECT 1 FROM projects WHERE title=? COLLATE NOCASE":
                "SELECT 1 FROM projects WHERE lower(title)=lower(%s)",
            "INSERT OR IGNORE INTO a(x) VALUES(?)": "INSERT INTO a(x) VALUES(%s) ON CONFLICT DO NOTHING",
            "SELECT id FROM l WHERE s LIKE '[%' OR s LIKE '%?'": "SELECT id FROM l WHERE s LIKE '[%%' OR s LIKE '%%?'",
            "INSERT INTO r(take) VALUES(?) ON CONFLICT(take) DO UPDATE SET x=1":
                "INSERT INTO r(take) VALUES(%s) ON CONFLICT(workspace_id,take) DO UPDATE SET x=1",
        }
        for sqlite_sql, postgres_sql in cases.items():
            self.assertEqual(_translate(sqlite_sql, True), postgres_sql, sqlite_sql)
        self.assertIsNone(_translate("PRAGMA foreign_keys=ON", True))
        self.assertIsNone(_translate("BEGIN IMMEDIATE", True))
        # Account tables are global: conflict targets stay as written.
        self.assertEqual(
            _translate("INSERT INTO e(a) VALUES(?) ON CONFLICT(a) DO NOTHING", False),
            "INSERT INTO e(a) VALUES(%s) ON CONFLICT(a) DO NOTHING",
        )


@unittest.skipUnless(is_postgres(), "set STUDIO_DATABASE_URL to a PostgreSQL database")
class PostgresTenancyTests(unittest.TestCase):
    def setUp(self):
        self.schema = "it_" + uuid.uuid4().hex[:12]
        patch = mock.patch.dict(os.environ, {"STUDIO_DATABASE_SCHEMA": self.schema})
        patch.start()
        self.addCleanup(patch.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        data = mock.patch.dict(os.environ, {"STUDIO_DATA_DIR": str(self.root)})
        data.start()
        self.addCleanup(data.stop)

    def _drop_schema(self):
        import psycopg

        with psycopg.connect(os.environ["STUDIO_DATABASE_URL"], autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')

    def test_workspaces_share_tables_but_not_rows(self):
        from backend.store import Store

        self.addCleanup(self._drop_schema)
        a = Store(self.root / "users" / "a")
        b = Store(self.root / "users" / "b")
        # Both seeded the same sample ids ("S01", "S01_SH02_L01", ...).
        line = a.state()["lines"][0]
        self.assertEqual(line["id"], b.state()["lines"][0]["id"])
        a.direct(line["id"], line["revision"], "Only in A", line["voice"], line["emotion"])
        self.assertEqual(a.state()["lines"][0]["note"], "Only in A")
        self.assertNotEqual(b.state()["lines"][0]["note"], "Only in A")
        b.create_project("Same title elsewhere")
        a.create_project("Same title elsewhere")  # unique per workspace only
        from backend.store import Problem
        with self.assertRaises(Problem):
            a.create_project("SAME TITLE ELSEWHERE")  # case-insensitive within one
        # Internal columns never leak to the API.
        self.assertNotIn("workspace_id", a.state()["lines"][0])
        self.assertNotIn("seq", a.state()["projects"][0])

    def test_row_level_security_blocks_cross_workspace_access(self):
        import psycopg
        from backend.store import Store

        self.addCleanup(self._drop_schema)
        Store(self.root / "users" / "a")
        Store(self.root / "users" / "b")
        url = os.environ["STUDIO_DATABASE_URL"]
        with psycopg.connect(url, autocommit=False) as conn:
            conn.execute("SET LOCAL ROLE studio_app")
            conn.execute(f'SET LOCAL search_path TO "{self.schema}"')
            conn.execute("SELECT set_config('app.workspace_id', 'users/a', true)")
            visible = {r[0] for r in conn.execute("SELECT DISTINCT workspace_id FROM lines")}
            self.assertEqual(visible, {"users/a"})
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                conn.execute(
                    "INSERT INTO projects(workspace_id,id,title,kind) VALUES('users/b','x','Sneaky','film')"
                )
            conn.rollback()
            conn.execute("SET LOCAL ROLE studio_app")
            conn.execute(f'SET LOCAL search_path TO "{self.schema}"')
            # No workspace set -> nothing visible at all.
            self.assertEqual(conn.execute("SELECT count(*) FROM scenes").fetchone()[0], 0)
            conn.rollback()

    def test_migrations_are_idempotent(self):
        url = os.environ["STUDIO_DATABASE_URL"]
        self.addCleanup(self._drop_schema)
        first = migrate(url, self.schema)
        self.assertIn("0001_initial", first)
        self.assertEqual(migrate(url, self.schema), [])


if __name__ == "__main__":
    unittest.main()
