# Data and media

**Owns** the chain from a line and voice reference to the exact bytes the creator approved.

## Local persistence

Use an authentication SQLite database in the ignored local data directory and a separate studio SQLite database per account. Store durable scene order, cast identity, lines, version counters, takes, approvals, render jobs and media references. Audio assets live inside that account’s private directory. Ingest the included sample once, independently of provider credentials. Audio endpoints resolve server-generated IDs and verify database ownership. Source credentials never become assets.

A take captures its line, source type, direction revision and media asset. Approving a take checks that it belongs to the line. Preserve prior recordings after a direction edit and surface stale approvals explicitly or clear the current approval. Keep temporary render output unreferenced until the file is complete. Publish state only after the file exists. Cache assets by content only where rights permit sharing.

## Production schema and export

Add workspace, project, shot, line revision, source asset, voice version, approval event, timing range, findings, usage records and an immutable export manifest. Prefix all object keys with workspace ownership. Store original rate and checksum. A mix pins ordered approved takes, offsets and gain; stems and line MP3s reuse the same snapshot. Use one file per line with scene, shot and line IDs. Record manual overrides.

On migration, preserve IDs and compare media hashes, line counts and current approvals before cutover. Apply retention to originals, references, takes, exports, backups and cached speaker conditioning.

**Verify** restart, rollback after a failed write, repeated import of the bundled fixture, stale approval handling and byte-for-byte download of the chosen take.

The account database contains users and server-side sessions. Each studio database contains scenes, lines, takes, jobs, reviews and markers. Bundled reference media live in fixtures/wolf/audio. Newly generated files live under `STUDIO_DATA_DIR/users/{account-id}/media`, outside the frontend’s static root. A first account can retain the legacy root workspace. Direction writes clear the current approval when the revision changes. Prior audio and its saved note remain available in the take list.

The account database also contains project memberships and pending invitations. Sharing does not duplicate a project or its media into the collaborator’s workspace. The collaboration context resolves the owner’s database and then filters/authorizes the requested project before returning metadata or bytes. Revocation therefore stops subsequent access without a media migration.

## Correction workflow update

The [implemented correction workflow](../corrections.md) covers note compilation, automated take review, timestamped human issues, editable suggestions and final approval. It supersedes the initial manual-only milestone above.
