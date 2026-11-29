# Identity and workspace access

**Owns** registration, sign-in, session lifecycle, account recovery, request forgery protection and the boundary between creators’ data.

## Implemented contract

Each creator registers with a display name, normalized email and a password of at least 12 characters. Passwords, backup recovery codes and email-reset codes are salted and derived with scrypt; plaintext secrets are never stored. The browser receives an opaque session cookie that is `HttpOnly`, `SameSite=Strict` and scoped to the application. The matching session and CSRF secret remain in SQLite. A remembered session lasts 30 days; a normal session expires after 12 hours. Five failed sign-in attempts lock the account for 15 minutes.

Every studio API, audio stream and download requires a valid session. Every authenticated write also requires the session’s CSRF header. Origin and loopback-host checks remain in front of authentication. Signing out deletes the server session. Recovery rotates the recovery code, replaces the password and revokes every existing session. When SMTP is enabled, registration sends a branded welcome email and password reset requests send a six-digit one-time code that expires in 15 minutes and permits five attempts. Requests for unknown addresses return the same success response to avoid account enumeration.

Account data is isolated under `STUDIO_DATA_DIR/users/{account-id}` with a separate studio database and media directory. The first account created after this upgrade claims a pre-existing `STUDIO_DATA_DIR/studio.sqlite3`, preserving the original local project. Later accounts receive seeded private workspaces.

Project collaboration is the only controlled exception to private workspace access. The auth database maps an opaque membership context to exactly one owner/project and an editor or viewer role. Project bytes remain in the owner’s workspace; contextual state and media routes are filtered and authorized server-side. Pending invitations attach when the exact normalized email registers. See the [collaboration contract](collaboration.md).

## UX contract

The account entry experience provides sign-in, registration, password visibility, remembered sessions and recovery. Registration and successful recovery pause on a recovery-code handoff; the creator must explicitly confirm that the new code is saved. The studio header exposes the signed-in identity and sign-out action. A lost session returns the creator to sign-in without presenting another user’s state.

## Deployment boundary

Copy `.env.example` to `.env` and add only the SMTP, Chatterbox, OpenAI and ElevenLabs secrets the deployment uses; `.env` is ignored by Git and loaded only by the launcher/container. Provider keys remain server-side and capability responses expose only enabled/model status. Gmail uses `smtp.gmail.com:587`, STARTTLS and a Google App Password. Local HTTP deliberately leaves the cookie `Secure` flag off so localhost works. Set `STUDIO_SECURE_COOKIE=1` only when the app is served through trusted HTTPS. Before a network/team launch, use trusted-host configuration, TLS at the ingress, rate limits, administrator controls, audit events and PostgreSQL. Do not expose a loopback-only local build directly to the internet.

**Verify** password hashes differ from plaintext, normalized email uniqueness, lockout, session deletion, recovery rotation and revocation, CSRF rejection, unauthenticated API rejection, and cross-account scene/media isolation.
