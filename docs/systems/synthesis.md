# Synthesis and performance direction

**Owns** a narrow backend boundary to the deployed Voice Director service. Source references are the private API PDF and credential text file supplied in Downloads. Keep both files outside source control and outside browser-accessible folders.

## Upstream lifecycle risk

The official Chatterbox repository states that the project became retired, unmaintained research in August 2026. The supplied private deployment authenticated on 28 November 2026 and can remain behind our adapter, but that does not remove the maintenance, security and model-availability risk. Do not couple product data or UI directly to Chatterbox-specific fields. Before production, qualify a maintained replacement/self-hosted fork against the same synthesis contract and listening benchmarks.

## Confirmed by the integration guide

Use the deployed HTTPS base URL with Modal-Key and Modal-Secret as the single authentication method. The client reads the proxy token pair on the server. GET /health is the authentication probe. POST /generate uses multipart input. The guide’s example names the spoken text, character ID, shot ID, line ID, WAV or MP3 reference and requested output format. The server returns audio. The two documented test attempts were consumed. A 503 allowance response requires operator action.

Keep the PDF example’s CLI flags distinct from the deployed form schema. Pin the adapter to verified form names where available. Treat every optional acoustic control and the handling of arbitrary prose direction as unverified until the deployment advertises it and a listening test passes. Keep direction text out of spoken dialogue.

## Creation and review are separate

The full planner design reads approved text, cast revision, scene context and correction note. Validate its output against a versioned list of supported controls, save the effective recipe and report unmet intent. Generating a candidate should never silently discard a creative note. A reviewer hears actual audio and evaluates the requested difference. Preserve the original take and its lineage.

## Failure behavior

401/403 requires corrected proxy credentials. A 422 requires a corrected form. Stop on a 503 allowance response. A timeout after dispatch has unknown outcome. Do not retry a potentially billed generation automatically. Record only sanitized status, timing and provider identifiers. Never follow a redirect with credential headers.

**Verify** multipart encoding and response decoding with a test double, then run the read-only deployment health and schema checks. Use an explicit creator request and an available allowance for a real synthesis trial.

### Deployment evidence and adapter assumptions

On 28 November 2026 the credential pair in the supplied TXT authenticated GET /health. The response reported Chatterbox Original 0.1.7, WAV/MP3 output, HTTPS timeout 300 s, one concurrent inference, max dialogue length 250 characters, max reference duration 30 s and max reference size 5,242,880 bytes. The model starts on generation. Presets are neutral, calm, bored, gentle, happy, playful, angry, sad, fear and panic.

The OpenAPI route returned 404. The provisional multipart fields are text, character_id, shot_id, line_id, reference, output_format and emotion. The local tests check our encoding and MP3 parsing. Only a provider client contract or real authorized generation can confirm server-side field names, returned format and audible use of emotion. The preset selector exposes this limitation; Sol now maps notes to a supported emotion when configured. Set VOICE_ENABLE_GENERATION=1 only when the provider account has allowance.

## Supplied Voice Director credentials

The supplied PDF specifies the deployed endpoint and the HTTP proxy-token contract. The backend must use the `wk-` proxy token ID as `Modal-Key` and the paired `ws-` proxy secret as `Modal-Secret`; these are distinct from Modal CLI `ak-`/`as-` deployment credentials. `VOICE_CREDENTIALS_FILE` can point to the supplied private text file, or the pair can be held as `VOICE_MODAL_KEY` and `VOICE_MODAL_SECRET` in a secret manager. Credentials are backend-only and are never returned to the browser or logged.

## Correction workflow update

The [implemented correction workflow](../corrections.md) covers note compilation, automated take review, timestamped human issues, editable suggestions and final approval. It supersedes the initial manual-only milestone above.

## Backup renderer (OpenAI gpt-audio)

When Chatterbox *definitely* produced nothing (quota used, credentials missing,
request rejected), the worker renders the line with `gpt-audio-1.5` instead and
records `takes.engine = 'openai'`; the editor labels such takes
"OpenAI backup voice" and the job message keeps the Chatterbox reason.
An *uncertain* dispatch (timeout, 5xx mid-render) never falls back, because
Chatterbox may already have generated and billed it.

Voice mapping: characters with an AI-generated voice keep their `openai_voice`;
studio cast maps Theo → verse, Mara → sage, Ben → onyx. Settings:
`VOICE_BACKUP=0` disables the fallback; `VOICE_RENDERER=openai` skips Chatterbox.
The backup is not a voice clone: uploaded or shaped references are matched by
description, not cloned.

## Does the render match what the user asked for?

`scripts/eval_dialogue.py` renders 8 directed lines (numbers, panic, whisper,
written stutter, slow/sad, emotion arc + note, accented character, 230-char
line) through the real worker path and reports word accuracy (independent
transcription vs script), a 1-5 direction score, and tokens per render.
Measured 30 Nov 2026 on the gpt-audio backup (Chatterbox quota exhausted):

* Word accuracy 97-100 % on plain lines; written stutters are now performed.
* Emotion arcs: gpt-audio keeps one mood per call and normalises loudness, so
  arcs are performed phrase by phrase in the same voice, joined with short
  breaths, and per-emotion gain is restored (angry/panic +4 dB, sad -3 dB).
  The whole-line note is kept out of phrase calls (it caused an ad-libbed
  ramble in testing). 3/3 arc renders word-perfect afterwards.
* Every take is checked against the model's own transcript (free): up to 3
  attempts; a take that still strays >30 % from the script is refused.
* The 1-5 direction score from an audio model is noisy (the same render
  technique scored 1, 3 and 5); prefer the objective measures above.

Token use: ~120 prompt + ~25 audio tokens per second of speech per render.
While Chatterbox is paused (circuit breaker, 10 min after a definite failure,
VOICE_CHATTERBOX_RETRY_SECONDS) the Sol planning call (~160 tokens) and the
failing Chatterbox request are skipped. Reviews send at most 12 s of the
reference voice and stop calling a word-timing model the account cannot use.
