# Database

| Where | Engine | Selected by |
| --- | --- | --- |
| Your laptop (`./scripts/start.sh`) | SQLite files in `.data/` | default, nothing to configure |
| Server (`docker compose up`) | PostgreSQL 17 in the bundled `postgres` container | `docker-compose.yml` sets `STUDIO_DATABASE_URL` |
| Managed (optional) | Neon / Supabase free tier, any PostgreSQL 14+ | set `STUDIO_DATABASE_URL` in `.env` |

All three use the same application code (`backend/db.py`). The test suite runs
against both engines (`scripts/test_postgres.sh`).

**Cost:** the bundled PostgreSQL runs on the same free Oracle server as the app,
with no size cap and no auto-pause. Managed free tiers have limits (for example
around 0.5 GB on Neon, and inactive projects pausing on Supabase), so check
their current terms if you use one.

## Model

```mermaid
erDiagram
    users ||--o{ sessions : "signs in"
    users ||--o{ project_memberships : "owns / joins"
    users ||--o{ project_invitations : invites
    users ||--|| WORKSPACE : "owns one (users.workspace)"

    WORKSPACE ||--o{ projects : ""
    projects ||--o{ scene_projects : contains
    scenes ||--|| scene_projects : "belongs to"
    scenes ||--o{ lines : "sequence of"
    lines ||--o{ takes : "recorded as"
    lines ||--o{ jobs : "render requests"
    WORKSPACE ||--o{ sound_jobs : "sound generation requests"
    takes ||--o{ markers : "pinned issues"
    takes ||--o| reviews : "AI review"
    characters ||--o{ voice_versions : versions
    characters ||--o| archived_characters : ""
    projects ||--o{ exports : "audio exports"
    WORKSPACE ||--o{ custom_sounds : "sound library"
```

**Accounts (global):** `users`, `sessions`, `email_codes`,
`project_memberships`, `project_invitations`.

**Workspace data (one workspace per account):**

| Table | Holds | Key points |
| --- | --- | --- |
| `projects` | Films, series, games… | title unique per workspace, case-insensitive; `kind` checked |
| `scenes`, `scene_projects`, `scene_movies` | Scenes and their project | |
| `lines` | Dialogue lines, music cues; `scene` NULL = character audition | `revision` bumps on every direction change; `approved` = chosen take |
| `takes` | Every recording of a line | `source` is `sample` or `generated`; audio file name in `media` |
| `jobs` | Render queue | `state`: queued → running → complete / failed / uncertain → reconciled |
| `markers` | Issues pinned to a take interval | times are seconds on the dialogue take |
| `reviews` | AI review per take, resumable | transcript, word timings, listening notes, findings |
| `characters`, `voice_versions`, `archived_characters` | Character voices and their versions | version numbers unique per character |
| `custom_sounds` | Uploaded, recorded or generated ambience/effects/music | optional project scope; source/model/prompt provenance |
| `sound_jobs` | Non-speech generation queue | immutable recipe, compiled prompt, provider/model and result asset |
| `exports` | Rendered scene / multi-scene files | cue sheet, sections, skipped lines, options |

Flexible structures (emotion arcs, Foley cue lists, ambience settings, voice
profiles, export cues) are stored as JSON text, as the application treats them
as documents. Audio, images and exports are files on disk; the database stores
their file names.

## Isolation between accounts

Workspace tables share one set of tables, keyed by `workspace_id`.
PostgreSQL **row-level security** enforces the boundary:

- Each transaction declares its workspace (`app.workspace_id`).
- Every workspace table has a policy allowing only rows of that workspace, for
  reads **and** writes. A query with a missing filter still cannot see or
  change another account's data.
- The application switches to the `studio_app` role, which cannot bypass these
  policies even if the login user is a superuser.
- `workspace_id` defaults to the declared workspace, so application inserts
  never name it.

Collaboration (sharing a project) works the same as before: the server opens
the owner's workspace after checking the membership and role.

## Migrations

Schema changes are versioned SQL files in `backend/migrations/`
(`0001_initial.sql`, …). They're applied automatically on first connection,
under an advisory lock, and recorded in `schema_migrations`. To change the
schema, add `0002_<what>.sql`. Never edit an applied file. For local SQLite,
mirror the change in `Store._sqlite_schema`.

## Moving existing SQLite data to PostgreSQL

```bash
STUDIO_DATABASE_URL=postgresql://... .venv/bin/python scripts/migrate_to_postgres.py --data .data
```

Run it with the studio stopped. It copies accounts and every workspace, one transaction each, checks row counts,
and skips workspaces already copied, so it's safe to re-run. Media stays in the
data directory. The server walkthrough is in [deployment.md](deployment.md#moving-your-local-data-to-the-server).

## Verification

- `scripts/test_postgres.sh` runs the full suite on a throwaway PostgreSQL. The
  normal `python -m unittest discover -s tests` run covers SQLite.
- `tests/test_postgres.py` checks the SQL translation, two workspaces sharing
  sample ids without collisions, row-level security blocking cross-workspace
  reads and writes, and idempotent migrations.
- The migration script was run against a copy of real local data. Every
  account's studio view was identical on SQLite and PostgreSQL.

## Next steps (not needed for alpha)

- Object storage (Cloudflare R2, free 10 GB) for audio when running more than
  one server.
- Move the render worker to its own process. Postgres `SKIP LOCKED` queues
  allow more than one worker.
