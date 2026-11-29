-- Voice Studio production schema (PostgreSQL 14+).
--
-- Two kinds of tables:
--   * Account tables (users, sessions, ...) are global.
--   * Workspace tables carry workspace_id. Every account owns one workspace;
--     its key is the workspace path the auth layer assigns ("users/<id>").
--     Row-level security pins every query to the workspace named by the
--     transaction-local setting app.workspace_id, so a query that forgets a
--     filter still cannot read or write another account's rows. workspace_id
--     defaults to that same setting, so application INSERTs never name it.
--
-- Identifiers stay TEXT (scene "S01", line "S01_SH02_L01", uuid hex) because
-- they are part of the product's URLs and file names. Short ids like "S01"
-- repeat across workspaces, so keys are (workspace_id, id).
--
-- Times are Unix epoch numbers, as in the application code.
-- seq columns preserve insertion order (the SQLite build orders by rowid).

-- ---------------------------------------------------------------- accounts

CREATE TABLE users (
    id             TEXT PRIMARY KEY,
    email          TEXT NOT NULL,
    email_norm     TEXT NOT NULL UNIQUE,
    display_name   TEXT NOT NULL,
    password_salt  TEXT NOT NULL,
    password_hash  TEXT NOT NULL,
    recovery_salt  TEXT NOT NULL,
    recovery_hash  TEXT NOT NULL,
    workspace      TEXT NOT NULL UNIQUE,
    failures       INTEGER NOT NULL DEFAULT 0,
    lock_until     BIGINT NOT NULL DEFAULT 0,
    created        BIGINT NOT NULL
);

CREATE TABLE sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf        TEXT NOT NULL,
    created     BIGINT NOT NULL,
    last_seen   BIGINT NOT NULL,
    expires     BIGINT NOT NULL
);
CREATE INDEX sessions_user ON sessions(user_id);
CREATE INDEX sessions_expires ON sessions(expires);

CREATE TABLE email_codes (
    email_norm  TEXT NOT NULL,
    purpose     TEXT NOT NULL,
    code_salt   TEXT NOT NULL,
    code_hash   TEXT NOT NULL,
    expires     BIGINT NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    requested   BIGINT NOT NULL,
    PRIMARY KEY (email_norm, purpose)
);

CREATE TABLE project_memberships (
    id          TEXT PRIMARY KEY,
    owner_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id  TEXT NOT NULL,
    member_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('editor', 'viewer')),
    created     BIGINT NOT NULL,
    UNIQUE (owner_id, project_id, member_id)
);
CREATE INDEX project_memberships_member ON project_memberships(member_id);

CREATE TABLE project_invitations (
    id          TEXT PRIMARY KEY,
    owner_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id  TEXT NOT NULL,
    email       TEXT NOT NULL,
    email_norm  TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('editor', 'viewer')),
    created     BIGINT NOT NULL,
    expires     BIGINT NOT NULL,
    UNIQUE (owner_id, project_id, email_norm)
);
CREATE INDEX project_invitations_email ON project_invitations(email_norm);

-- -------------------------------------------------------------- workspaces

CREATE TABLE projects (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    id            TEXT NOT NULL,
    seq           BIGINT GENERATED ALWAYS AS IDENTITY,
    title         TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('film', 'series', 'education', 'advertising',
                                                'audiobook', 'game', 'podcast', 'other')),
    description   TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (workspace_id, id)
);
-- Project names are unique per workspace, ignoring case.
CREATE UNIQUE INDEX projects_title ON projects(workspace_id, lower(title));

CREATE TABLE scenes (
    workspace_id     TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    id               TEXT NOT NULL,
    seq              BIGINT GENERATED ALWAYS AS IDENTITY,
    title            TEXT,
    setting          TEXT,
    ambience         TEXT DEFAULT '',
    characters       TEXT DEFAULT '[]',
    composite_media  TEXT DEFAULT '',
    PRIMARY KEY (workspace_id, id)
);

CREATE TABLE scene_movies (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    scene         TEXT NOT NULL,
    movie         TEXT NOT NULL,
    PRIMARY KEY (workspace_id, scene),
    FOREIGN KEY (workspace_id, scene) REFERENCES scenes(workspace_id, id)
);

CREATE TABLE scene_projects (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    scene         TEXT NOT NULL,
    project       TEXT NOT NULL,
    PRIMARY KEY (workspace_id, scene),
    FOREIGN KEY (workspace_id, scene) REFERENCES scenes(workspace_id, id),
    FOREIGN KEY (workspace_id, project) REFERENCES projects(workspace_id, id)
);
CREATE INDEX scene_projects_project ON scene_projects(workspace_id, project);

-- A line is a dialogue line or music cue in a scene, or (scene NULL) a
-- character-voice audition. approved points at a take of this line.
CREATE TABLE lines (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    id            TEXT NOT NULL,
    seq           BIGINT GENERATED ALWAYS AS IDENTITY,
    scene         TEXT,
    shot          TEXT,
    speaker       TEXT,
    text          TEXT,
    voice         TEXT,
    note          TEXT,
    emotion       TEXT,
    seconds       DOUBLE PRECISION,
    revision      INTEGER NOT NULL DEFAULT 1,
    approved      TEXT,
    emotion_arc   TEXT DEFAULT '[]',
    ambience      TEXT DEFAULT '',
    foley         TEXT DEFAULT '[]',
    line_type     TEXT DEFAULT 'dialogue' CHECK (line_type IN ('dialogue', 'music')),
    sort_order    INTEGER DEFAULT 0,
    music_track   TEXT DEFAULT '',
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY (workspace_id, scene) REFERENCES scenes(workspace_id, id)
);
CREATE INDEX lines_scene_order ON lines(workspace_id, scene, sort_order, seq);

