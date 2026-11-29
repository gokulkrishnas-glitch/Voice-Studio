# Character voices

Open **Character voices** in the studio sidebar. A character belongs to the signed-in workspace. An empty movie field makes its casting version available to every scene. A movie or series title limits new casting to matching scenes. Add a scene with that title to start a new production. Existing scenes inherit *The Boy Who Cried Wolf* until a movie is supplied at creation.

## From a brief to a reference

Start with a name and a characteristic line. A short brief can describe personality, who the character addresses and how they feel. Optional sound and delivery fields accept perceived age, register, breathiness, dialect, pace, emphasis and pauses. A familiar mood is most useful when translated into audible traits. The audition sentence should exercise the delivery that matters in the film.

The field choices follow the parameters creators can actually listen for in a preview. Chatterbox Original conditions speech on a recording. Its reference and expressive controls affect perceived pacing. The deployed adapter accepts a recording, dialogue and an emotion preset. The optional direction planner maps the profile, correction and line notes to one supported preset. Identity and accent depend on the source recording. Similarity is judged by listening. [Chatterbox implementation](https://github.com/resemble-ai/chatterbox/blob/master/src/chatterbox/tts.py) · [Original model guidance](https://github.com/resemble-ai/chatterbox#original-chatterbox-tips) · [Voice Design input guide](https://elevenlabs.io/docs/eleven-creative/voices/voice-design/)

| Source | Behavior |
| --- | --- |
| Match brief | A local keyword match chooses the closest of three studio references, with Theo as the tie default. The profile displays the choice. |
| Shape a studio voice | The browser resamples the selected studio recording to adjust pitch and speed together and applies a high-shelf filter for brightness. Preview and save use the same mono 24 kHz PCM WAV. Final synthesized speech can differ from that conditioning clip. |
| Reference recording | Record with the browser microphone or upload MP3 or PCM WAV. Use one authorized speaker in a quiet recording, preferably about 10 seconds. Microphone capture stops at 30 seconds. The server checks audio type, the 30-second duration limit and the 5 MiB size limit, and requires permission confirmation. Account-private reference bytes travel to the synthesis and configured listening providers during a render or review. |

## Corrections and casting

The first version is available for casting immediately. **Render audition** sends the version’s sample line to the existing durable queue. A generated audition supports phrase notes, timestamped markers and optional AI review. **Refine voice** copies the selected version into an editable draft. Keep the line for a comparable read, then change the direction, preset or source. Saving adds a revision. Compare saved auditions and select **Use this version for casting** to change future casting. Existing scenes, pending jobs, approvals and historical reviews retain their version IDs. Archiving hides a character from new casts. Restoring makes its selected version available again.

## Persistence and API

Each account’s SQLite store owns the character, version, active selection, archive state and scene movie association. Each revision has one audition line outside the scene list. Scene renders and auditions use the same worker and take storage. Uploaded references get content-hash filenames. Their authorized audio route resolves an account-owned version ID.

| Request | Result |
| --- | --- |
| POST /api/characters/predict-voice | Predict acoustic voice patterns, base seed, pitch, color, emotion preset, and dialogue from role, personality, look, and optional image artwork. |
| GET /api/images/{filename} | Retrieve stored character artwork or actor reference photo. |
| POST /api/characters | Multipart JSON profile and optional reference file or artwork image create the first version. |
| POST /api/characters/{id}/versions | Save a revision using the latest revision ID for conflict detection and an optional earlier base version. |
| PUT /api/characters/{id}/casting/{version} | Select the revision offered for new casting. |
| PUT /api/characters/{id}/archive | Set the reversible archive state. |
| GET /api/studio | Return profiles, scene movies, jobs and takes for this workspace. |
| GET /api/cast/{version}/audio | Play the exact source used by that version. |
| POST /api/lines/{version}/renders | Queue one audition with revision 1 and a fresh request UUID. The live-generation switch controls dispatch. |
