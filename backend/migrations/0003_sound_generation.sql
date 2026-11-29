-- Durable provenance and asynchronous non-speech generation jobs.
ALTER TABLE custom_sounds ADD COLUMN source TEXT NOT NULL DEFAULT 'upload'
    CHECK (source IN ('upload', 'recording', 'generated'));
ALTER TABLE custom_sounds ADD COLUMN provider TEXT NOT NULL DEFAULT '';
ALTER TABLE custom_sounds ADD COLUMN model TEXT NOT NULL DEFAULT '';
ALTER TABLE custom_sounds ADD COLUMN prompt TEXT NOT NULL DEFAULT '';

CREATE TABLE sound_jobs (
    workspace_id    TEXT NOT NULL DEFAULT current_setting('app.workspace_id'),
    id              TEXT NOT NULL,
    seq             BIGINT GENERATED ALWAYS AS IDENTITY,
    name            TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('ambience', 'foley', 'music')),
    category        TEXT NOT NULL,
    project         TEXT NOT NULL DEFAULT '',
    recipe          TEXT NOT NULL,
    compiled_prompt TEXT NOT NULL DEFAULT '',
    state           TEXT NOT NULL CHECK (state IN ('queued', 'running', 'complete', 'failed', 'uncertain')),
    message         TEXT NOT NULL DEFAULT '',
    sound           TEXT,
    provider        TEXT NOT NULL DEFAULT '',
    model           TEXT NOT NULL DEFAULT '',
    usage           TEXT NOT NULL DEFAULT '{}',
    created_at      DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY (workspace_id, sound) REFERENCES custom_sounds(workspace_id, id)
);
CREATE INDEX sound_jobs_active ON sound_jobs(workspace_id, seq)
    WHERE state IN ('queued', 'running');

ALTER TABLE sound_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE sound_jobs FORCE ROW LEVEL SECURITY;
CREATE POLICY workspace_isolation ON sound_jobs
    USING (workspace_id = current_setting('app.workspace_id', true))
    WITH CHECK (workspace_id = current_setting('app.workspace_id', true));
