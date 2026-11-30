import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  api,
  AuthSession,
  AuthUser,
  onUnauthorized,
  setCsrf,
  Studio,
  Line,
  Scene,
  Take,
  Project,
  EmotionSpan,
  FoleyCue,
  MusicPreset,
  mediaUrl,
  setProjectContext,
} from "./model";
import { Player, type PinFocus, type WordTiming } from "./Player";
import { ExportStudio } from "./Export";
import { Auth, BrandMark } from "./Auth";
import { Characters, castOptions, voiceLabel } from "./Characters";
import { SoundLibrary } from "./Sounds";
import { Collaborators } from "./Collaborators";
import "./style.css";

type Draft = {
  note: string;
  voice: string;
  emotion: string;
  revision: number;
  emotion_arc: EmotionSpan[];
  foley: FoleyCue[];
  ambience: { type: string; volume: number; custom?: string } | null;
};

const initialDraft = (l: Line): Draft => {
  let arc: EmotionSpan[] = [];
  try {
    arc = l.emotion_arc ? JSON.parse(l.emotion_arc) : [];
  } catch {}
  let foley: FoleyCue[] = [];
  try {
    foley = l.foley ? JSON.parse(l.foley) : [];
  } catch {}
  let amb = null;
  try {
    amb = l.ambience ? JSON.parse(l.ambience) : null;
  } catch {}
  return {
    note: l.note,
    voice: l.voice,
    emotion: l.emotion,
    revision: l.revision,
    emotion_arc: Array.isArray(arc) ? arc : [],
    foley: Array.isArray(foley) ? foley : [],
    ambience: amb,
  };
};
function Editor({
  line,
  studio,
  refresh,
  report,
  drafts,
  setDrafts,
  readOnly = false,
}: {
  line: Line;
  studio: Studio;
  refresh: () => Promise<void>;
  report: (s: string) => void;
  drafts: Record<string, Draft>;
  setDrafts: React.Dispatch<React.SetStateAction<Record<string, Draft>>>;
  readOnly?: boolean;
}) {
  const [choice, setChoice] = useState(""),
    [busy, setBusy] = useState(false);
  const draft = drafts[line.id] ?? initialDraft(line);
  const parsedLineArc = React.useMemo(() => {
    try {
      return line.emotion_arc ? JSON.parse(line.emotion_arc) : [];
    } catch {
      return [];
    }
  }, [line.emotion_arc]);
  const parsedLineFoley = React.useMemo(() => {
    try {
      return line.foley ? JSON.parse(line.foley) : [];
    } catch {
      return [];
    }
  }, [line.foley]);
  const parsedLineAmbience = React.useMemo(() => {
    try {
      return line.ambience ? JSON.parse(line.ambience) : null;
    } catch {
      return null;
    }
  }, [line.ambience]);

  const dirty =
    draft.note !== line.note ||
    draft.voice !== line.voice ||
    draft.emotion !== line.emotion ||
    JSON.stringify(draft.emotion_arc || []) !== JSON.stringify(parsedLineArc) ||
    JSON.stringify(draft.foley || []) !== JSON.stringify(parsedLineFoley) ||
    JSON.stringify(draft.ambience || null) !== JSON.stringify(parsedLineAmbience);
  const takes = studio.takes.filter((t) => t.line === line.id);
  const [alternate, setAlternate] = useState("");
  const selected =
    takes.find((t) => t.id === choice) ??
    takes.find((t) => t.id === line.approved) ??
    takes[takes.length - 1];
  const review = studio.reviews.find((r) => r.take === selected?.id);
  const reviewWords: WordTiming[] = React.useMemo(() => {
    try {
      const parsed = JSON.parse(review?.words || "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }, [review?.words]);
  const reviewFindings: {
    phrase: string;
    observation: string;
    suggestion: string;
    start?: number | null;
    end?: number | null;
  }[] = React.useMemo(() => {
    try {
      const parsed = JSON.parse(review?.findings || "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }, [review?.findings]);
  const [focus, setFocus] = useState<PinFocus | null>(null);
  const applyNote = (note: string) =>
    patch({
      note: [draft.note, note].filter(Boolean).join("\n").slice(0, 2000),
    });
  const job = studio.jobs.filter((j) => j.line === line.id).at(-1);
  const working = !!job && ["queued", "running"].includes(job.state);
  const requestKey = useRef<{ revision: number; key: string } | null>(null);

  // States for Multi-Emotion Arc, Ambience, and Foley Cues
  const [predictingArc, setPredictingArc] = useState(false);
  const [addingFoley, setAddingFoley] = useState(false);
  const [newCueSFX, setNewCueSFX] = useState("gunshot");
  const [newCueLabel, setNewCueLabel] = useState("Gunshot");
  const [newCuePos, setNewCuePos] = useState<"start" | "middle" | "end">("middle");
  const [newCueOffset, setNewCueOffset] = useState(1.0);
  const [newCueVol, setNewCueVol] = useState(0.85);

  const [previewAudio, setPreviewAudio] = useState<HTMLAudioElement | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  const togglePreviewSound = (url: string) => {
    if (previewAudio && previewUrl === url) {
      previewAudio.pause();
      setPreviewAudio(null);
      setPreviewUrl(null);
      return;
    }
    if (previewAudio) {
      previewAudio.pause();
    }
    const a = new Audio(mediaUrl(url));
    a.play().catch(() => report("Audio preview unavailable."));
    a.onended = () => {
      setPreviewAudio(null);
      setPreviewUrl(null);
    };
    setPreviewAudio(a);
    setPreviewUrl(url);
  };

  const scene = studio.scenes.find((s) => s.id === line.scene);
  let sceneAmbience: { type: string; volume: number; name?: string } | null = null;
  try {
    sceneAmbience = scene?.ambience ? JSON.parse(scene.ambience) : null;
  } catch {}
  const currentAmbienceType =
    draft.ambience?.type || sceneAmbience?.type || studio.soundscapes?.[0]?.id || "beach";
  const currentAmbienceVol =
    draft.ambience?.volume ?? sceneAmbience?.volume ?? 0.25;

  function patch(v: Partial<Draft>) {
    setDrafts((a) => ({ ...a, [line.id]: { ...draft, ...v } }));
  }
  function clear() {
    setDrafts((a) => {
      const b = { ...a };
      delete b[line.id];
      return b;
    });
  }
  async function act(task: () => Promise<void>) {
    setBusy(true);
    try {
      await task();
      await refresh();
    } catch (e) {
      report((e as Error).message);
      await refresh().catch(() => {});
    } finally {
      setBusy(false);
    }
  }
  const save = () =>
    act(async () => {
      await api("/api/lines/" + line.id + "/direction", "PUT", {
        revision: line.revision,
        note: draft.note,
        voice: draft.voice,
        emotion: draft.emotion,
        emotion_arc: draft.emotion_arc,
        foley: draft.foley,
        ambience: draft.ambience,
      });
      clear();
      report("Direction, soundscape, and cues saved.");
    });
  async function render() {
    await act(async () => {
      if (!requestKey.current || requestKey.current.revision !== line.revision)
        requestKey.current = {
          revision: line.revision,
          key: crypto.randomUUID(),
        };
      await api("/api/lines/" + line.id + "/renders", "POST", {
        revision: line.revision,
        request_key: requestKey.current.key,
      });
      requestKey.current = null;
      report("Take queued. You can keep working.");
    });
  }
  return (
    <section className="editor" aria-label="Direction editor">
      <fieldset className="editor-access-fieldset" disabled={readOnly}>
      <div className="kicker">
        <span className="live-dot" /> DIRECTION DESK{" "}
        <span className="code">{line.shot}</span>
      </div>
      <div className="speaker">
        <span className={"avatar " + line.voice.toLowerCase()}>
          {line.speaker[0]}
        </span>
        <b>{line.speaker}</b>
        <span>{line.seconds ? line.seconds + " s shot" : "Open timing"}</span>
      </div>
      <h2>“{line.text}”</h2>
      {selected ? (
        <>
          <Player
            key={selected.id}
            take={selected}
            voice={voiceLabel(studio, selected.voice)}
            studio={studio}
            line={line}
            scene={scene}
            refresh={refresh}
            report={report}
            apply={applyNote}
            words={reviewWords}
            focus={focus && focus.take === selected.id ? focus : null}
            readOnly={readOnly}
          />
          <details className="correction">
            <summary>
              Review this take · {review?.status ?? "unreviewed"}
            </summary>
            {review?.transcript && (
              <p>
                <b>Words heard</b> {review.transcript}
              </p>
            )}
            {review?.listening && (
              <p>
                <b>Listening notes</b> {review.listening}
              </p>
            )}
            {review?.error && <p role="status">{review.error}</p>}
            {reviewFindings.map((f, i) => {
              const pinned = typeof f.start === "number" && typeof f.end === "number";
              return (
                <section key={i}>
                  <strong>
                    {f.phrase || "Whole line"}
                    {pinned && (
                      <span className="finding-time">
                        {" "}· {f.start!.toFixed(2)}–{f.end!.toFixed(2)} s
                      </span>
                    )}
                    {f.phrase && !pinned && review?.status === "complete" && (
                      <span className="finding-time"> · not located in the audio</span>
                    )}
                  </strong>
                  <p>{f.observation}</p>
                  <p>{f.suggestion}</p>
                  <div className="buttons">
                    {pinned && (
                      <button
                        type="button"
                        onClick={() =>
                          setFocus({
                            start: f.start!,
                            end: f.end!,
                            phrase: f.phrase,
                            note: f.suggestion,
                            take: selected.id,
                            nonce: Date.now(),
                          })
                        }
                      >
                        ▶ Pinpoint &amp; play
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() =>
                        applyNote(
                          [f.phrase, f.suggestion].filter(Boolean).join(" — "),
                        )
                      }
                    >
                      Use suggestion in retake
                    </button>
                  </div>
                </section>
              );
            })}
            {review?.status === "complete" && review.findings === "[]" && (
              <p>No correction suggested. Listen before approving.</p>
            )}
            <button
              disabled={
                busy ||
                !studio.ai_enabled ||
                ["complete", "running", "pending"].includes(
                  review?.status ?? "",
                )
              }
              onClick={() =>
                act(async () => {
                  await api("/api/takes/" + selected.id + "/review", "POST");
                })
              }
            >
              {busy ? "Working…" : "Run AI review"}
            </button>
            {!studio.ai_enabled && (
              <p>Configure OPENAI_API_KEY on the server to enable AI review.</p>
            )}
          </details>
          <div className="take-actions">
            {takes.length > 1 && (
              <button
                onClick={() => {
                  const other =
                    takes.find(
                      (t) => t.id === alternate && t.id !== selected.id,
                    ) ?? [...takes].reverse().find((t) => t.id !== selected.id);
                  if (other) {
                    setAlternate(selected.id);
                    setChoice(other.id);
                  }
                }}
              >
                Switch comparison take
              </button>
            )}
            <label>
              Take{" "}
              <select
                aria-label="Audition take"
                value={selected.id}
                onChange={(e) => {
                  setAlternate(selected.id);
                  setChoice(e.target.value);
                }}
              >
                {takes.map((t, i) => (
                  <option value={t.id} key={t.id}>
                    {i + 1} · {t.source === "sample" ? "Imported" : "Generated"}
                    {t.id === line.approved ? " · Approved" : ""}
                  </option>
                ))}
              </select>
            </label>
            <button
              disabled={busy || dirty || selected.revision !== line.revision}
              onClick={() =>
                act(async () => {
                  await api("/api/lines/" + line.id + "/approval", "PUT", {
                    revision: line.revision,
                    take: line.approved === selected.id ? null : selected.id,
                    previous: line.approved,
                  });
                  report(
                    line.approved === selected.id
                      ? "Approval removed."
                      : "Take approved.",
                  );
                })
              }
            >
              {line.approved === selected.id ? "Undo approval" : "Approve take"}
            </button>
            {line.approved && (
              <a href={mediaUrl("/api/lines/" + line.id + "/download")} download>
                Download
              </a>
            )}
          </div>
          {selected.revision !== line.revision && (
            <p className="hint">
              This recording belongs to an earlier direction. Render a new take
              to approve this revision.
            </p>
          )}
        </>
      ) : (
        <div className="empty-take">
          No recording yet. Choose a voice and emotion for the first take.
        </div>
      )}
      <h3>Performance direction</h3>
      <div className="field-pair">
        <label>
          Cast voice
          <select
            value={draft.voice}
            onChange={(e) => {
              const voice = e.target.value;
              const profile = studio.versions.find(v => v.id === voice);
              patch(profile ? {voice, emotion: profile.emotion} : {voice});
            }}
          >
            {castOptions(studio, studio.scenes.find(s => s.id === line.scene)!.movie, line.voice).map((v) => (
              <option key={v} value={v}>{voiceLabel(studio, v)}</option>
            ))}
          </select>
        </label>
        <label>
          Emotion preset
          <select
            value={draft.emotion}
            onChange={(e) => patch({ emotion: e.target.value })}
          >
            {studio.presets.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        </label>
      </div>
      <label>
        Director’s note
        <textarea
          value={draft.note}
          maxLength={2000}
          onChange={(e) => patch({ note: e.target.value })}
          placeholder="How should this line feel?"
        />
      </label>
      {/* 1. Multi-Emotion Dialogue Delivery */}
      <div className="direction-sub-panel">
        <div className="section-header-row">
          <div>
            <h4>🎭 Multi-Emotion Delivery</h4>
            <small>Direct mixed emotions within this dialogue (e.g. panic phrase followed by calm)</small>
          </div>
          <button
            type="button"
            className="ai-arc-btn"
            disabled={predictingArc}
            onClick={async () => {
              setPredictingArc(true);
              try {
                const res = await api<{ spans: EmotionSpan[] }>(
                  `/api/lines/${line.id}/predict-emotion-arc`,
                  "POST",
                );
                if (res.spans && res.spans.length > 0) {
                  patch({ emotion_arc: res.spans });
                  report(`✨ Detected ${res.spans.length} emotional phrases for Chatterbox!`);
                }
              } catch (e) {
                report((e as Error).message);
              } finally {
                setPredictingArc(false);
              }
            }}
          >
            {predictingArc ? "Analyzing Arc…" : "✨ AI Auto-Detect Emotion Arc"}
          </button>
        </div>

        {draft.emotion_arc && draft.emotion_arc.length > 0 ? (
          <div className="emotion-spans-container">
            {draft.emotion_arc.map((span, idx) => (
              <div key={span.id || idx} className="emotion-span-card">
                <span className="span-index-badge">{idx + 1}</span>
                <input
                  className="span-phrase-input"
                  value={span.phrase}
                  onChange={(e) => {
                    const val = e.target.value;
                    const next = draft.emotion_arc.map((s, i) =>
                      i === idx ? { ...s, phrase: val } : s,
                    );
                    patch({ emotion_arc: next });
                  }}
                  placeholder="Phrase words…"
                />
                <select
                  className="span-emotion-select"
                  value={span.emotion}
                  onChange={(e) => {
                    const val = e.target.value;
                    const next = draft.emotion_arc.map((s, i) =>
                      i === idx ? { ...s, emotion: val } : s,
                    );
                    patch({ emotion_arc: next });
                  }}
                >
                  {studio.presets.map((emo) => (
                    <option key={emo} value={emo}>
                      {emo}
                    </option>
                  ))}
                </select>
                {span.confidence ? (
                  <span className="span-conf-tag" title="AI confidence">
                    {Math.round(span.confidence * 100)}%
                  </span>
                ) : null}
                <button
                  type="button"
                  className="span-remove-btn"
                  title="Remove this phrase span"
                  onClick={() => {
                    const next = draft.emotion_arc.filter((_, i) => i !== idx);
                    patch({ emotion_arc: next });
                  }}
                >
                  ×
                </button>
              </div>
            ))}
            <div className="span-actions-row">
              <button
                type="button"
                className="add-span-btn"
                onClick={() => {
                  const next = [
                    ...draft.emotion_arc,
                    {
                      id: `span_${draft.emotion_arc.length + 1}`,
                      phrase: "New phrase",
                      emotion: "calm",
                    },
                  ];
                  patch({ emotion_arc: next });
                }}
              >
                ＋ Add phrase span
              </button>
              <button
                type="button"
                className="clear-span-btn"
                onClick={() => patch({ emotion_arc: [] })}
              >
                Reset to single emotion
              </button>
            </div>
          </div>
        ) : (
          <p className="arc-empty-hint">
            Line will follow the dominant <b>{draft.emotion}</b> emotion. Click <b>✨ AI Auto-Detect Emotion Arc</b> to direct words/phrases with different emotions (e.g. panic into calm).
          </p>
        )}
      </div>

      {/* 2. Scene Background Atmosphere / Soundscape Bed */}
      <div className="direction-sub-panel">
        <div className="section-header-row">
          <div>
            <h4>🌊 Scene Background Atmosphere (Soundscape)</h4>
            <small>Acoustic background bed (e.g. beach waves, forest wind/birds, rain, city streets)</small>
          </div>
        </div>
        <div className="field-pair">
          <label>
            Soundscape Preset
            <select
              value={currentAmbienceType}
              onChange={(e) => {
                const t = e.target.value;
                const preset = studio.soundscapes?.find((s) => s.id === t);
                const vol = draft.ambience?.volume ?? preset?.default_volume ?? 0.25;
                patch({ ambience: { type: t, volume: vol } });
              }}
            >
              {studio.soundscapes?.map((sc) => (
                <option key={sc.id} value={sc.id}>
                  {sc.icon} {sc.name} ({sc.category})
                </option>
              ))}
            </select>
          </label>
          <label>
            Atmosphere Bed Level ({Math.round(currentAmbienceVol * 100)}%)
            <input
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={currentAmbienceVol}
              onChange={(e) => {
                const vol = parseFloat(e.target.value);
                patch({ ambience: { type: currentAmbienceType, volume: vol } });
              }}
            />
          </label>
        </div>
        <div className="ambience-controls-row">
          <button
            type="button"
            className="audition-sound-btn"
            onClick={() =>
              togglePreviewSound(`/api/soundscapes/ambience/${currentAmbienceType}/audio`)
            }
          >
            {previewUrl?.includes(currentAmbienceType)
              ? "⏹ Stop Ambience"
              : "▶ Audition Ambience"}
          </button>
          <button
            type="button"
            className="apply-scene-amb-btn"
            onClick={async () => {
              if (!scene) return;
              await api(`/api/scenes/${scene.id}/ambience`, "PUT", {
                type: currentAmbienceType,
                volume: currentAmbienceVol,
                name:
                  studio.soundscapes?.find((s) => s.id === currentAmbienceType)?.name ||
                  currentAmbienceType,
              });
              report(`Applied ${currentAmbienceType} atmosphere to all lines in ${scene.title}.`);
              await refresh();
            }}
          >
            Apply to Entire Scene Master
          </button>
        </div>
      </div>

      {/* 3. Foley & Sound Effects (SFX) Cues */}
      <div className="direction-sub-panel">
        <div className="section-header-row">
          <div>
            <h4>💥 Foley & Sound Effects (SFX) Cues</h4>
            <small>Anchor sound effects before, in middle of, or after dialogue (gunshots, gun cock, door slam, footsteps)</small>
          </div>
          <button
            type="button"
            className="add-foley-btn"
            onClick={() => setAddingFoley(!addingFoley)}
          >
            {addingFoley ? "Cancel Cue" : "＋ Add Foley Cue"}
          </button>
        </div>

        {draft.foley && draft.foley.length > 0 ? (
          <div className="foley-cues-list">
            {draft.foley.map((cue, idx) => {
              const preset = studio.foley?.find((f) => f.id === cue.sfx);
              return (
                <div key={cue.id || idx} className="foley-cue-card">
                  <span className="cue-icon">{preset?.icon || "💥"}</span>
                  <div className="cue-info">
                    <strong>{cue.label}</strong>
                    <span>
                      Placement: {cue.position}{" "}
                      {cue.position === "middle" ? `(+${cue.offset.toFixed(1)}s into line)` : ""} · Vol:{" "}
                      {Math.round(cue.volume * 100)}%
                    </span>
                  </div>
                  <div className="cue-actions">
                    <button
                      type="button"
                      className="cue-play-btn"
                      title="Audition SFX"
                      onClick={() =>
                        togglePreviewSound(`/api/soundscapes/foley/${cue.sfx}/audio`)
                      }
                    >
                      {previewUrl?.includes(cue.sfx) ? "⏹ Stop" : "▶ Audition"}
                    </button>
                    <button
                      type="button"
                      className="cue-delete-btn"
                      title="Delete cue"
                      onClick={() => {
                        const next = draft.foley.filter((_, i) => i !== idx);
                        patch({ foley: next });
                      }}
                    >
                      ×
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="foley-empty-hint">
            No Foley cues added yet. Click <b>＋ Add Foley Cue</b> to add action sounds (e.g. Gunshot, Gun Cock, Door Slam, Footsteps).
          </p>
        )}

        {addingFoley && (
          <div className="foley-builder-box">
            <h5>Add Foley Sound Effect</h5>
            <div className="field-pair">
              <label>
                SFX Sound
                <select
                  value={newCueSFX}
                  onChange={(e) => {
                    setNewCueSFX(e.target.value);
                    const f = studio.foley?.find((x) => x.id === e.target.value);
                    if (f) setNewCueLabel(f.name);
                  }}
                >
                  {studio.foley?.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.icon} {f.name} ({f.category})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Cue Placement
                <select
                  value={newCuePos}
                  onChange={(e) =>
                    setNewCuePos(e.target.value as "start" | "middle" | "end")
                  }
                >
                  <option value="start">Pre-line (Before character speaks)</option>
                  <option value="middle">In-line (During dialogue at timestamp)</option>
                  <option value="end">Post-line (After character speaks)</option>
                </select>
              </label>
            </div>
            {newCuePos === "middle" && (
              <label>
                Timeline Offset (+{newCueOffset.toFixed(1)}s into take)
                <input
                  type="range"
                  min="0"
                  max={Math.max(3, line.seconds || 5)}
                  step="0.1"
                  value={newCueOffset}
                  onChange={(e) => setNewCueOffset(parseFloat(e.target.value))}
                />
              </label>
            )}
            <div className="field-pair">
              <label>
                Cue Volume ({Math.round(newCueVol * 100)}%)
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.05"
                  value={newCueVol}
                  onChange={(e) => setNewCueVol(parseFloat(e.target.value))}
                />
              </label>
              <div className="foley-builder-buttons">
                <button
                  type="button"
                  onClick={() =>
                    togglePreviewSound(`/api/soundscapes/foley/${newCueSFX}/audio`)
                  }
                >
                  ▶ Audition
                </button>
                <button
                  type="button"
                  className="primary"
                  onClick={() => {
                    const f = studio.foley?.find((x) => x.id === newCueSFX);
                    const cue: FoleyCue = {
                      id: `cue_${Date.now()}`,
                      sfx: newCueSFX,
                      label: newCueLabel || f?.name || newCueSFX,
                      position: newCuePos,
                      offset: newCueOffset,
                      volume: newCueVol,
                    };
                    patch({ foley: [...draft.foley, cue] });
                    setAddingFoley(false);
                    report(`Added ${cue.label} Foley cue.`);
                  }}
                >
                  Save Cue to Line
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="buttons">
        <button className="primary" disabled={!dirty || busy} onClick={save}>
          Save direction
        </button>
        {dirty && <button onClick={clear}>Discard edits</button>}
        <button
          disabled={dirty || busy || working || !studio.generation_enabled}
          onClick={render}
        >
          {working ? "Rendering…" : "Render one take"}
        </button>
      </div>
      {dirty && <p className="hint">Unsaved changes</p>}
      {!studio.generation_enabled && (
        <p className="hint">
          Live generation is off. Sample playback and direction editing are
          available.
        </p>
      )}
      {job?.message && (
        <p role="status" className="warning">
          {job.message}
        </p>
      )}
      </fieldset>
    </section>
  );
}

function ProjectForm({
  close,
  created,
}: {
  close: () => void;
  created: (project: Project) => Promise<void>;
}) {
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState("film");
  const [description, setDescription] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  return (
    <dialog ref={dialog} onCancel={close} aria-labelledby="project-modal-title">
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          try {
            const p = await api<Project>("/api/projects", "POST", {
              title,
              kind,
              description,
            });
            await created(p);
            close();
          } catch (err) {
            setError((err as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="modal-head">
          <h2 id="project-modal-title">Create movie or project</h2>
          <button type="button" onClick={close} aria-label="Close">
            ×
          </button>
        </div>
        <label>
          Project name
          <input
            autoFocus
            required
            maxLength={100}
            placeholder="e.g. The Boy Who Cried Wolf"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <label>
          Project type
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="film">Film / Movie</option>
            <option value="series">Series / Television</option>
            <option value="audiobook">Audiobook</option>
            <option value="podcast">Podcast / Audio drama</option>
            <option value="game">Video game</option>
            <option value="advertising">Commercial / Advertising</option>
            <option value="education">Educational</option>
            <option value="other">Other</option>
          </select>
        </label>
        <label>
          Premise or description <small>(optional)</small>
          <textarea
            rows={3}
            maxLength={500}
            placeholder="Brief notes about the story, setting, or target tone…"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        {error && <p role="alert">{error}</p>}
        <button className="primary" disabled={busy || !title.trim()}>
          {busy ? "Creating…" : "Create project"}
        </button>
      </form>
    </dialog>
  );
}

export function parseSceneCharacters(chars?: string): string[] {
  if (!chars) return [];
  try {
    const parsed = JSON.parse(chars);
    if (Array.isArray(parsed)) return parsed.map((c) => String(c).trim().replace(/^\[?"?|"?\]?$/g, "")).filter(Boolean);
  } catch {}
  return chars.split(",").map((c) => c.trim().replace(/^\[?"?|"?\]?$/g, "")).filter(Boolean);
}

function SceneForm({
  studio,
  initialProjectId,
  close,
  created,
  openNewProject,
  lockProject = false,
}: {
  studio: Studio;
  initialProjectId: string;
  close: () => void;
  created: (id: string, projectId: string) => Promise<void>;
  openNewProject?: () => void;
  lockProject?: boolean;
}) {
  const [projectId, setProjectId] = useState(
    initialProjectId && studio.projects.some((p) => p.id === initialProjectId)
      ? initialProjectId
      : studio.projects[0]?.id ?? ""
  );
  const currentProject = studio.projects.find((p) => p.id === projectId);
  const movieName = currentProject ? currentProject.title : (studio.scenes[0]?.movie ?? "The Boy Who Cried Wolf");
  const availableVoices = castOptions(studio, movieName);

  const [title, setTitle] = useState("");
  const [setting, setSetting] = useState("Interior");
  const [ambiencePreset, setAmbiencePreset] = useState(studio.soundscapes?.[0]?.id ?? "beach_waves");
  const [ambienceVolume, setAmbienceVolume] = useState(0.25);
  const [selectedChars, setSelectedChars] = useState<string[]>(availableVoices);
  const [optionalScript, setOptionalScript] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  useEffect(() => {
    const nextVoices = castOptions(studio, movieName);
    setSelectedChars(nextVoices);
  }, [projectId]);

  const toggleCharacter = (charId: string) => {
    setSelectedChars((prev) =>
      prev.includes(charId) ? prev.filter((c) => c !== charId) : [...prev, charId]
    );
  };

  const selectAll = () => setSelectedChars(availableVoices);
  const clearAll = () => setSelectedChars([]);

  return (
    <dialog ref={dialog} onCancel={close} aria-labelledby="import-title" className="modal-scene-dialog">
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (selectedChars.length === 0) {
            setError("Please select at least one character present in this scene.");
            return;
          }
          setBusy(true);
          try {
            const s = await api<{ id: string }>("/api/scenes", "POST", {
              title: title.trim(),
              setting: setting.trim() || "Interior",
              movie: movieName,
              project: projectId,
              characters: selectedChars,
              ambience: {
                type: ambiencePreset,
                volume: ambienceVolume,
              },
              script: optionalScript.trim(),
              voice: selectedChars[0] || "",
            });
            await created(s.id, projectId);
            close();
          } catch (err) {
            setError((err as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="modal-head">
          <h2 id="import-title">🎬 Add Scene</h2>
          <button type="button" onClick={close} aria-label="Close">
            ×
          </button>
        </div>

        <label>
          Scene name
          <input
            autoFocus
            required
            maxLength={100}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. Dawn at the Fortress, The Shoreline Escape"
          />
        </label>

        <label>
          Movie / Project
          <select
            value={projectId}
            disabled={lockProject}
            onChange={(e) => {
              const val = e.target.value;
              if (val === "__new__") {
                close();
                openNewProject?.();
                return;
              }
              setProjectId(val);
            }}
          >
            {studio.projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title} ({p.kind || "film"})
              </option>
            ))}
            {!lockProject && <option value="__new__">＋ Create new movie / project…</option>}
          </select>
        </label>

        <div className="form-grid-2">
          <label>
            Setting / Location
            <input
              maxLength={200}
              value={setting}
              onChange={(e) => setSetting(e.target.value)}
              placeholder="e.g. Windswept cliffside at dusk, Forge workshop"
            />
          </label>

          <label>
            Background Atmosphere
            <select
              value={ambiencePreset}
              onChange={(e) => setAmbiencePreset(e.target.value)}
            >
              {(studio.soundscapes ?? []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.icon} {s.name} ({s.category})
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="characters-selection-group">
          <div className="characters-selection-header">
            <label className="characters-selection-label">
              Characters present in this scene
            </label>
            <div className="char-selection-actions">
              <button type="button" onClick={selectAll} className="char-quick-btn">
                Select All
              </button>
              <button type="button" onClick={clearAll} className="char-quick-btn">
                Clear
              </button>
            </div>
          </div>
          <p className="hint">
            Select the cast members who appear and speak in this scene.
          </p>
          <div className="characters-presence-grid">
            {availableVoices.map((v) => {
              const checked = selectedChars.includes(v);
              const label = voiceLabel(studio, v);
              return (
                <label
                  key={v}
                  className={"char-presence-card " + (checked ? "checked" : "")}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleCharacter(v)}
                  />
                  <div className="char-presence-avatar">
                    <span>{label.charAt(0).toUpperCase()}</span>
                  </div>
                  <div className="char-presence-name">
                    <strong>{label}</strong>
                    <small>{v.includes("_v") ? "Custom Voice" : "Cast Voice"}</small>
                  </div>
                </label>
              );
            })}
          </div>
        </div>

        <details className="optional-script-accordion">
          <summary>Paste initial dialogue script (optional)</summary>
          <p className="hint">
            You can leave this empty and add dialogue lines and musical score interludes directly in the timeline.
          </p>
          <textarea
            rows={4}
            value={optionalScript}
            onChange={(e) => setOptionalScript(e.target.value)}
            placeholder={"Theo: I can explain.\nMara: I’m listening."}
          />
        </details>

        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" onClick={close}>Cancel</button>
          <button className="primary" disabled={busy}>
            {busy ? "Creating Scene..." : "Create Scene"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function MovieExportDialog({ close, children }: { close: () => void; children: React.ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog ref={dialog} className="movie-export-dialog" onClose={close} aria-label="Export movie">
      <div className="modal-head">
        <h2>Export movie</h2>
        <button type="button" onClick={() => dialog.current?.close()} aria-label="Close">✕</button>
      </div>
      {children}
    </dialog>
  );
}

function AddDialogueModal({
  scene,
  studio,
  close,
  added,
}: {
  scene: Scene;
  studio: Studio;
  close: () => void;
  added: (lineId: string) => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const sceneChars = useMemo(() => {
    const parsed = parseSceneCharacters(scene.characters);
    if (parsed.length > 0) return parsed;
    return castOptions(studio, scene.movie);
  }, [scene.characters, scene.movie, studio]);

  const [voice, setVoice] = useState(sceneChars[0] ?? "Mara");
  const [speaker, setSpeaker] = useState(voiceLabel(studio, sceneChars[0] ?? "Mara"));
  const [text, setText] = useState("");
  const [emotion, setEmotion] = useState("neutral");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const handleVoiceChange = (v: string) => {
    setVoice(v);
    setSpeaker(voiceLabel(studio, v));
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!text.trim()) {
      setError("Please enter dialogue text.");
      return;
    }
    setBusy(true);
    try {
      const res = await api<{ id: string; saved: boolean }>(`/api/scenes/${scene.id}/lines`, "POST", {
        speaker: speaker.trim() || voiceLabel(studio, voice),
        text: text.trim(),
        voice,
        emotion,
        line_type: "dialogue",
      });
      await added(res.id);
      close();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog ref={dialog} onCancel={close} className="modal-scene-dialog">
      <form onSubmit={submit}>
        <div className="modal-head">
          <h3>＋ Add Dialogue Line</h3>
          <button type="button" onClick={close} aria-label="Close">×</button>
        </div>
        <label>
          Character / Speaker
          <select value={voice} onChange={(e) => handleVoiceChange(e.target.value)}>
            {sceneChars.map((v) => (
              <option key={v} value={v}>
                {voiceLabel(studio, v)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Dialogue text
          <textarea
            autoFocus
            required
            rows={4}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Enter spoken dialogue for this shot..."
          />
        </label>
        <label>
          Initial Emotion Delivery
          <select value={emotion} onChange={(e) => setEmotion(e.target.value)}>
            <option value="neutral">Neutral / Balanced</option>
            <option value="panic">Panicked / Urgent</option>
            <option value="fear">Fearful / Alarmed</option>
            <option value="angry">Angry / Confrontational</option>
            <option value="calm">Calm / Controlled</option>
            <option value="gentle">Gentle / Soft-spoken</option>
            <option value="sad">Sad / Melancholy</option>
            <option value="happy">Happy / Triumphant</option>
            <option value="playful">Playful / Teasing</option>
            <option value="bored">Bored / Indifferent</option>
          </select>
        </label>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" onClick={close}>Cancel</button>
          <button type="submit" className="primary" disabled={busy}>
            {busy ? "Adding Line..." : "Add Dialogue Line"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function AddMusicModal({
  scene,
  studio,
  close,
  added,
}: {
  scene: Scene;
  studio: Studio;
  close: () => void;
  added: (lineId: string) => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const musicTracks = studio.music ?? [];
  const [selectedTrack, setSelectedTrack] = useState(musicTracks[0]?.id ?? "strings_swell");
  const currentPreset = musicTracks.find((m) => m.id === selectedTrack) ?? musicTracks[0];
  const [customNote, setCustomNote] = useState(currentPreset?.name ?? "Music Interlude");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [previewing, setPreviewing] = useState<string | null>(null);

  const handleTrackChange = (tid: string) => {
    setSelectedTrack(tid);
    const p = musicTracks.find((m) => m.id === tid);
    if (p) setCustomNote(p.name);
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await api<{ id: string; saved: boolean }>(`/api/scenes/${scene.id}/lines`, "POST", {
        speaker: "Musical Score",
        text: customNote.trim() || currentPreset?.name || "Music Beat",
        voice: "score",
        line_type: "music",
        music_track: selectedTrack,
        seconds: currentPreset?.duration ?? 4.0,
      });
      await added(res.id);
      close();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog ref={dialog} onCancel={close} className="modal-scene-dialog modal-music-dialog">
      <form onSubmit={submit}>
        <div className="modal-head">
          <h3>🎵 Add Musical Score Interlude</h3>
          <button type="button" onClick={close} aria-label="Close">×</button>
        </div>
        <p className="hint">
          Insert a cinematic musical score cue between dialogues to punctuate dramatic narrative beats.
        </p>
        <div className="music-preset-grid">
          {musicTracks.map((m) => {
            const isSelected = selectedTrack === m.id;
            return (
              <div
                key={m.id}
                className={"music-preset-card " + (isSelected ? "selected" : "")}
                onClick={() => handleTrackChange(m.id)}
              >
                <div className="music-card-header">
                  <span className="music-card-icon">{m.icon}</span>
                  <div className="music-card-info">
                    <strong>{m.name}</strong>
                    <small>{m.category} · ~{m.duration.toFixed(1)}s</small>
                  </div>
                  <button
                    type="button"
                    className="music-card-preview-btn"
                    title="Audition score cue"
                    onClick={(e) => {
                      e.stopPropagation();
                      const audio = new Audio(mediaUrl(`/api/music/${m.id}/audio`));
                      audio.play();
                      setPreviewing(m.id);
                      audio.onended = () => setPreviewing(null);
                    }}
                  >
                    {previewing === m.id ? "⏸ Playing" : "▶ Preview"}
                  </button>
                </div>
                <p className="music-card-desc">{m.description}</p>
              </div>
            );
          })}
        </div>
        <label>
          Score Cue Label / Dramatic Note
          <input
            value={customNote}
            onChange={(e) => setCustomNote(e.target.value)}
            placeholder="e.g. Ominous orchestral build-up before the reveal"
          />
        </label>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" onClick={close}>Cancel</button>
          <button type="submit" className="primary" disabled={busy}>
            {busy ? "Inserting..." : "Insert Score Cue"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function MusicBeatEditor({
  line,
  studio,
}: {
  line: Line;
  studio: Studio;
}) {
  const currentPreset = studio.music?.find((m) => m.id === line.music_track) ?? {
    id: line.music_track ?? "strings_swell",
    name: line.text || "Score Interlude",
    category: "Score",
    description: "Cinematic score cue",
    icon: "🎵",
    duration: line.seconds ?? 4.0,
  };

  return (
    <section className="editor music-beat-editor">
      <div className="editor-head">
        <div>
          <span className="music-editor-badge">🎵 MUSICAL SCORE INTERLUDE</span>
          <h2>{line.text || currentPreset.name}</h2>
          <p className="editor-sub">
            Cue ID: {line.shot} · Category: {currentPreset.category} · Duration: ~{currentPreset.duration.toFixed(1)}s
          </p>
        </div>
      </div>

      <div className="music-editor-card">
        <div className="music-editor-icon-box">
          <span className="big-music-icon">{currentPreset.icon}</span>
        </div>
        <div className="music-editor-details">
          <h3>{currentPreset.name}</h3>
          <p>{currentPreset.description}</p>
          <div className="music-audio-box">
            <audio controls src={mediaUrl(`/api/music/${line.music_track}/audio`)} />
          </div>
        </div>
      </div>

      <div className="music-editor-guidelines">
        <h4>Director's Score Mixing</h4>
        <p>
          Musical score interludes are seamlessly sequenced into the <strong>Full Scene Master Mix</strong>.
          When you click <em>⚡ Mix Scene Master</em>, this musical cue will be mixed with full acoustic fidelity
          and balanced with continuous ambient atmosphere.
        </p>
      </div>
    </section>
  );
}

function SceneMasterAudioBar({
  scene,
  lines,
  studio,
  report,
  readOnly = false,
  openMovieExport,
}: {
  scene: Scene;
  lines: Line[];
  studio: Studio;
  report: (s: string) => void;
  readOnly?: boolean;
  openMovieExport?: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(Date.now());
  const [renderedDuration, setRenderedDuration] = useState<number | null>(null);

  const dialogueLines = lines.filter((l) => l.line_type !== "music");
  const musicLines = lines.filter((l) => l.line_type === "music");
  const approvedTakes = dialogueLines.filter((l) => l.approved).length;

  const handleMix = async () => {
    setBusy(true);
    try {
      const res = await api<{ composite: string; duration: number }>(
        `/api/scenes/${scene.id}/master-composite`,
        "POST"
      );
      setRenderedDuration(res.duration);
      setVersion(Date.now());
      report(`Full scene master audio rendered successfully (${res.duration.toFixed(1)}s)!`);
    } catch (err) {
      report((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // Ambience info
  let ambName = "Default Ambience";
  let ambIcon = "🎵";
  if (scene.ambience) {
    try {
      const parsed = typeof scene.ambience === "string" ? JSON.parse(scene.ambience) : scene.ambience;
      const found = studio.soundscapes?.find((s) => s.id === parsed.type || s.id === parsed.preset);
      if (found) {
        ambName = found.name;
        ambIcon = found.icon;
      }
    } catch {
      ambName = scene.ambience;
    }
  }

  return (
    <div className="scene-master-bar">
      <div className="master-bar-top">
        <div className="master-title-row">
          <span className="master-clapper">🎬</span>
          <strong>Full Scene Master Track</strong>
          <span className="master-status-pill">Continuous Master Mix</span>
        </div>
        <div className="master-bar-actions">
          <button
            type="button"
            className="master-render-btn primary"
            disabled={readOnly || busy || lines.length === 0}
            onClick={handleMix}
          >
            {readOnly ? "Viewer access · Existing mix" : busy ? "Mixing Scene..." : "⚡ Mix Scene Master"}
          </button>
          <a
            href={mediaUrl(`/api/scenes/${scene.id}/master-audio?download=1`)}
            download={`${scene.title.replace(/\s+/g, "_")}_master.wav`}
            className="master-download-btn"
            title="Download master WAV"
          >
            📥 WAV
          </a>
          <a
            href={mediaUrl(`/api/scenes/${scene.id}/master-audio?format=mp3`)}
            download={`${scene.title.replace(/\s+/g, "_")}_master.mp3`}
            className="master-download-btn"
            title="Download master MP3"
          >
            📥 MP3
          </a>
          {openMovieExport && (
            <button type="button" className="master-download-btn export-movie-btn" onClick={openMovieExport}
              title="Export every scene of this movie: full track, each scene, every line, cue sheet">
              🎬 Export whole movie
            </button>
          )}
        </div>
      </div>

      <div className="master-bar-bottom">
        <div className="master-stats-row">
          <span className="stat-pill">🎙️ {dialogueLines.length} Dialogue ({approvedTakes} approved)</span>
          <span className="stat-pill">🎵 {musicLines.length} Score {musicLines.length === 1 ? "Beat" : "Beats"}</span>
          <span className="stat-pill">{ambIcon} Ambience: {ambName}</span>
          {renderedDuration && (
            <span className="stat-pill duration-pill">⏱️ {renderedDuration.toFixed(1)}s Master</span>
          )}
        </div>
        <div className="master-bar-player">
          <audio
            key={version}
            controls
            src={mediaUrl(`/api/scenes/${scene.id}/master-audio?t=${version}`)}
            preload="metadata"
            onLoadedMetadata={(e) => {
              const d = (e.target as HTMLAudioElement).duration;
              if (d && !isNaN(d) && isFinite(d) && d > 0) {
                setRenderedDuration(d);
              }
            }}
          />
        </div>
      </div>
    </div>
  );
}

function StudioApp({ user, signOut }: { user: AuthUser; signOut: () => Promise<void> }) {
  const [library, setLibrary] = useState(location.hash === "#characters");
  const [soundLibrary, setSoundLibrary] = useState(location.hash === "#sounds");
  // Export lives inside the workflow: "#export" (old links) opens the movie export dialog.
  const [movieExport, setMovieExport] = useState(location.hash === "#export");
  useEffect(() => {
    const navigate = () => {
      setLibrary(location.hash === "#characters");
      setSoundLibrary(location.hash === "#sounds");
      if (location.hash === "#export") setMovieExport(true);
    };
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  const [studio, setStudio] = useState<Studio | null>(null),
    [activeProjectId, setActiveProjectId] = useState<string>(""),
    [sceneID, setScene] = useState("S01"),
    [lineID, setLine] = useState(""),
    [form, setForm] = useState(false),
    [projectModal, setProjectModal] = useState(false),
    [collaborationModal, setCollaborationModal] = useState(false),
    [addLineModal, setAddLineModal] = useState(false),
    [addMusicModal, setAddMusicModal] = useState(false),
    [message, report] = useState(""),
    [drafts, setDrafts] = useState<Record<string, Draft>>({});

  const moveLine = async (lineId: string, direction: "up" | "down") => {
    try {
      await api(`/api/lines/${lineId}/move`, "PUT", { direction });
      await refresh();
    } catch (err) {
      report((err as Error).message);
    }
  };

  const deleteLine = async (lineId: string) => {
    try {
      await api(`/api/lines/${lineId}`, "DELETE");
      await refresh();
      if (lineID === lineId) {
        setLine("");
      }
      report("Line removed from sequence.");
    } catch (err) {
      report((err as Error).message);
    }
  };
  const serial = useRef(0);
  const [libraryAvailable, setLibraryAvailable] = useState(true);
  async function refresh(context?: string) {
    if (context !== undefined) setProjectContext(context);
    const id = ++serial.current;
    const next = await api<Studio>("/api/studio");
    if (id === serial.current) {
      const available = Array.isArray(next.versions);
      setLibraryAvailable(available);
      const projects = Array.isArray(next.projects) ? next.projects : [];
      setStudio(available ? { ...next, projects } : {
        ...next,
        projects,
        versions: [],
        scenes: next.scenes.map((s) => ({ ...s, movie: "The Boy Who Cried Wolf" })),
      });
    }
  }
  useEffect(() => {
    refresh().catch((e) => report(e.message));
  }, []);
  const pending =
    studio?.reviews.some((r) => ["pending", "running"].includes(r.status)) ||
    studio?.jobs.some((j) => j.state === "running" || j.state === "queued") ||
    studio?.sound_jobs?.some((j) => j.state === "running" || j.state === "queued");
  useEffect(() => {
    if (!pending) return;
    const interval = setInterval(
      () => refresh().catch((e) => report(e.message)),
      1300,
    );
    return () => clearInterval(interval);
  }, [pending]);
  useEffect(() => {
    if (message && studio) {
      const timer = setTimeout(() => report(""), 8000);
      return () => clearTimeout(timer);
    }
  }, [message, !!studio]);
  useEffect(() => {
    const singlePlayer = (e: Event) => {
      document.querySelectorAll("audio").forEach((a) => {
        if (a !== e.target) a.pause();
      });
    };
    document.addEventListener("play", singlePlayer, true);
    return () => document.removeEventListener("play", singlePlayer, true);
  }, []);
  if (!studio)
    return (
      <main className="loading">
        {message || "Opening Voice Studio…"}{" "}
        {message && (
          <button onClick={() => refresh().catch((e) => report(e.message))}>
            Retry
          </button>
        )}
      </main>
    );

  const projects = studio.projects ?? [];
  const currentActiveId = activeProjectId || (projects[0]?.id ?? "all");
  const activeProject = projects.find((p) => p.id === currentActiveId);
  const projectScenes = currentActiveId === "all"
    ? studio.scenes
    : studio.scenes.filter(
        (s) =>
          (s.project && s.project === currentActiveId) ||
          s.movie.toLowerCase() === (activeProject?.title ?? "").toLowerCase(),
      );
  const scene = projectScenes.find((s) => s.id === sceneID) ?? projectScenes[0];
  const lines = scene ? studio.lines.filter((l) => l.scene === scene.id) : [];
  const line = lines.find((l) => l.id === lineID) ?? lines[0];
  const dialogueLines = lines.filter((l) => l.line_type !== "music");
  const approvals = dialogueLines.filter((l) => l.approved).length;
  const canEdit = (activeProject?.role ?? "owner") !== "viewer";
  const ownsActiveProject = (activeProject?.role ?? "owner") === "owner";

  return (
    <div className="shell">
      <aside>
        <div className="brand">
          <BrandMark />
          Voice Studio
        </div>
        <div className="project">
          <div className="project-top">
            <small>PROJECT</small>
            {ownsActiveProject && <button
              type="button"
              className="project-new-btn"
              title="Create new movie or project"
              aria-label="Create new movie or project"
              onClick={() => setProjectModal(true)}
            >
              ＋ New
            </button>}
          </div>
          <div className="project-selector-row">
            <select
              className="project-select"
              aria-label="Select project"
              value={currentActiveId}
              onChange={async (e) => {
                const val = e.target.value;
                if (val === "__new__") {
                  setProjectModal(true);
                } else {
                  const p = projects.find((x) => x.id === val);
                  if (!p) return;
                  setActiveProjectId(val);
                  setScene("");
                  setLine("");
                  await refresh(p.context ?? "");
                }
              }}
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.shared ? `↗ ${p.title} · ${p.owner_name}` : p.title}
                </option>
              ))}
              {ownsActiveProject && <option value="__new__">＋ Create new project…</option>}
            </select>
          </div>
          {activeProject && (
            <div className="project-meta-row">
              <span className="project-kind-badge">{activeProject.kind || "film"}</span>
              <span className="project-scene-count">
                {projectScenes.length}{" "}
                {projectScenes.length === 1 ? "scene" : "scenes"}
              </span>
              <button className="project-share-btn" type="button" onClick={() => setCollaborationModal(true)}>
                {activeProject.shared ? `${activeProject.role} · Shared` : "Collaborate"}
              </button>
            </div>
          )}
        </div>
        <a
          className={"library-link" + (library ? " current" : "")}
          href="#characters"
          aria-current={library ? "page" : undefined}
        >
          Character voices
        </a>
        <a
          className={"library-link" + (soundLibrary ? " current" : "")}
          href="#sounds"
          aria-current={soundLibrary ? "page" : undefined}
        >
          Sound library
        </a>
        <div className="nav-label">
          <span>Scenes</span>
          {canEdit && <button
            title="Add a scene"
            aria-label="Add a scene"
            onClick={() => setForm(true)}
          >
            ＋
          </button>}
        </div>
        <nav>
          {projectScenes.map((s, i) => (
            <button
              aria-current={!library && !soundLibrary && s.id === scene?.id ? "page" : undefined}
              className={!library && !soundLibrary && s.id === scene?.id ? "nav-sel" : ""}
              key={s.id}
              onClick={() => {
                location.hash = "studio";
                setScene(s.id);
                setLine("");
              }}
            >
              <em>{String(i + 1).padStart(2, "0")}</em>
              <span>
                {s.title}
                {(currentActiveId === "all" ||
                  s.movie !== (activeProject?.title ?? scene?.movie)) && (
                  <small className="nav-movie">{s.movie}</small>
                )}
              </span>
            </button>
          ))}
          {projectScenes.length === 0 && (
            <div className="empty-project-scenes">
              <p>No scenes in this project yet.</p>
              {canEdit && <button type="button" onClick={() => setForm(true)}>
                ＋ Add scene
              </button>}
            </div>
          )}
        </nav>
      </aside>
      <main>
        <header>
          <span>
            {activeProject ? (
              <>
                <strong>{activeProject.title}</strong> <i>/</i>{" "}
              </>
            ) : null}
            {library ? "Character voices" : soundLibrary ? "Sound library" : scene ? scene.title : "Scene direction"}
          </span>
          <div className="header-actions">
            {activeProject && projectScenes.length > 0 && (
              <button className="export-movie-btn" onClick={() => setMovieExport(true)}
                title="Export every scene of this movie">
                🎬 Export movie
              </button>
            )}
            {canEdit && <button onClick={() => setForm(true)}>＋ Add scene</button>}
            <details className="account-menu">
              <summary aria-label="Account menu">
                <span>{user.display_name[0].toUpperCase()}</span>
                {user.display_name}
              </summary>
              <div>
                <b>{user.display_name}</b>
                <small>{user.email}</small>
                <button onClick={() => void signOut()}>Sign out</button>
              </div>
            </details>
          </div>
        </header>
        {activeProject?.role === "viewer" && (
          <div className="access-banner">Viewer access · You can inspect and play this project, but only its owner and editors can save changes.</div>
        )}
        {library && !libraryAvailable && (
          <div className="workspace">
            <h1>Character voices</h1>
            <p>Restart Voice Studio with the updated launcher to open the character library.</p>
          </div>
        )}
        {library ? (
          libraryAvailable && (activeProject?.shared ? <div className="workspace"><h1>Character voices</h1><p>Reusable character libraries are managed by the project owner. Return to the shared scene to audition its cast.</p></div> : <Characters studio={studio} refresh={refresh} report={report} />)
        ) : soundLibrary ? (
          <SoundLibrary
            studio={studio}
            refresh={refresh}
            report={report}
            activeProjectId={currentActiveId}
            readOnly={!canEdit}
            canManageLibrary={ownsActiveProject}
          />
        ) : !scene ? (
          <div className="workspace empty-workspace">
            <div className="empty-project-card">
              <span className="project-kind-badge">{activeProject?.kind || "PROJECT"}</span>
              <h2>{activeProject?.title ?? "No Project Selected"}</h2>
              {activeProject?.description && (
                <p className="project-description-text">{activeProject.description}</p>
              )}
              <p className="empty-hint">
                There are no scenes in this project yet. Add dialogue lines to start auditioning and directing performances.
              </p>
              {canEdit && <button className="primary" onClick={() => setForm(true)}>
                ＋ Add first scene
              </button>}
            </div>
          </div>
        ) : (
          <div className="workspace">
            <div className="scene-meta">
              <span>{activeProject?.title ?? scene.movie}</span>
              <span> / </span>
              <span>SCENE {String(projectScenes.indexOf(scene) >= 0 ? projectScenes.indexOf(scene) + 1 : studio.scenes.indexOf(scene) + 1).padStart(2, "0")}</span>
              <span> / </span>
              <span>📍 {scene.setting || "Interior"}</span>
            </div>
            <div className="scene-title">
              <div>
                <h1>{scene.title}</h1>
                <div className="scene-cast-pills">
                  <span className="scene-cast-label">👥 Cast in Scene:</span>
                  {(() => {
                    const sceneChars = parseSceneCharacters(scene.characters);
                    return sceneChars.length > 0 ? (
                      sceneChars.map((c) => (
                        <span key={c} className="scene-cast-pill">
                          {voiceLabel(studio, c)}
                        </span>
                      ))
                    ) : (
                      <span className="scene-cast-pill">All Project Cast</span>
                    );
                  })()}
                </div>
              </div>
              <div className="scene-stats">
                <span className="approval-badge">
                  {approvals} of {dialogueLines.length} approved
                </span>
              </div>
            </div>

            <SceneMasterAudioBar
              scene={scene}
              lines={lines}
              studio={studio}
              report={report}
              readOnly={!canEdit}
              openMovieExport={() => setMovieExport(true)}
            />

            <div className="panels">
              <section className="script">
                <div className="script-header">
                  <h3>
                    Sequence <span>{lines.length}</span>
                  </h3>
                  <div className="script-header-actions">
                    {canEdit && <button
                      type="button"
                      className="add-cue-btn dialogue-btn"
                      title="Add dialogue line"
                      onClick={() => setAddLineModal(true)}
                    >
                      ＋ Dialogue
                    </button>}
                    {canEdit && <button
                      type="button"
                      className="add-cue-btn music-btn"
                      title="Add musical score interlude"
                      onClick={() => setAddMusicModal(true)}
                    >
                      🎵 Music Beat
                    </button>}
                  </div>
                </div>
                <div className="script-rows">
                  {lines.map((l, i) => {
                    const isSelected = line?.id === l.id;
                    const isMusic = l.line_type === "music";
                    return (
                      <div
                        key={l.id}
                        className={
                          "sequence-row " +
                          (isMusic ? "music-row " : "dialogue-row ") +
                          (isSelected ? "selected " : "")
                        }
                      >
                        <button
                          type="button"
                          aria-pressed={isSelected}
                          className="sequence-row-content"
                          onClick={() => setLine(l.id)}
                        >
                          <small>{String(i + 1).padStart(2, "0")}</small>
                          <span className="sequence-row-body">
                            {isMusic ? (
                              <>
                                <div className="music-line-head">
                                  <strong className="music-label">🎵 Score: {l.text}</strong>
                                </div>
                                <span className="music-sub">
                                  {studio.music?.find((m) => m.id === l.music_track)?.category ?? "Music Interlude"} · ~{(studio.music?.find((m) => m.id === l.music_track)?.duration ?? 4.0).toFixed(1)}s
                                </span>
                              </>
                            ) : (
                              <>
                                <div className="speaker-line">
                                  <strong>{l.speaker}</strong>
                                  {l.approved && <b aria-label="Approved" className="approved-check">✓</b>}
                                </div>
                                <span className="dialogue-text">{l.text}</span>
                                {l.emotion && l.emotion !== "neutral" && (
                                  <span className="dialogue-emotion-tag">{l.emotion}</span>
                                )}
                              </>
                            )}
                          </span>
                        </button>
                        {canEdit && <div className="sequence-row-actions">
                          <button
                            type="button"
                            className="seq-action-btn"
                            title="Move Up"
                            disabled={i === 0}
                            onClick={async (e) => {
                              e.stopPropagation();
                              await moveLine(l.id, "up");
                            }}
                          >
                            ▲
                          </button>
                          <button
                            type="button"
                            className="seq-action-btn"
                            title="Move Down"
                            disabled={i === lines.length - 1}
                            onClick={async (e) => {
                              e.stopPropagation();
                              await moveLine(l.id, "down");
                            }}
                          >
                            ▼
                          </button>
                          <button
                            type="button"
                            className="seq-action-btn seq-delete-btn"
                            title="Delete"
                            onClick={async (e) => {
                              e.stopPropagation();
                              if (confirm(`Delete ${isMusic ? "this musical score cue" : "this dialogue line"}?`)) {
                                await deleteLine(l.id);
                              }
                            }}
                          >
                            🗑️
                          </button>
                        </div>}
                      </div>
                    );
                  })}
                  {lines.length === 0 && (
                    <div className="empty-sequence">
                      <p>No dialogue lines or score cues in this scene yet.</p>
                      {canEdit && <div className="empty-seq-actions">
                        <button
                          type="button"
                          className="dialogue-btn"
                          onClick={() => setAddLineModal(true)}
                        >
                          ＋ Add First Dialogue
                        </button>
                        <button
                          type="button"
                          className="music-btn"
                          onClick={() => setAddMusicModal(true)}
                        >
                          🎵 Add Music Beat
                        </button>
                      </div>}
                    </div>
                  )}
                </div>
              </section>
              {line && line.line_type === "music" ? (
                <MusicBeatEditor
                  key={line.id}
                  line={line}
                  studio={studio}
                />
              ) : line ? (
                <Editor
                  key={line.id}
                  line={line}
                  studio={studio}
                  refresh={refresh}
                  report={report}
                  drafts={drafts}
                  setDrafts={setDrafts}
                  readOnly={!canEdit}
                />
              ) : null}
            </div>
          </div>
        )}
      </main>
      {form && (
        <SceneForm
          studio={studio}
          initialProjectId={activeProject?.id ?? (scene?.project ?? "")}
          close={() => setForm(false)}
          openNewProject={() => setProjectModal(true)}
          lockProject={Boolean(activeProject?.shared)}
          created={async (id, pid) => {
            await refresh();
            if (pid) setActiveProjectId(pid);
            location.hash = "studio";
            setScene(id);
            setLine("");
          }}
        />
      )}
      {movieExport && activeProject && (
        <MovieExportDialog
          close={() => {
            setMovieExport(false);
            if (location.hash === "#export") history.replaceState(null, "", "#studio");
          }}
        >
          <ExportStudio
            key={activeProject.id}
            studio={studio}
            projectId={activeProject.id}
            projectTitle={activeProject.title}
            scenes={projectScenes}
            refresh={refresh}
            report={report}
            readOnly={!canEdit}
            embedded
          />
        </MovieExportDialog>
      )}
      {addLineModal && scene && (
        <AddDialogueModal
          scene={scene}
          studio={studio}
          close={() => setAddLineModal(false)}
          added={async (newLineId) => {
            await refresh();
            setLine(newLineId);
          }}
        />
      )}
      {addMusicModal && scene && (
        <AddMusicModal
          scene={scene}
          studio={studio}
          close={() => setAddMusicModal(false)}
          added={async (newLineId) => {
            await refresh();
            setLine(newLineId);
          }}
        />
      )}
      {projectModal && (
        <ProjectForm
          close={() => setProjectModal(false)}
          created={async (proj) => {
            await refresh();
            setActiveProjectId(proj.id);
            report(`Project "${proj.title}" created.`);
          }}
        />
      )}
      {collaborationModal && activeProject && (
        <Collaborators
          project={activeProject}
          close={() => setCollaborationModal(false)}
          report={report}
        />
      )}
      {message && (
        <div className="toast" role="status">
          {message}
          <button onClick={() => report("")} aria-label="Dismiss">
            ×
          </button>
        </div>
      )}
    </div>
  );
}

function Root() {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    onUnauthorized(() => { setCsrf(null); setProjectContext(""); setSession({ user: null, csrf: null }); });
    api<AuthSession>("/api/auth/session").then((value) => {
      setCsrf(value.csrf); setSession(value);
    }).catch(() => setSession({ user: null, csrf: null })).finally(() => setLoading(false));
  }, []);
  if (loading) return <main className="boot"><BrandMark /><span>Opening your studio…</span></main>;
  if (!session?.user) return <Auth ready={(value) => { setProjectContext(""); setCsrf(value.csrf); setSession(value); }} />;
  return <StudioApp user={session.user} signOut={async () => {
    try { await api("/api/auth/logout", "POST"); } finally {
      setProjectContext(""); setCsrf(null); setSession({ user: null, csrf: null });
    }
  }} />;
}

createRoot(document.getElementById("root")!).render(<Root />);
