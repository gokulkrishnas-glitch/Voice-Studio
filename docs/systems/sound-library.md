# Sound Library

**Owns** reusable non-dialogue audio: ambience beds, Foley and sound effects, and music or background score. It is a separate product module because speech synthesis and non-speech generation have different controls, models, rights and quality checks.

## Product contract

The Sound Library is available from the studio sidebar. A creator can search and audition built-in or uploaded assets, upload WAV/MP3/M4A/OGG audio, label its type, preserve a creative brief, and make it reusable across the whole workspace or restrict it to one project. The same asset can then be placed without another upload:

- ambience becomes the selected scene’s looping background bed with a level;
- Foley/SFX attaches to a dialogue line before, during (timestamp offset), or after speech with a level;
- music becomes an ordered scene-sequence cue and receives an audio take immediately.

The first built-in transport examples are **Train Carriage in Motion** ambience and **Distant Train Horn** Foley. They are deterministic procedural WAV fixtures, not model-generated claims.

## Provider boundary

Chatterbox is the dialogue TTS and voice-cloning provider. It must not be presented as a Foley, ambience, or music generator. Future sound generation is introduced through a separate adapter that accepts a sound brief plus duration/loop/continuity constraints and returns an asset to the exact same `custom_sounds` ingestion path. That keeps the library and placement UI unchanged if the provider changes.

Suggested future generation contract:

```text
generate_sound(kind, brief, duration_seconds, loop, seed, project_id)
  -> audio bytes, media type, measured duration, provider provenance
```

Provider output must pass the same size, readability, duration, account ownership and project-scope checks as an upload. Music generation also needs an explicit rights/provenance policy before release.

## Persistence and safety

`custom_sounds` stores the account-owned asset ID, name, type, category, filename, creative brief, optional project ID, measured duration and archive state. Media stays in that account’s `sounds/` directory and is resolved through a database-owned ID, never a user path. Uploads are limited to 50 MiB and 60 minutes and must be readable audio. Archived assets leave selection lists but existing scene references remain playable.

The server enforces project scope during ambience, Foley and music placement. Client filtering is only convenience, not authorization. Built-in assets are workspace-independent and remain available to every project.

## HTTP surface

| Method and path | Behavior |
| --- | --- |
| `GET /api/studio` | Returns unified `sounds` plus legacy `soundscapes`, `foley`, and `music` lists |
| `POST /api/sounds` | Multipart upload: file, name, kind, category, description and optional project ID |
| `GET /api/sounds/{id}/audio` | Streams account-owned audio by database ID |
| `PUT /api/sounds/{id}/archive` | Removes/restores an uploaded asset from active selection |
| `PUT /api/scenes/{id}/ambience` | Places an ambience asset on a scene |
| `PUT /api/lines/{id}/direction` | Saves Foley/SFX cues with line direction revision control |
| `POST /api/scenes/{id}/lines` | Adds a music asset as an ordered sequence cue |

## Next increments

Add a real sound-generation adapter, asynchronous generation jobs, waveform trimming, loop-point editing, loudness normalization, stems, license/provenance metadata, usage search before archive, and a scene-level multitrack timeline. The final mixer must measure loudness and true peak rather than describing procedural fixtures as production-mastered audio.

**Verify** invalid audio rejection, account isolation, project-scope enforcement, reusable placement of all three kinds, archive behavior, train presets, scene rendering, frontend TypeScript build, keyboard navigation and narrow layouts.
