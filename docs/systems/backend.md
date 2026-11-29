# Application API

**Owns** validation, stable IDs, authenticated workspace mutations, media access and durable render intent. The local application serves the built frontend and its API from one loopback origin. The [identity contract](auth.md) protects every studio route.

## First increment contract

| Action | Result |
| --- | --- |
| Read studio state | Ordered scenes, cast, lines, saved direction, takes, selected approvals and service capability |
| Import a scene from text | Validate title and dialogue, resolve cast and create all lines atomically |
| Save direction | Update only the addressed line using its expected revision |
| Approve a take | Verify take ownership and revision. Record the selection and retain past audio |
| Render | Validate reference, generation settings, expected revision and client request key. Bind the job to an immutable input snapshot |
| Fetch audio | Resolve a known media ID through the database, then return its audio type and bytes |

Reject empty dialogue, invalid indices, unauthorized media paths and stale mutations. Return a readable error and a stable status. Use a fresh request key for a deliberate new candidate. A retry must reference its original job.

## Production path

Move the local account boundary to role-based team authorization, PostgreSQL transactions and scoped object URLs. Add import draft review, revisions for spoken wording and voice changes, richer audit events, cursor-based job events, and an export API pinned to an approval snapshot. A stale worker may attach historical audio. Only a current creator command may select it.

**Verify** reject a take from another line, exercise concurrent direction updates, replay a render command and recover state after a restart.

### Implemented HTTP surface

| Method and path | Payload or result |
| --- | --- |
| GET /api/auth/session | Current safe user profile and CSRF token, or no user |
| POST /api/auth/register | name, email, password → session and one-time recovery code |
| POST /api/auth/login | email, password, remember → session |
| POST /api/auth/recover | email, recovery code, new password → rotated code and session |
| POST /api/auth/logout | Revoke the current server-side session and clear its cookie |
| GET /api/studio | Projects, scenes, lines, cast, reusable sounds, voice/sound jobs, takes, approvals and capability flags |
| POST /api/projects | title, kind, description → durable project ID and details |
| GET /api/projects | List of account projects with id, title, kind and description |
| POST /api/scenes | title, script, default voice, movie and optional project ID → scene ID |
| POST /api/characters/predict-voice | Predict acoustic patterns, studio seed, pitch, color, and dialogue from role, personality, look, and optional artwork image |
| GET /api/images/{filename} | Stored character reference image or artwork |
| PUT /api/lines/{id}/direction | revision, note, voice, emotion |
| PUT /api/lines/{id}/approval | revision, take or null, previous approval ID or null |
| POST /api/lines/{id}/renders | revision, request_key (UUID) → durable job ID |
| GET /api/takes/{id}/audio | Known take MP3 with range support |
| GET /api/cast/{voice}/audio | Bundled MP3 or the account-owned version’s MP3/WAV reference |
| GET /api/lines/{id}/download | Current approved line MP3 with stable filename |
| POST /api/sounds | Validate and store an account-owned ambience, Foley/SFX or music upload |
| POST /api/sound-generations | Validate a structured sound brief and enqueue provider generation |
| GET /api/sounds/{id}/audio | Stream an account-owned sound by database ID |
| PUT /api/sounds/{id}/archive | Hide or restore an uploaded sound without deleting scene references |
| GET /api/projects/{id}/members | Owner, active collaborators and pending invitations |
| POST /api/projects/{id}/members | Invite an email with editor or viewer access |
| PUT /api/projects/{id}/members/{access} | Change a collaborator or pending invitation role |
| DELETE /api/projects/{id}/members/{access} | Revoke project access or cancel an invitation |

The UI polls studio state while jobs are pending. Each account can cast built-in voices and versions from its character library. Project ID scopes scenes and optional character/sound reuse within a workspace. Account membership controls workspace access; an opaque collaboration context can grant editor/viewer access to one owner project only. [Character endpoints and data contract](characters.md) · [Sound endpoints and data contract](sound-library.md) · [Collaboration authorization](collaboration.md)

## Correction workflow update

The [implemented correction workflow](../corrections.md) covers note compilation, automated take review, timestamped human issues, editable suggestions and final approval. It supersedes the initial manual-only milestone above.
