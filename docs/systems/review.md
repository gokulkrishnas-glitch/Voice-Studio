# Review and evaluation

**Owns** evidence for the creator’s final selection. An imported reference performance and a freshly generated take always have distinguishable origins.

## Initial manual workflow

Humans audition and approve individual takes. The supplied review PDF is historical sample evidence. The studio must not imply a new transcript, emotion score or automated pass when a reviewer has not run.

## Review pipeline and remaining qualification

1. Decode the waveform, check clipping and empty output, measure native duration and compare with the line’s timing mode. A shorter reading may fit an open-ended shot window.
2. Transcribe independently with GPT-Transcribe and compare locale-normalized wording to the approved script. Preserve exact source text. Flag unexpected repetition, omissions and glossary terms. Directed laughter may legitimately be present. Use a separate aligner for word boundaries when required.
3. For directed, flagged or sampled takes, ask GPT-Audio-1.5 to compare the cast reference and desired delivery. Request concrete, replayable observations and an uncertainty outcome. Application code validates responses before display. An unavailable reviewer leaves the take pending.
4. Let the creator compare in scene context, reject with a short note, approve or undo. Two failed creative attempts for the same note lead back to a person.

## Qualification

Use the provided story for regression and held-out lines across animation, drama and education for blind listening. Proposed pilot criteria are 70% majority preference for directed revisions, 80% cast acceptance and 75% agreement before automatic ranking. Include ties in the denominator. Measure per genre, character and intensity. These are evaluation targets.

**Verify** the first playful cries and final desperate cry are distinguishable, Mara stays recognizable when she becomes gentle, and a reviewer never overwrites approved words or auto-promotes a take.

## Correction workflow update

The [implemented correction workflow](../corrections.md) covers note compilation, automated take review, timestamped human issues, editable suggestions and final approval. It supersedes the initial manual-only milestone above.
