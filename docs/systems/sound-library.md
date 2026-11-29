# Sound Library

**Owns** reusable non-dialogue audio: ambience beds, Foley and sound effects, and music or background score. It is a separate product module because speech synthesis and non-speech generation have different controls, models, rights and quality checks.

## Product contract

The Sound Library is available from the studio sidebar. A creator starts through one of three real paths: **Generate with AI**, **Record**, or **Upload**. Generated, microphone-recorded, WAV/MP3/M4A/OGG and built-in assets share search, audition, project scope and scene placement. The UI never returns a built-in fixture as if it was AI output. If the provider key is missing, Generate is disabled with the exact server configuration required while Record and Upload continue working.

The AI brief captures the audible event, source/action, environment, microphone perspective, texture, timing, emotional purpose, production style and exclusions. Music replaces source/action fields with instrumentation, tempo and structure. Duration, seamless-loop intent, prompt adherence, instrumental-only intent and project availability remain explicit settings. This lets a creator provide a simple description or progressively add production detail without seeing raw provider JSON.

Recording requests microphone permission only after the creator presses Record. The live UI shows an input meter and elapsed time, stops at 60 seconds, supports playback/retake, and converts the browser recording to mono PCM WAV before the existing server-side readability check. Echo cancellation, noise suppression and automatic gain are disabled to avoid speech-processing artifacts in Foley and ambience captures.

The same asset can then be placed without another upload:

- ambience becomes the selected scene’s looping background bed with a level;
- Foley/SFX attaches to a dialogue line before, during (timestamp offset), or after speech with a level;
- music becomes an ordered scene-sequence cue and receives an audio take immediately.

The first built-in transport examples are **Train Carriage in Motion** ambience and **Distant Train Horn** Foley. They are deterministic procedural WAV fixtures, not model-generated claims.

## Generation and prompt boundary

Chatterbox remains the dialogue TTS and voice-cloning provider and is never presented as a Foley, ambience, or music generator. `backend/sound_provider.py` is the separate non-speech boundary:

- ambience and Foley/SFX: `POST /v1/sound-generation`, `eleven_text_to_sound_v3`, 0.5–30 seconds, optional seamless loop and 0–1 prompt influence;
- music: `POST /v1/music`, `music_v2_5`, 3–300 seconds in this product (the provider supports longer), 192 kbps MP3 and instrumental-only control.

These model IDs are set explicitly so provider default deprecations cannot silently move production. [SFX endpoint](https://elevenlabs.io/docs/api-reference/text-to-sound-effects/convert) · [Music endpoint](https://elevenlabs.io/docs/api-reference/music/compose)

Before generation, `backend/sound_direction.py` compiles only the bounded creative fields—not project history, scripts, accounts or raw UI state. If `OPENAI_API_KEY` exists, one strict-schema GPT-6.2 Sol call refines that compact brief with a 180-token SFX or 320-token music output cap. The provider prompt is locally limited again (450 SFX characters / 4,100 music characters). If Sol fails, a deterministic structured compiler runs and the completed job discloses that fallback. This avoids a second model call when OpenAI is absent and never blocks provider generation on an optional optimizer.

`sound_jobs` is a separate asynchronous queue and worker from dialogue generation, so a long music request cannot hold the single-concurrency Chatterbox worker. Queued/running/complete/failed/uncertain states persist through reloads. Client UUID request keys make a retried POST idempotent, and each account is limited to three queued/running sound jobs. A timeout or unknown provider result becomes `uncertain` to prevent a blind retry and duplicate spend. Provider output must pass the same readability, duration, account-ownership and project-scope checks as an upload before publication.

## Persistence and safety

`custom_sounds` stores the account-owned asset ID, name, type, category, filename, creative brief, optional project ID, measured duration, archive state, source (`upload`, `recording`, `generated`) and generated-provider/model/prompt provenance. `sound_jobs` stores the immutable recipe, compiled prompt, state, safe provider identifiers and resulting sound ID. API keys are never stored in either table or returned by `GET /api/studio`.

Media stays in that account’s `sounds/` directory and is resolved through a database-owned ID, never a user path. Uploads are limited to 50 MiB and 60 minutes and must be readable audio. Provider responses are capped at 180 MiB and must decode before publication. Archived assets leave selection lists but existing scene references remain playable.

The server enforces project scope during ambience, Foley and music placement. Client filtering is only convenience, not authorization. Built-in assets are workspace-independent and remain available to every project.

## HTTP surface

| Method and path | Behavior |
| --- | --- |
| `GET /api/studio` | Returns unified `sounds` plus legacy `soundscapes`, `foley`, and `music` lists |
| `POST /api/sound-generations` | Validate a structured brief and enqueue a real non-speech generation job |
| `POST /api/sounds` | Multipart upload/recording: file, source, name, kind, category, description and optional project ID |
| `GET /api/sounds/{id}/audio` | Streams account-owned audio by database ID |
| `PUT /api/sounds/{id}/archive` | Removes/restores an uploaded asset from active selection |
| `PUT /api/scenes/{id}/ambience` | Places an ambience asset on a scene |
| `PUT /api/lines/{id}/direction` | Saves Foley/SFX cues with line direction revision control |
| `POST /api/scenes/{id}/lines` | Adds a music asset as an ordered sequence cue |

Collaborators can place compatible owner assets in their shared project. Reusable library creation, generation, recording, upload and archive remain owner-only; the security middleware blocks those mutations before the endpoint runs.

## Next increments

Add waveform trimming, loop-point editing, loudness/true-peak normalization, alternate generations, stems, a formal license manifest, usage search before archive, provider-budget controls, audio-reference generation and a scene-level multitrack timeline. A human must still audition each generated result; this increment validates format/duration and prompt provenance but does not claim perceptual quality scoring.

**Verify** SFX/music payload model IDs and controls, compact prompt fallback, real-audio publication, persistent job states, uncertain dispatch handling, recording provenance, invalid audio rejection, account isolation, collaborator restrictions, project-scope enforcement, reusable placement, archive behavior, frontend TypeScript build, microphone denial and narrow layouts.
