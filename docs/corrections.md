# Director correction workflow

## Try it locally

1. Play a recording. Drag across the waveform to select an interval, or play and use **Mark start** / **Mark end**. Replay stops on the end mark. Enter the affected words and a specific change, then save the issue against this take. Saved issues are shaded amber on the waveform and can be replayed or deleted.
   All interval times are measured on the **dialogue take** timeline. The Full Scene Mix plays `composite_lead_in` seconds (0.35 s) of ambience before the dialogue starts; the editor converts between the two clocks, so an issue marked in either mode lands on the same words.
2. **Use in retake** appends the issue to the editable director note. Alternatively open **Review this take** to request model findings on a sample. **Use suggestion in retake** copies a suggestion into the draft. The director can edit or discard it.
3. Save direction and select **Render one take**. With server-side OPENAI_API_KEY, Sol compiles the saved note to one of the deployed emotion presets. Chatterbox receives the original words, selected voice reference and effective preset. The selected interval guides listening. Synthesis regenerates the whole line; phrase-local audio replacement is future work.
4. A new generated take gets an independent transcription, word-level alignment, audio comparison with its synthetic cast reference, then phrase-specific suggestions from Sol. Each finding whose phrase is heard in the audio gets `start`/`end` seconds; **Pinpoint & play** loads that interval into the pinpoint panel. A phrase that cannot be located (for example a dropped word) is labelled "not located in the audio". Director markers on the take are sent to the review so the model addresses them. The review uses the take’s direction snapshot. Failed stages preserve completed evidence for a manual retry. Use the take selector to audition alternatives. The director explicitly approves the chosen current revision.
5. All model calls use server-side credentials. OPENAI_API_KEY enables both planning and review. VOICE_ENABLE_GENERATION=1 and the supplied Modal credentials enable a render. Auto-review sends the take and cast reference to OpenAI. Human interval marking, playback and approval work without either credential.

## Implementation map

| System | Implemented contract |
| --- | --- |
| Frontend | Player owns interval selection and replay. The editor displays transcripts, listening evidence and individual suggestions. Applying a note edits a draft only. |
| Backend | POST /api/takes/{id}/markers accepts start and end seconds (take timeline), phrase and note. DELETE /api/takes/{id}/markers/{marker} removes one. POST /api/takes/{id}/review requests or resumes a review. GET /api/studio includes markers, review records and AI configuration status. |
| Data | Additive SQLite tables markers and reviews preserve existing projects. reviews.words stores the aligner's word timings; findings carry nullable start/end. A take can have several human markers and one staged review. Approval remains a separate line command. |
| Models | backend/correction.py uses Responses for Sol, multipart file transcription for GPT-Transcribe, `whisper-1` verbose_json word timestamps for alignment (the only model OpenAI documents for `timestamp_granularities`; deprecated February 2027) and Chat Completions audio inputs for GPT-Audio-1.5. Override IDs with OPENAI_DIRECTOR_MODEL, OPENAI_TRANSCRIBE_MODEL, OPENAI_ALIGN_MODEL, OPENAI_LISTEN_MODEL. Alignment failure is non-fatal: findings stay usable without times. Model cues are draft suggestions. Only allowlisted emotion presets reach synthesis. |
| Operations | The single render worker currently performs automatic reviews inline. A manual review runs on a separate HTTP request. An interrupted review can resume from its last persisted stage. Parallel review workers and a budget ledger are follow-up work. |

## Verification

The automated regression suite injects model and synthesis doubles to check note-to-preset compilation, immutable text, take-specific reviews, partial failures and final human approval. A live cross-provider trial requires OpenAI model access and an enabled Voice Director allowance. Only that trial can establish audio quality or validate the provisional generation form.
