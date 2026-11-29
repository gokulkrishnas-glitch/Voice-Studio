# Project collaboration

**Owns** project invitations, membership roles, shared-project discovery, authorization context and safe access to an owner’s scenes and media.

## User workflow

The project header exposes **Collaborate**. The owner enters an email and chooses:

- **Editor** — can add/reorder/delete scene lines, save direction and sound placement, request and review takes, approve recordings, and render mixes inside this project.
- **Viewer** — can inspect project scenes, direction, reviews and takes and can play/download authorized project media, but every write is rejected.

An existing account receives access immediately. An unknown email creates a seven-day pending invitation. Registering with that normalized email automatically converts pending invitations into memberships. When SMTP is enabled, both cases receive a branded project email. Owners can change roles or remove active/pending access. Collaborators can view the member list but cannot manage it.

Shared projects appear in the normal project selector with the owner’s name. Selecting one switches the browser into its opaque collaboration context. Switching back to an owned project clears that context.

## Authorization architecture

The auth database stores `project_memberships` and `project_invitations`; project content does not move or copy. A membership contains an opaque context ID, owner ID, project ID, member ID and editor/viewer role. The owner’s account-scoped studio database and media directories remain the source of truth.

Every contextual request resolves the membership against the signed-in user. `GET /api/studio` returns only the permitted project’s reachable scenes, lines, takes, jobs, reviews, markers, compatible character versions and compatible sounds. The server also validates scene/line/take IDs on media and mutation routes. Guessing an ID from another owner project returns 403. Viewer writes are rejected before endpoint execution. Reusable character and sound library management remains owner-only; editors can use compatible assets inside the shared project.

The frontend appends `?context={opaque-membership-id}` to API and media URLs. This is a selector, not a credential: the HttpOnly session still authenticates the user and the server verifies that context membership on every request. Writes continue to require the session CSRF header.

## HTTP surface

| Method and path | Behavior |
| --- | --- |
| `GET /api/projects` | Owned and shared project catalog with role, owner and opaque context |
| `GET /api/projects/{project}/members` | Owner plus active and pending collaborators |
| `POST /api/projects/{project}/members` | Owner invites/updates an email as editor or viewer |
| `PUT /api/projects/{project}/members/{access}` | Owner changes an active/pending role |
| `DELETE /api/projects/{project}/members/{access}` | Owner revokes membership or pending invitation |
| `GET /api/studio?context={access}` | Filtered shared-project state and current role metadata |

## Deployment boundary

The default launcher remains loopback-only. Multiple accounts can test collaboration in separate browsers on the same machine. For collaboration across devices, deploy one shared `STUDIO_DATA_DIR` server behind trusted HTTPS, set `STUDIO_SECURE_COOKIE=1`, set the public `MAIL_STUDIO_URL`, bind deliberately with `STUDIO_HOST`, and list exact public hostnames in `STUDIO_ALLOWED_HOSTS`. Do not expose SQLite files through shared network storage or run multiple application processes against the same local data directory.

For production scale, migrate auth/membership and studio data to PostgreSQL, media to object storage with short-lived scoped URLs, email invitations to signed acceptance links, and add team administration, audit events, notification preferences and conflict-presence indicators.

**Verify** active invites, pre-registration invites, normalized email matching, role changes, revocation, viewer write denial, editor writes, private-project denial, scoped audio, session/CSRF enforcement, and trusted-host rejection.