CREATE TABLE takes (
    workspace_id     TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    id               TEXT NOT NULL,
    seq              BIGINT GENERATED ALWAYS AS IDENTITY,
    line             TEXT NOT NULL,
    revision         INTEGER,
    source           TEXT CHECK (source IN ('sample', 'generated')),
    media            TEXT,
    duration         DOUBLE PRECISION,
    note             TEXT,
    voice            TEXT,
    emotion          TEXT,
    composite_media  TEXT DEFAULT '',
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY (workspace_id, line) REFERENCES lines(workspace_id, id)
);
CREATE INDEX takes_line ON takes(workspace_id, line, seq);

CREATE TABLE jobs (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    id            TEXT NOT NULL,
    seq           BIGINT GENERATED ALWAYS AS IDENTITY,
    line          TEXT NOT NULL,
    revision      INTEGER,
    recipe        TEXT,
    state         TEXT NOT NULL CHECK (state IN ('queued', 'running', 'complete', 'failed',
                                                 'uncertain', 'reconciled')),
    message       TEXT DEFAULT '',
    take          TEXT,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY (workspace_id, line) REFERENCES lines(workspace_id, id)
);
CREATE INDEX jobs_line ON jobs(workspace_id, line);
CREATE INDEX jobs_active ON jobs(workspace_id, seq) WHERE state IN ('queued', 'running');

-- Director-pinned issues on a take. "end" is quoted: it is reserved in SQL.
CREATE TABLE markers (
    id            BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    take          TEXT NOT NULL,
    start         DOUBLE PRECISION,
    "end"         DOUBLE PRECISION,
    phrase        TEXT,
    note          TEXT,
    FOREIGN KEY (workspace_id, take) REFERENCES takes(workspace_id, id)
);
CREATE INDEX markers_take ON markers(workspace_id, take);

-- One AI review per take, resumable stage by stage.
CREATE TABLE reviews (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    take          TEXT NOT NULL,
    status        TEXT CHECK (status IN ('pending', 'running', 'complete', 'failed')),
    transcript    TEXT DEFAULT '',
    listening     TEXT DEFAULT '',
    findings      TEXT DEFAULT '[]',
    error         TEXT DEFAULT '',
    words         TEXT DEFAULT '[]',
    PRIMARY KEY (workspace_id, take),
    FOREIGN KEY (workspace_id, take) REFERENCES takes(workspace_id, id)
);

-- Character voices: a character points at its active version.
CREATE TABLE characters (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    id            TEXT NOT NULL,
    active        TEXT NOT NULL,
    PRIMARY KEY (workspace_id, id)
);

CREATE TABLE archived_characters (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    character     TEXT NOT NULL,
    PRIMARY KEY (workspace_id, character),
    FOREIGN KEY (workspace_id, character) REFERENCES characters(workspace_id, id)
);

CREATE TABLE voice_versions (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    id            TEXT NOT NULL,
    seq           BIGINT GENERATED ALWAYS AS IDENTITY,
    character     TEXT NOT NULL,
    version       INTEGER NOT NULL,
    profile       TEXT NOT NULL,
    reference     TEXT NOT NULL,
    PRIMARY KEY (workspace_id, id),
    UNIQUE (workspace_id, character, version),
    FOREIGN KEY (workspace_id, character) REFERENCES characters(workspace_id, id)
);

CREATE TABLE custom_sounds (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    id            TEXT NOT NULL,
    name          TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('ambience', 'foley', 'music')),
    category      TEXT NOT NULL,
    filename      TEXT NOT NULL,
    created_at    DOUBLE PRECISION NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    project       TEXT NOT NULL DEFAULT '',
    duration      DOUBLE PRECISION NOT NULL DEFAULT 0,
    archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    PRIMARY KEY (workspace_id, id)
);

CREATE TABLE exports (
    workspace_id  TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    id            TEXT NOT NULL,
    project       TEXT NOT NULL,
    title         TEXT NOT NULL,
    scenes        TEXT NOT NULL,
    format        TEXT NOT NULL CHECK (format IN ('wav', 'mp3')),
    options       TEXT NOT NULL,
    filename      TEXT NOT NULL,
    duration      DOUBLE PRECISION NOT NULL,
    size          BIGINT NOT NULL,
    fingerprint   TEXT NOT NULL,
    cues          TEXT NOT NULL DEFAULT '[]',
    sections      TEXT NOT NULL DEFAULT '[]',
    skipped       TEXT NOT NULL DEFAULT '[]',
    created_at    DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY (workspace_id, project) REFERENCES projects(workspace_id, id)
);
CREATE INDEX exports_project ON exports(workspace_id, project, created_at);
CREATE INDEX exports_fingerprint ON exports(workspace_id, project, fingerprint);

-- ------------------------------------------------------ row-level security

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'projects', 'scenes', 'scene_movies', 'scene_projects', 'lines', 'takes',
        'jobs', 'markers', 'reviews', 'characters', 'archived_characters',
        'voice_versions', 'custom_sounds', 'exports'
    ] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY workspace_isolation ON %I '
            'USING (workspace_id = current_setting(''app.workspace_id'', true)) '
            'WITH CHECK (workspace_id = current_setting(''app.workspace_id'', true))', t);
    END LOOP;
END $$;
