import React, { FormEvent, useEffect, useRef, useState } from "react";
import { api, apiBlob, mediaUrl, Studio, VoiceDraft, VoiceVersion, VoicePrediction } from "./model";
import { Player } from "./Player";
import { shapeReference } from "./voiceDesign";
import { ReferenceInput } from "./ReferenceInput";

const blank: VoiceDraft = {
  name: "",
  movie: "",
  role: "",
  personality: "",
  look: "",
  image: "",
  vocal_pattern: "",
  brief: "",
  sound: "",
  delivery: "",
  correction: "",
  basis: "auto",
  emotion: "neutral",
  authorized: false,
  seed: "Theo",
  pitch: 0,
  color: 0,
  openai_voice: "marin",
  reference_script: "",
  audition: "I thought I knew this place. Listen. Can you hear it too?",
};

/** OpenAI gpt-audio base voices (timbre starting points for AI-generated references). */
const AI_VOICES: [string, string][] = [
  ["alloy", "Neutral, balanced"],
  ["ash", "Clear, assertive, slightly gravelly male"],
  ["ballad", "Warm, emotive, softly British male"],
  ["cedar", "Natural, grounded, deep male"],
  ["coral", "Warm, friendly, upbeat female"],
  ["echo", "Smooth, conversational male"],
  ["fable", "Expressive storyteller, theatrical"],
  ["marin", "Natural, clear, versatile female"],
  ["nova", "Bright, youthful, energetic female"],
  ["onyx", "Very deep, resonant male"],
  ["sage", "Calm, measured, mature female"],
  ["shimmer", "Soft, gentle, airy female"],
  ["verse", "Versatile, expressive, youthful male"],
];

export function voiceLabel(studio: Studio, id: string) {
  const version = studio.versions.find((v) => v.id === id);
  return version ? `${version.name} · v${version.version}` : id;
}

export function castOptions(studio: Studio, movie: string, pinned?: string) {
  const versions = studio.versions.filter(
    (v) =>
      v.id === pinned ||
      (v.active &&
        !v.archived &&
        (!v.movie || v.movie.toLowerCase() === movie.trim().toLowerCase())),
  );
  return [...Object.keys(studio.cast), ...versions.map((v) => v.id)];
}

type Props = {
  studio: Studio;
  refresh: () => Promise<void>;
  report: (s: string) => void;
};

