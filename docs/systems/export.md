# Scene masters and multi-scene export

## Product

A director exports finished audio at three levels:

| Level | Where | Output |
| --- | --- | --- |
| One line | Player → *Download Master Scene Mix* | Dialogue + bed + Foley for one take (WAV) |
| One scene | Scene bar → *📥 WAV* / *📥 MP3* | Every line of the scene in sequence order |
| Many scenes | Sidebar → **Export audio** | Chosen scenes, in a chosen order, as one continuous track |

The Export audio page lets the director pick and reorder scenes and choose:

- **Mix** — dialogue always; ambience, sound effects (Foley) and music cues on or off ("Dialogue only" gives a clean dialogue stem).
- **Takes** — approved take per line; lines without one use their latest take unless *Approved takes only* is set, in which case they are skipped and listed.
- **Timing** — pause between lines (0–5 s) and silence between scenes (0–15 s).
- **Level** — optional peak normalisation to −1 dBFS; otherwise only a limiter prevents clipping.
- **File** — WAV (24 kHz, 16-bit mono, lossless) or MP3 (48 kHz mono at 128/192/256/320 kbps).

Each export keeps a timeline (cue sheet) of every line with start/end timecodes, scene, speaker, text and which take was used. It is shown in the page and downloadable as CSV for picture editors.

## Implementation

| Part | Location |
| --- | --- |
| Mix engine (numpy, no DB) | `backend/mixdown.py` — `render_scene`, `render_program`, `encode_wav`, `encode_mp3`, `fingerprint` |
| Plans, caching, exports | `backend/store.py` — `scene_plan`, `render_master_composite`, `render_scene_master`, `create_export` |
| API | `POST /api/exports`, `GET /api/exports/{id}/audio[?download=1]`, `DELETE /api/exports/{id}`, `GET /api/scenes/{id}/master-audio?format=wav|mp3` |
| UI | `frontend/src/Export.tsx` (route `#export`), scene bar in `main.tsx` |
| Data | `exports` table (record, options, cues, sections, skipped lines); files in `<workspace>/exports/` |

Timeline rules:

- Scenes are built from the **raw dialogue takes**, not the per-line composites, so the ambience bed is laid once (the previous mixer layered every line's bed on top of the scene bed) and lead-ins don't stack between lines.
- Foley cues sit relative to their line exactly as in the per-line composite (`start`/`middle`: line start + offset, `end`: line end + offset).
- A line with its own ambience override swaps the bed from that line until the next line, with 150 ms crossfades. Dialogue ducks the bed by about 4.4 dB with 60 ms ramps; music lines do not duck it.
- Scenes are joined with silence and 250 ms edge fades.

Caching: line composites and scene masters are named by a SHA-256 of every input (take files with mtime/size, beds, cues, options). Any edit produces a new name, so stale audio is never served and old files are pruned. Exports with an identical fingerprint and format are reused instead of re-rendered.

Access: exports belong to a project. Collaborators can only list, play and download exports of the shared project; viewers cannot create or delete them.

## Limits and follow-ups

- Rendering is synchronous in the request. Mixing is fast (about 0.1 s per 10 minutes); MP3 encoding is about 2.6 s per 10 minutes, so a 2-hour programme takes about 30 s. Very long programmes behind a proxy with a short timeout should move to the job worker.
- Mono only; stereo panning and per-character stems are future work.
- Loudness is peak-based. LUFS normalisation (for example −23 LUFS broadcast, −16 LUFS streaming) is a follow-up.

## Verification

`tests/test_mixdown.py` covers timeline positions, ducking ratio, option toggles, multi-scene offsets and gaps, every MP3 bitrate, cache invalidation after edits, approved-only skipping, foreign-scene rejection, export dedupe/delete, and collaborator access.
