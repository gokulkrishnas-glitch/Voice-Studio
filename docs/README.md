# Voice Direction Studio engineering guide

Start with the [build map](build-map.md). Read a subsystem contract before changing its code. Each contract describes the intended product, how this first local increment works, what remains to build, and how to verify changes. Update the relevant contract, code, tests and build map together. Record changes to a cross-system decision below.

## Subsystems

| System | Owns |
| --- | --- |
| [Identity and access](systems/auth.md) | Registration, sessions, recovery, CSRF protection and workspace isolation |
| [Studio frontend](systems/frontend.md) | Script input, cast selection, direction, take comparison and approval |
| [Application API](systems/backend.md) | Commands, validation, revisions and conflicts |
| [Intake and casting](systems/intake-casting.md) | Mixed sources, script identity, voice rights and reusable cast |
| [Character voices](systems/characters.md) | Voice sources, auditions, version corrections, movie scope and casting |
| [Sound library](systems/sound-library.md) | Reusable ambience, Foley, effects, scores, project scope and scene placement |
| [Project collaboration](systems/collaboration.md) | Invitations, editor/viewer roles, shared-project isolation and deployment |
| [Synthesis and direction](systems/synthesis.md) | Voice Director on Modal, supported controls and generation limits |
| [Review and evaluation](systems/review.md) | Transcript checks, listening criteria, human verdicts and benchmarks |
| [Scene masters and export](systems/export.md) | Scene mixes, multi-scene programmes, WAV/MP3 export, cue sheets |
| [Data and media](systems/data-media.md) | Persisted entities, audio custody, export and retention |
| [Jobs and operations](systems/operations.md) | Dispatch, recovery, security boundaries, costs and launch gates |

## Decisions

- Use the supplied deployed Chatterbox service through a backend adapter. Keep the self-hosted GPU option behind that same boundary. The deployed service owns its generation allowance.
- Start with React, TypeScript and a Python HTTP application. SQLite serves local development; production uses PostgreSQL with one shared schema, workspace keys and row-level security ([database.md](database.md)). Object storage and isolated workers are the next scaling steps.
- Preserve approved source text and past recordings. A direction edits performance intent. Promotion selects a particular take. Rendering by itself never grants approval.
- Ship the supplied story as a playable fixture. Mark imported audio with its origin. Count only an actual successful provider response as a generated take.
- Treat high-fidelity cloning, cross-language control and precise phrase repair as measured capabilities. Page 11 of the architecture contains proposed pilot thresholds.
- Require an account for every studio and media request. Keep opaque sessions on the server and isolate each account’s database and audio.
- Keep speech synthesis and non-speech sound generation behind separate provider contracts. Chatterbox owns dialogue/voice cloning; the Sound Library owns ambience, Foley, effects and music regardless of whether an asset is built in, uploaded or produced by a future sound-generation provider.
- Share individual projects through opaque membership contexts. Keep media in the owner’s workspace, filter shared state to one project, and enforce role/scope on the server rather than trusting hidden frontend controls.

The adjacent architecture PDF and Word document capture the original proposal. These Markdown files track implementation decisions as the project evolves.

## Deployment

[deployment.md](deployment.md) covers the single-container Docker image, Oracle Cloud Always Free, Cloudflare Tunnel/Access or Caddy HTTPS, sign-up domain restriction, backups and restore.

## Correction workflow update

The [implemented correction workflow](corrections.md) covers note compilation, automated take review, timestamped human issues, editable suggestions and final approval. It supersedes the initial manual-only milestone above.