function ProfileForm({
  studio,
  current,
  latest,
  initialNote,
  saved,
  cancel,
}: Pick<Props, "studio"> & {
  current?: VoiceVersion;
  latest?: string;
  initialNote: string;
  saved: (id: string) => Promise<void>;
  cancel: () => void;
}) {
  const [draft, setDraft] = useState<VoiceDraft>(() =>
    current
      ? {
          ...blank,
          ...Object.fromEntries(
            Object.keys(blank).map((key) => [
              key,
              current[key as keyof VoiceDraft],
            ]),
          ),
          basis: "keep",
          correction: initialNote || current.correction,
        }
      : { ...blank },
  );
  const [role, setRole] = useState(current?.role || "");
  const [personality, setPersonality] = useState(current?.personality || "");
  const [look, setLook] = useState(current?.look || "");
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [imagePreview, setImagePreview] = useState<string>(
    current?.image ? `/api/images/${current.image}` : "",
  );
  const [predicting, setPredicting] = useState(false);
  const [prediction, setPrediction] = useState<VoicePrediction | null>(null);

  const archetypes = [
    {
      label: "🎙️ Deep Bass Voice",
      role: "Veteran Detective / Enforcer",
      personality: "Deep resonant bass voice, stern, imposing, heavy low pitch",
      look: "Tall, broad-shouldered 50yo with a weathered heavy jaw",
    },
    {
      label: "🧒 Childish & Playful",
      role: "Adventurous Young Kid",
      personality: "Childish, hyperactive, high-pitched, excited squeaky voice",
      look: "Small 8-year-old boy with messy hair and lively eyes",
    },
    {
      label: "⚡ Stuttering & Anxious",
      role: "Nervous Laboratory Technician",
      personality: "Stuttering, anxious, terrified, hesitant, breathy catches",
      look: "Fidgety thin clerk in wrinkled coat with twitchy glasses",
    },
    {
      label: "👵 Weathered Elder",
      role: "Village Elder / Matriarch",
      personality: "Warm, measured, gentle wisdom, deliberate vocal fry",
      look: "Elderly woman with silver braided hair and patient smile",
    },
    {
      label: "🐍 Sinister Raspy",
      role: "Ruthless Crime Boss",
      personality: "Sinister, raspy whisper, cold, menacing, chillingly calm",
      look: "Pale imposing figure with sharp calculating gaze",
    },
    {
      label: "⚡ Fast-Talking Sarcastic",
      role: "Witty Comic Sidekick",
      personality: "Fast-talking, sarcastic, cynical wit, punchy cadence",
      look: "Quick-moving slender youth with an ironic smirk",
    },
  ];

  async function predictVoice() {
    setPredicting(true);
    setError("");
    try {
      const form = new FormData();
      form.append("role", role);
      form.append("personality", personality);
      form.append("look", look);
      form.append("movie", draft.movie);
      form.append("name", draft.name);
      if (imageFile) {
        form.append("image", imageFile);
      }
      const res = await api<VoicePrediction>(
        "/api/characters/predict-voice",
        "POST",
        form,
      );
      setPrediction(res);
      setDraft((prev) => ({
        ...prev,
        name: prev.name.trim() ? prev.name : res.name,
        role: res.role || role,
        personality: res.personality || personality,
        look: res.look || look,
        vocal_pattern: res.vocal_pattern,
        brief: res.brief,
        sound: res.sound,
        delivery: res.delivery,
        emotion: res.emotion,
        audition: res.audition,
        basis: studio.ai_enabled ? "ai" : "design",
        seed: res.seed,
        pitch: res.pitch,
        color: res.color,
        openai_voice: res.openai_voice || prev.openai_voice,
        reference_script: res.reference_script || prev.reference_script,
        image: res.image || prev.image,
      }));
      if (res.image_url) {
        setImagePreview(res.image_url);
      }
      const nextDraft: VoiceDraft = {
        ...draft, name: draft.name.trim() ? draft.name : res.name, brief: res.brief,
        sound: res.sound, delivery: res.delivery, emotion: res.emotion, audition: res.audition,
        openai_voice: res.openai_voice, reference_script: res.reference_script,
      };
      let generated = false;
      if (studio.ai_enabled) {
        try {
          await generateVoice(nextDraft);
          generated = true;
        } catch (err) {
          setError(`AI voice generation failed (${(err as Error).message}). Using a shaped studio voice instead; you can retry below.`);
          set("basis", "design");
        }
      }
      if (!generated) {
        const shaped = await shapeReference(res.seed, res.pitch, res.color);
        const key = JSON.stringify([res.seed, res.pitch, res.color]);
        setSample({ file: shaped, key, url: URL.createObjectURL(shaped) });
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setPredicting(false);
    }
  }

  const [file, setFile] = useState<File | null>(null);
  const startingRevision = useRef(latest);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sample, setSample] = useState<{
    file: File;
    url: string;
    key: string;
  } | null>(null);
  const shapeKey = JSON.stringify([draft.seed, draft.pitch, draft.color]);
  useEffect(
    () => () => {
      if (sample) URL.revokeObjectURL(sample.url);
    },
    [sample],
  );
  async function shapedFile() {
    if (sample?.key === shapeKey) return sample.file;
    const file = await shapeReference(draft.seed, draft.pitch, draft.color);
    setSample({ file, key: shapeKey, url: URL.createObjectURL(file) });
    return file;
  }
  const set = <K extends keyof VoiceDraft>(key: K, value: VoiceDraft[K]) =>
    setDraft((prev) => ({ ...prev, [key]: value }));

  // AI-generated reference voice (basis "ai").
  const [aiSample, setAiSample] = useState<{ file: File; url: string; key: string } | null>(null);
  const [generating, setGenerating] = useState(false);
  const aiKey = (d: VoiceDraft) => JSON.stringify([d.openai_voice, d.reference_script || d.audition]);
  useEffect(() => () => {
    if (aiSample) URL.revokeObjectURL(aiSample.url);
  }, [aiSample]);
  async function generateVoice(d: VoiceDraft = draft) {
    setGenerating(true);
    try {
      const blob = await apiBlob("/api/characters/reference-voice", {
        openai_voice: d.openai_voice || "marin",
        reference_script: (d.reference_script || d.audition).trim(),
        name: d.name, brief: d.brief, role, look, sound: d.sound,
        delivery: d.delivery, emotion: d.emotion,
      });
      const file = new File([blob], `${(d.name || "character").replace(/\W+/g, "_")}-ai-voice.wav`, { type: "audio/wav" });
      const next = { file, key: aiKey(d), url: URL.createObjectURL(file) };
      setAiSample(next);
      return next.file;
    } finally {
      setGenerating(false);
    }
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const form = new FormData();
      form.append(
        "profile",
        JSON.stringify({
          ...draft,
          role,
          personality,
          look,
          parent: startingRevision.current || "",
          based_on: current?.id || "",
          authorized: draft.basis === "design" || draft.basis === "ai" || draft.authorized,
        }),
      );
      if (imageFile) {
        form.append("image", imageFile);
      }
      if (draft.basis === "upload") {
        if (!file || file.size > 5 * 1024 * 1024)
          throw Error("Choose a reference file up to 5 MiB.");
        form.append("reference", file);
      } else if (draft.basis === "design") {
        form.append("reference", await shapedFile());
      } else if (draft.basis === "ai") {
        const ready = aiSample?.key === aiKey(draft) ? aiSample.file : await generateVoice();
        form.append("reference", ready);
      }
      const path = current
        ? `/api/characters/${current.character}/versions`
        : "/api/characters";
      const result = await api<{ id: string }>(path, "POST", form);
      await saved(result.id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="voice-form" onSubmit={submit} aria-busy={predicting || generating}>
      <h2>{current ? "Refine " + current.name : "Create a character"}</h2>

      <div className="ai-profiler-box">
        <div className="ai-profiler-header">
          <h3>✨ AI Voice Profiler &amp; Role Predictor</h3>
          <p className="ai-profiler-hint">
            Predict acoustic voice pattern (e.g. deep bass, childish, stuttering, raspy) from role, personality, look &amp; concept artwork.
          </p>
        </div>

        <div>
          <label style={{ fontSize: "12px", color: "#375547", fontWeight: 600 }}>
            Quick Archetype Presets
          </label>
          <div className="archetype-pills">
            {archetypes.map((a) => (
              <button
                type="button"
                key={a.label}
                className="archetype-pill"
                onClick={() => {
                  setRole(a.role);
                  setPersonality(a.personality);
                  setLook(a.look);
                }}
              >
                {a.label}
              </button>
            ))}
          </div>
        </div>

        <div className="field-pair">
          <label>
            Character role in movie
            <input
              placeholder="e.g. Hardboiled detective, nervous tech, childish sidekick"
              value={role}
              onChange={(e) => setRole(e.target.value)}
            />
          </label>
          <label>
            Personality &amp; voice pattern
            <input
              placeholder="e.g. Deep bass voice, stern or stuttering, terrified"
              value={personality}
              onChange={(e) => setPersonality(e.target.value)}
            />
          </label>
        </div>

        <div className="field-pair">
          <label>
            Physical look &amp; age
            <input
              placeholder="e.g. Burly 50yo with a heavy jaw, or frail 8yo boy"
              value={look}
              onChange={(e) => setLook(e.target.value)}
            />
          </label>
          <div>
            <label>
              Character artwork / photo <small>(optional)</small>
            </label>
            <div className="image-upload-row">
              {imagePreview && (
                <img
                  src={imagePreview}
                  alt="Character artwork preview"
                  className="char-img-preview"
                />
              )}
              <input
                type="file"
                accept="image/png,image/jpeg,image/webp"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) {
                    setImageFile(f);
                    setImagePreview(URL.createObjectURL(f));
                  }
                }}
              />
              {imagePreview && (
                <button
                  type="button"
                  className="text-button"
                  onClick={() => {
                    setImageFile(null);
                    setImagePreview("");
                    set("image", "");
                  }}
                >
                  Remove
                </button>
              )}
            </div>
          </div>
        </div>

        <div className="buttons" style={{ marginTop: 0 }}>
          <button
            type="button"
            className="predict-btn"
            disabled={predicting || (!role.trim() && !personality.trim() && !look.trim() && !imageFile)}
            onClick={predictVoice}
          >
            {predicting
              ? generating ? "Generating the voice…" : "Designing the voice…"
              : "✨ Predict & Design Voice"}
          </button>
        </div>

        {prediction && (
          <div className="prediction-banner">
            <div className="prediction-banner-top">
              <span className="vocal-pattern-title">
                🎙️ {prediction.vocal_pattern}
                <span className={"design-source " + prediction.source}>
                  {prediction.source === "ai" ? "AI design" : "Keyword estimate"}
                </span>
              </span>
              <div className="acoustic-tags">
                {prediction.source === "ai" && (
                  <span className="acoustic-tag">AI voice: {prediction.openai_voice}</span>
                )}
                <span className="acoustic-tag">Seed: {prediction.seed}</span>
                <span className="acoustic-tag">
                  Pitch: {prediction.pitch > 0 ? `+${prediction.pitch}` : prediction.pitch} st
                </span>
                <span className="acoustic-tag">
                  Brightness: {prediction.color > 0 ? `+${prediction.color}` : prediction.color} dB
                </span>
                <span className="acoustic-tag">Emotion: {prediction.emotion}</span>
              </div>
            </div>
            <p className="prediction-rationale">{prediction.rationale}</p>
            {prediction.notice && <p className="warning">{prediction.notice}</p>}
            {generating && <p className="hint">Generating this character's voice…</p>}
            {draft.basis === "ai" && aiSample?.key === aiKey(draft) && (
              <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                <small style={{ fontWeight: 600, color: "#224738" }}>Character voice:</small>
                <audio controls autoPlay src={aiSample.url} style={{ height: "30px", flex: 1 }} />
              </div>
            )}
            {draft.basis === "design" && sample?.key === shapeKey && (
              <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                <small style={{ fontWeight: 600, color: "#224738" }}>Conditioning preview:</small>
                <audio controls src={sample.url} style={{ height: "30px", flex: 1 }} />
              </div>
            )}
          </div>
        )}
      </div>
      <div className="field-pair">
        <label>
          Character name
          <input
            required
            maxLength={60}
            autoFocus
            value={draft.name}
            onChange={(e) => set("name", e.target.value)}
            placeholder="Nila"
          />
        </label>
        <label>
          Movie or series <small>Optional</small>
          <input
            list="movie-titles"
            maxLength={100}
            value={draft.movie}
            onChange={(e) => set("movie", e.target.value)}
            placeholder="Reusable in any movie"
          />
        </label>
      </div>
      {current && (
        <label>
          Correction for this version
          <textarea
            maxLength={600}
            value={draft.correction}
            onChange={(e) => set("correction", e.target.value)}
            placeholder="Keep the warmth. Make the final question curious instead of anxious."
          />
        </label>
      )}
      <label>
        Who is speaking?
        <textarea
          maxLength={1200}
          value={draft.brief}
          onChange={(e) => set("brief", e.target.value)}
          placeholder="A patient teacher trying to hide how excited she is about a discovery."
        />
      </label>
      <div className="field-pair">
        <label>
          Voice and accent <small>Optional</small>
          <input
            maxLength={400}
            value={draft.sound}
            onChange={(e) => set("sound", e.target.value)}
            placeholder="Low, airy voice with a soft Tamil accent"
          />
        </label>
        <label>
          Pacing and delivery <small>Optional</small>
          <input
            maxLength={400}
            value={draft.delivery}
            onChange={(e) => set("delivery", e.target.value)}
            placeholder="Measured, with a pause before each question"
          />
        </label>
      </div>
      <div className="field-pair">
        <label>
          Voice source
          <select
            value={draft.basis}
            onChange={(e) => {
              set("basis", e.target.value);
              set("authorized", false);
            }}
          >
            {current && <option value="keep">Keep current reference</option>}
            {studio.ai_enabled && <option value="ai">AI-generated voice (unique)</option>}
            <option value="auto">Match brief to studio cast</option>
            <option value="design">Shape a studio voice</option>
            <option value="upload">My reference recording</option>
            {Object.entries(studio.cast).map(([id, description]) => (
              <option key={id} value={id}>
                {id} · {description}
              </option>
            ))}
          </select>
        </label>
        <label>
          Emotion preset
          <select
            value={draft.emotion}
            onChange={(e) => set("emotion", e.target.value)}
          >
            {studio.presets.map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
        </label>
      </div>
      {draft.basis === "ai" ? (
        <div className="voice-source">
          <div className="field-pair">
            <label>
              AI base voice
              <select value={draft.openai_voice || "marin"} onChange={(e) => set("openai_voice", e.target.value)}>
                {AI_VOICES.map(([id, desc]) => (
                  <option key={id} value={id}>{id} · {desc}</option>
                ))}
              </select>
            </label>
            <label>
              Reference script <small>what the voice says in its ~10 s sample</small>
              <textarea
                maxLength={400}
                value={draft.reference_script || ""}
                onChange={(e) => set("reference_script", e.target.value)}
                placeholder="Two or three sentences in the character's own words."
              />
            </label>
          </div>
          <p className="hint">
            The AI performs this script in character, using the voice, accent, delivery and emotion above.
            That recording becomes this character's own reference, which Chatterbox clones for every line.
          </p>
          <div className="buttons">
            <button
              type="button"
              disabled={generating || busy || !(draft.reference_script || draft.audition).trim()}
              onClick={async () => {
                setError("");
                try {
                  await generateVoice();
                } catch (e) {
                  setError((e as Error).message);
                }
              }}
            >
              {generating ? "Generating…" : aiSample ? "Regenerate voice" : "Generate voice"}
            </button>
          </div>
          {aiSample && (
            <>
              <audio controls src={aiSample.url} aria-label="AI-generated reference voice" />
              {aiSample.key !== aiKey(draft) && (
                <p className="hint">You changed the voice or script. Regenerate, or saving will generate it again.</p>
              )}
            </>
          )}
        </div>
      ) : draft.basis === "design" ? (
        <div className="voice-source">
          <label>
            Starting recording
            <select
              value={draft.seed}
              onChange={(e) => set("seed", e.target.value)}
            >
              {Object.entries(studio.cast).map(([id, desc]) => (
                <option key={id} value={id}>
                  {id} · {desc}
                </option>
              ))}
            </select>
          </label>
          <div className="field-pair">
            <label>
              Pitch · {draft.pitch} semitones
              <input
                type="range"
                min="-5"
                max="5"
                value={draft.pitch}
                onChange={(e) => set("pitch", Number(e.target.value))}
              />
            </label>
            <label>
              Brightness · {draft.color} dB
              <input
                type="range"
                min="-9"
                max="9"
                value={draft.color}
                onChange={(e) => set("color", Number(e.target.value))}
              />
            </label>
          </div>
          <p className="hint">
            Pitch also changes the speed of the reference. Listen here before
            casting it.
          </p>
          <div className="buttons">
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                setError("");
                try {
                  await shapedFile();
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              Preview shaped reference
            </button>
          </div>
          {sample?.key === shapeKey && (
            <audio
              controls
              src={sample.url}
              aria-label="Shaped reference preview"
            />
          )}
        </div>
      ) : draft.basis === "upload" ? (
        <div className="voice-source">
          <ReferenceInput file={file} pick={setFile} />
          <p className="hint">
            Use one clear speaker in a quiet room. Aim for about 10 seconds. MP3
            or PCM WAV, up to 30 seconds and 5 MiB.
          </p>
          <label className="rights">
            <input
              required
              type="checkbox"
              checked={draft.authorized}
              onChange={(e) => set("authorized", e.target.checked)}
            />
            I own this voice or have permission to synthesize and review it.
          </label>
        </div>
      ) : (
        <p className="hint">
          The reference supplies the speaker’s sound. A written brief can start
          from Theo, Mara or Ben. With AI direction enabled, the brief guides
          the emotion preset.
        </p>
      )}
      <label>
        Audition line
        <textarea
          required
          maxLength={250}
          value={draft.audition}
          onChange={(e) => set("audition", e.target.value)}
        />
      </label>
      {error && (
        <p role="alert" className="warning">
          {error}
        </p>
      )}
      <div className="buttons">
        <button className="primary" disabled={busy || generating || predicting}>
          {busy ? "Saving…" : current ? "Save new version" : "Create character"}
        </button>
        <button type="button" disabled={busy} onClick={cancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Audition({
  version,
  studio,
  refresh,
  report,
  refine,
}: Props & {
  version: VoiceVersion;
  refine: (note: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [choice, setChoice] = useState("");
  const requestKey = useRef("");
  const takes = studio.takes.filter((t) => t.line === version.id);
  const take = takes.find((t) => t.id === choice) || takes.at(-1);
  const job = studio.jobs.filter((j) => j.line === version.id).at(-1);
  const running = job && ["running", "queued"].includes(job.state);
  const review = studio.reviews.find((r) => r.take === take?.id);
  async function render() {
    setBusy(true);
    try {
      requestKey.current ||= crypto.randomUUID();
      await api(`/api/lines/${version.id}/renders`, "POST", {
        revision: 1,
        request_key: requestKey.current,
      });
      requestKey.current = "";
      setChoice("");
      await refresh();
    } catch (e) {
      report((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="audition">
      <h3>Audition & corrections</h3>
      <blockquote>{version.audition}</blockquote>
      {take && (
        <>
          {takes.length > 1 && (
            <label>
              Audition take
              <select
                value={take.id}
                onChange={(e) => setChoice(e.target.value)}
              >
                {takes.map((t, i) => (
                  <option key={t.id} value={t.id}>
                    Take {i + 1} · {t.emotion}
                  </option>
                ))}
              </select>
            </label>
          )}
          <Player
            key={take.id}
            take={take}
            voice={version.name}
            studio={studio}
            refresh={refresh}
            report={report}
            apply={refine}
            initialMix="solo"
          />
          {review?.status === "complete" && (
            <details className="correction">
              <summary>AI listening notes</summary>
              <p>{review.listening}</p>
              {(
                JSON.parse(review.findings) as {
                  phrase: string;
                  suggestion: string;
                }[]
              ).map((f, i) => (
                <button
                  key={i}
                  onClick={() =>
                    refine([f.phrase, f.suggestion].filter(Boolean).join(" — "))
                  }
                >
                  {f.suggestion} · Use correction
                </button>
              ))}
            </details>
          )}
        </>
      )}
      <div className="buttons">
        <button
          onClick={render}
          disabled={
            !studio.generation_enabled ||
            busy ||
            !!running ||
            job?.state === "uncertain"
          }
        >
          {running ? "Rendering audition…" : "Render audition"}
        </button>
        <button onClick={() => refine("")}>Refine voice</button>
      </div>
      {!studio.generation_enabled && (
        <p className="hint">
          Live generation is off. You can play the source recording and save
          revisions.
        </p>
      )}
      {job?.message && (
        <p className="warning" role="status">
          {job.message}
        </p>
      )}
    </section>
  );
}

export function Characters({ studio, refresh, report }: Props) {
  const [selected, setSelected] = useState("");
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState("");
  const [filter, setFilter] = useState("*");
  const [busy, setBusy] = useState(false);
  const versions = studio.versions;
  const current = versions.find((v) => v.id === selected);
  const history = current
    ? versions.filter((v) => v.character === current.character)
    : [];
  const active = versions.filter((v) => v.active);
  const [archived, setArchived] = useState(false);
  const filtered = active.filter(
    (v) => v.archived === archived && (filter === "*" || v.movie === filter),
  );
  const movies = Array.from(
    new Set(
      [...(studio.projects ?? []).map((p) => p.title), ...studio.scenes.map((s) => s.movie), ...versions.map((v) => v.movie)].filter(Boolean),
    ),
  );
  async function choose(version: VoiceVersion) {
    setBusy(true);
    try {
      await api(
        `/api/characters/${version.character}/casting/${version.id}`,
        "PUT",
      );
      await refresh();
      report("Casting version updated.");
    } catch (e) {
      report((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function refine(text: string) {
    setNote(text);
    setEditing(true);
  }
  return (
    <div className="workspace voice-library">
      <datalist id="movie-titles">
        {movies.map((m) => (
          <option key={m} value={m} />
        ))}
      </datalist>
      <div className="scene-title">
        <h1>Character voices</h1>
        {!editing && (
          <button
            className="library-add"
            onClick={() => {
              setSelected("");
              refine("");
            }}
          >
            ＋ Create character
          </button>
        )}
      </div>
      {editing ? (
        <ProfileForm
          studio={studio}
          current={current}
          latest={history[0]?.id}
          initialNote={note}
          cancel={() => setEditing(false)}
          saved={async (id) => {
            await refresh();
            setSelected(id);
            setEditing(false);
          }}
        />
      ) : current ? (
        <section className="character-detail">
          <button className="text-button" onClick={() => setSelected("")}>
            ← All characters
          </button>
          <div className="voice-heading">
            <div className="voice-heading-info">
              {current.image ? (
                <img
                  src={`/api/images/${current.image}`}
                  alt={current.name}
                  className="char-detail-avatar"
                />
              ) : (
                <span
                  className={"avatar " + (current.seed || "theo").toLowerCase()}
                  style={{ width: 52, height: 52, fontSize: 24 }}
                >
                  {current.name[0]?.toUpperCase() || "?"}
                </span>
              )}
              <div>
                <h2>{current.name}</h2>
                <p>
                  {current.movie || "Independent character"}
                  {current.vocal_pattern && (
                    <span className="pattern-badge">{current.vocal_pattern}</span>
                  )}
                </p>
              </div>
            </div>
            <label>
              Version
              <select
                value={current.id}
                onChange={(e) => setSelected(e.target.value)}
              >
                {history.map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.version}
                    {v.active ? " · Casting version" : ""}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="voice-columns">
            <div className="voice-panel">
              <h3>Voice profile</h3>
              <dl>
                {[
                  ["Vocal pattern", current.vocal_pattern],
                  ["Role", current.role],
                  ["Personality", current.personality],
                  ["Appearance", current.look],
                  ["Character", current.brief],
                  ["Voice and accent", current.sound],
                  ["Delivery", current.delivery],
                  ["Emotion", current.emotion],
                  ["Correction", current.correction],
                ]
                  .filter(([, v]) => v)
                  .map(([k, v]) => (
                    <React.Fragment key={k}>
                      <dt>{k}</dt>
                      <dd>{v}</dd>
                    </React.Fragment>
                  ))}
              </dl>
              <label>Source recording · {current.reference_label}</label>
              <audio
                controls
                key={current.id}
                src={mediaUrl(`/api/cast/${current.id}/audio`)}
                preload="metadata"
              />
              <div className="buttons character-downloads">
                <a className="master-download-btn" download
                  href={mediaUrl(`/api/cast/${current.id}/audio?download=${encodeURIComponent(`${current.name} v${current.version} voice`)}`)}>
                  ⬇ Reference voice
                </a>
                {(() => {
                  const latest = studio.takes.filter((t) => t.line === current.id).at(-1);
                  return latest ? (
                    <a className="master-download-btn" download
                      href={mediaUrl(`/api/takes/${latest.id}/audio?download=${encodeURIComponent(`${current.name} v${current.version} audition`)}`)}>
                      ⬇ Latest audition
                    </a>
                  ) : null;
                })()}
                <a className="master-download-btn" download
                  href={mediaUrl(`/api/characters/export?character=${encodeURIComponent(current.character)}`)}
                  title="Every version: reference voice, latest audition, profile">
                  ⬇ All versions (ZIP)
                </a>
              </div>
              <div className="buttons">
                <button
                  disabled={current.active || busy}
                  onClick={() => choose(current)}
                >
                  {current.active
                    ? "Current casting version"
                    : "Use this version for casting"}
                </button>
              </div>
              <p className="hint">
                Scene lines keep the version they were cast with.
              </p>
              <button
                className="text-button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await api(
                      `/api/characters/${current.character}/archive`,
                      "PUT",
                      { archived: !current.archived },
                    );
                    await refresh();
                    setSelected("");
                    report(
                      current.archived
                        ? "Character restored."
                        : "Character archived.",
                    );
                  } catch (e) {
                    report((e as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {current.archived ? "Restore character" : "Archive character"}
              </button>
            </div>
            <div className="voice-panel">
              <Audition
                key={current.id}
                version={current}
                studio={studio}
                refresh={refresh}
                report={report}
                refine={refine}
              />
              {history.length > 1 && (
                <details className="correction">
                  <summary>Compare saved auditions</summary>
                  {history.map((v) => {
                    const t = studio.takes
                      .filter((t) => t.line === v.id)
                      .at(-1);
                    return (
                      <div key={v.id}>
                        <strong>Version {v.version}</strong>
                        <p>{v.correction || v.brief || v.emotion}</p>
                        {t ? (
                          <audio
                            controls
                            preload="none"
                            src={`/api/takes/${t.id}/audio`}
                          />
                        ) : (
                          <p className="hint">No rendered audition yet.</p>
                        )}
                      </div>
                    );
                  })}
                </details>
              )}
            </div>
          </div>
        </section>
      ) : (
        <>
          <div className="library-toolbar">
            <label>
              Collection
              <select
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                <option value="*">All characters</option>
                <option value="">Independent</option>
                {movies.map((m) => (
                  <option key={m}>{m}</option>
                ))}
              </select>
            </label>
            {!archived && filtered.length > 0 && (
              <a
                className="master-download-btn export-movie-btn"
                href={mediaUrl(`/api/characters/export?collection=${encodeURIComponent(filter)}`)}
                download
                title="Reference voice, latest audition and profile of every character shown"
              >
                ⬇ Export {filter === "*" ? "all" : filter || "independent"} voices (ZIP)
              </a>
            )}
            <button
              className="text-button"
              onClick={() => {
                setArchived(!archived);
                setFilter("*");
              }}
            >
              {archived
                ? "Show current characters"
                : "Show archived characters"}
            </button>
          </div>
          {filtered.length ? (
            <div className="voice-grid">
              {filtered.map((v) => (
                <button
                  key={v.character}
                  className="voice-card"
                  onClick={() => setSelected(v.id)}
                >
                  <div className="voice-card-top">
                    {v.image ? (
                      <img
                        src={`/api/images/${v.image}`}
                        alt={v.name}
                        className="char-card-avatar"
                      />
                    ) : (
                      <span className={"avatar " + (v.seed || "theo").toLowerCase()}>
                        {v.name[0]?.toUpperCase() || "?"}
                      </span>
                    )}
                    <div>
                      <small>{v.movie || "Independent"}</small>
                      <strong>{v.name}</strong>
                    </div>
                  </div>
                  {v.vocal_pattern && (
                    <span className="vocal-pattern-pill">{v.vocal_pattern}</span>
                  )}
                  <span>{v.brief || v.sound || v.reference_label}</span>
                  <em>Manage voice →</em>
                </button>
              ))}
            </div>
          ) : (
            <div className="library-empty">
              <h2>
                {active.length
                  ? "No characters in this collection"
                  : "Add your first character voice"}
              </h2>
              <p>
                Describe the performer or bring a reference clip. Save an
                independent voice to cast it across movies.
              </p>
            </div>
          )}
        </>
      )}
    </div>
  );
}
