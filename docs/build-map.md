# Development map

## First increment

Build a local director’s workspace around the supplied three-scene story. Open a scene, play an imported take, add a direction, choose a character, request a whole-line take when the service is available, compare recordings, then approve and download the chosen one. Support text entry for new dialogue and reopening the same workspace after a restart. Make provider unavailability and pending reviews visible.

## Build order

1. **Contracts and sample** — Define input, data ownership, API commands, failure behavior and checks. Use the 17-shot plan as the full-import fixture and its 13 speaking shots as the studio’s initial dialogue view.
2. **Local vertical slice** — Deliver script input, persistent directions, sample playback, approvals and the protected provider adapter. Verify state, request encoding, billing-safe failure handling and the frontend build.
3. **Directed generation and review** — Introduce Sol’s validated direction plans, ASR, an alignment module and selective audio judging. Add authorized cast enrollment, draft-from-idea approval and multimodal source import.
4. **Precision editing and delivery** — Build version-bound phrase selections and verified edits with an explicit full-line fallback. Add scene playback with real offsets, stems, final review manifests and scoped batch budgets.
5. **Production** — Migrate data to PostgreSQL/object storage, add team roles and isolated jobs, email verification or passkeys, backups, monitoring, deletion and rights revocation, then run blind, concurrency and cost trials.

## Definition of done for a change

Match every new UI promise to a server behavior. Document its request, result and failure states. Exercise a real normal path and the failure that could lose user work or incur duplicate spend. Mark locally simulated provider responses as test fixtures. Record measured and unmeasured outcomes separately.

## Handoff

The root README contains startup and test commands. The subsystem docs distinguish current behavior from future milestones. The pilot can start with English locked-script dialogue. Launch locales, budget per approved minute and the first delivery profile are product decisions.

### Current implementation status

Registration, sign-in, recovery, server-side sessions, CSRF protection and account-isolated databases/media are implemented alongside the local editor, project → scene organization, text import, direction persistence, approvals and export. [Project collaboration](systems/collaboration.md) adds invitations, editor/viewer roles, shared-project discovery and server-enforced isolation. The [character library](systems/characters.md) supports authorized references, voice shaping, auditions, project scope and versioned corrections. The [Sound Library](systems/sound-library.md) now generates SFX/ambience and music through a dedicated queued provider boundary, records microphone audio to WAV, uploads masters, persists provenance and places every source through one scene workflow. Provider requests are covered by transport doubles; live listening benchmarks, phrase-local dialogue replacement, loudness mastering and horizontally scaled workers remain open milestones.

## Sound Direction & Master Compositing

The [theatrical sound direction subsystem](systems/sound-direction.md) supports multi-emotion dialogue delivery with phrase-level emotion tagging, AI emotion arc auto-detection, scene background atmosphere soundscapes (beach waves, forest birds, rain, city streets, etc.), timestamped Foley SFX cues (gunshots, gun cock, door slam, footsteps), and master scene composite audio mixing with 24 kHz WAV export.
