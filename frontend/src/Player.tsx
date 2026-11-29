import React, { useEffect, useRef, useState } from "react";
import {
  api,
  mediaUrl,
  type EmotionSpan,
  type FoleyCue,
  type Line,
  type Scene,
  type Studio,
  type Take,
} from "./model";

const EMOTION_COLORS: Record<string, string> = {
  panic: "#ff5252",
  fear: "#b388ff",
  angry: "#ff7043",
  calm: "#4dd0e1",
  gentle: "#81c784",
  happy: "#ffd54f",
  playful: "#ff80ab",
  sad: "#90a4ae",
  bored: "#a1887f",
  neutral: "#a8c7b8",
};

export type WordTiming = { word: string; start: number; end: number };
export type PinFocus = {
  start: number;
  end: number;
  phrase: string;
  note: string;
  /** The take this interval was measured on. */
  take: string;
  nonce: number;
};

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

export function Player({
  take,
  voice,
  studio,
  line,
  scene,
  refresh,
  apply,
  report,
  words = [],
  focus = null,
  readOnly = false,
  initialMix = "composite",
}: {
  take: Take;
  voice: string;
  studio: Studio;
  line?: Line;
  scene?: Scene;
  refresh: () => Promise<void>;
  apply: (note: string) => void;
  report: (message: string) => void;
  /** Word timestamps from the AI review, on the dialogue-take timeline. */
  words?: WordTiming[];
  /** An interval pushed from an AI finding to load into the pinpoint panel. */
  focus?: PinFocus | null;
  readOnly?: boolean;
  /** Character auditions start on the clean dialogue track. */
  initialMix?: "composite" | "solo";
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const details = useRef<HTMLDetailsElement>(null);
  const [progress, setProgress] = useState(0);
  const [peaks, setPeaks] = useState<number[]>([]);
  const audio = useRef<HTMLAudioElement>(null);

  // Playback mode: "composite" (Master mix: Dialogue + Ambience + Foley) or "solo" (Dialogue only)
  const [mixMode, setMixMode] = useState<"composite" | "solo">(initialMix);
  const [renderingComposite, setRenderingComposite] = useState(false);
  const [compositeKey, setCompositeKey] = useState(Date.now());

  const [start, setStart] = useState(0),
    [end, setEnd] = useState(take.duration);
  const [phrase, setPhrase] = useState(""),
    [note, setNote] = useState(""),
    [saving, setSaving] = useState(false);
  // stopAt is stored on the take timeline so a mode switch cannot shift it.
  const stopAt = useRef<number | null>(null);
  const drag = useRef<{ from: number; x: number; moved: boolean } | null>(null);
  const [selecting, setSelecting] = useState(false);
  const duration = Math.max(0.01, take.duration);

  // The master mix plays a lead-in of ambience before the dialogue starts, so
  // its clock is offset from the dialogue take. Every marker, replay, seek and
  // progress value is stored and validated on the take timeline; this offset
  // converts to and from whatever the <audio> element is currently playing.
  const lead = mixMode === "composite" ? (studio.composite_lead_in ?? 0.35) : 0;
  const toTake = (playerTime: number) => clamp(playerTime - lead, 0, duration);
  const toPlayer = (takeTime: number) => takeTime + lead;
  const nowOnTake = () => toTake(audio.current?.currentTime ?? 0);
  const takeMarkers = studio.markers.filter((m) => m.take === take.id);
  const heard = words
    .filter((w) => w.end > start && w.start < end)
    .map((w) => w.word.trim())
    .join(" ");

  // Parse multi-emotion arc and foley cues
  const emotionSpans: EmotionSpan[] = React.useMemo(() => {
    if (!line?.emotion_arc) return [];
    try {
      const parsed = JSON.parse(line.emotion_arc);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }, [line?.emotion_arc]);

  const foleyCues: FoleyCue[] = React.useMemo(() => {
    if (!line?.foley) return [];
    try {
      const parsed = JSON.parse(line.foley);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }, [line?.foley]);

  const activeAmbience = React.useMemo(() => {
    const raw = line?.ambience || scene?.ambience;
    if (!raw) return null;
    try {
      const parsed = typeof raw === "string" ? JSON.parse(raw) : raw;
      return parsed && typeof parsed === "object" ? parsed : null;
    } catch {
      return null;
    }
  }, [line?.ambience, scene?.ambience]);

  const soloUrl = mediaUrl(`/api/takes/${take.id}/audio`);
  const compUrl = mediaUrl(`/api/takes/${take.id}/composite-audio?t=${compositeKey}`);
  const activeUrl = mixMode === "composite" ? compUrl : soloUrl;

  const seek = (takeTime: number) => {
    if (audio.current) audio.current.currentTime = toPlayer(clamp(takeTime, 0, duration));
  };

  const replay = (a: number, b: number) => {
    const el = audio.current;
    if (!el) return;
    stopAt.current = clamp(b, 0, duration);
    el.currentTime = toPlayer(clamp(a, 0, duration));
    el.play().catch(() => report("Playback unavailable."));
  };

  // timeupdate fires only ~4 times a second; poll every frame while a replay
  // is armed so the interval stops on its end mark instead of overshooting.
  useEffect(() => {
    let frame = 0;
    const tick = () => {
      const el = audio.current;
      if (el && stopAt.current !== null && !el.paused) {
        if (toTake(el.currentTime) >= stopAt.current) {
          el.pause();
          stopAt.current = null;
        }
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  });

  const markStart = () => {
    const t = nowOnTake();
    setStart(t);
    if (t >= end) setEnd(duration);
  };
  const markEnd = () => {
    const t = nowOnTake();
    if (t <= start) {
      report("Move the playhead after the start mark, then mark the end.");
      return;
    }
    setEnd(t);
  };

  // An AI finding was sent here: load its interval and words, then play it.
  useEffect(() => {
    if (!focus) return;
    setStart(clamp(focus.start, 0, duration));
    setEnd(clamp(focus.end, 0, duration));
    setPhrase(focus.phrase);
    setNote(focus.note);
    if (details.current) details.current.open = true;
    details.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    replay(focus.start, focus.end);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus?.nonce]);

  const removeMarker = async (id: number) => {
    try {
      await api(`/api/takes/${take.id}/markers/${id}`, "DELETE");
      await refresh();
    } catch (e) {
      report((e as Error).message);
    }
  };

  const ratioAt = (clientX: number) => {
    const r = canvas.current?.getBoundingClientRect();
    return r && r.width > 0 ? clamp((clientX - r.left) / r.width, 0, 1) : 0;
  };

  const mark = async () => {
    setSaving(true);
    try {
      await api("/api/takes/" + take.id + "/markers", "POST", {
        start,
        end,
        phrase,
        note,
      });
      await refresh();
      setNote("");
      setPhrase("");
      report("Issue pinned to " + start.toFixed(2) + "–" + end.toFixed(2) + " s of this take.");
    } catch (e) {
      report((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const triggerCompositeRender = async () => {
    if (!line) return;
    setRenderingComposite(true);
    try {
      await api(`/api/lines/${line.id}/composite?take=${take.id}`, "POST");
      setCompositeKey(Date.now());
      report("Master scene composite mixed successfully.");
      await refresh();
    } catch (e) {
      report((e as Error).message);
    } finally {
      setRenderingComposite(false);
    }
  };

  // Decode waveform peaks
  useEffect(() => {
    const abort = new AbortController();
    const ctx = new AudioContext();
    setPeaks([]);
    setProgress(0);
    fetch(soloUrl, { signal: abort.signal })
      .then((r) => r.arrayBuffer())
      .then((b) => ctx.decodeAudioData(b))
      .then((buf) => {
        if (abort.signal.aborted) return;
        const raw = buf.getChannelData(0),
          n = 116,
          result: number[] = [];
        for (let i = 0; i < n; i++) {
          let peak = 0;
          for (
            let j = Math.floor((i * raw.length) / n);
            j < ((i + 1) * raw.length) / n;
            j += 3
          )
            peak = Math.max(peak, Math.abs(raw[j]));
          result.push(peak);
        }
        setPeaks(result);
      })
      .catch(() => {})
      .finally(() => {
        if (ctx.state !== "closed") void ctx.close();
      });
    return () => {
      abort.abort();
    };
  }, [soloUrl]);

  // Draw waveform with playhead
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const g = c.getContext("2d");
    if (!g) return;
    g.clearRect(0, 0, c.width, c.height);

    const max = Math.max(0.01, ...peaks),
      gap = c.width / Math.max(1, peaks.length);

    const x = (t: number) => (clamp(t, 0, duration) / duration) * c.width;

    // Saved issues for this take (amber) under the bars.
    takeMarkers.forEach((m) => {
      g.fillStyle = "rgba(255, 179, 0, 0.22)";
      g.fillRect(x(m.start), 0, Math.max(2, x(m.end) - x(m.start)), c.height);
    });
    // Current pinpoint selection (white) when it is narrower than the take.
    const hasSelection = end > start && (start > 0.001 || end < duration - 0.001);
    if (hasSelection) {
      g.fillStyle = "rgba(255, 255, 255, 0.16)";
      g.fillRect(x(start), 0, Math.max(2, x(end) - x(start)), c.height);
    }

    peaks.forEach((p, i) => {
      const h = Math.max(2, (p / max) * (c.height - 12));
      const isPlayed = i / peaks.length < progress;
      g.fillStyle = isPlayed ? "#d2ee92" : "#8abfa7";
      g.fillRect(i * gap, (c.height - h) / 2, Math.max(1, gap - 3), h);
    });

    if (hasSelection) {
      g.fillStyle = "#ffffff";
      g.fillRect(x(start) - 1, 0, 2, c.height);
      g.fillRect(x(end) - 1, 0, 2, c.height);
    }
    // Playhead.
    g.fillStyle = "#ffd54f";
    g.fillRect(clamp(progress, 0, 1) * c.width - 1, 0, 2, c.height);

    // Render Foley Cue markers on timeline
    if (take.duration > 0 && foleyCues.length > 0) {
      foleyCues.forEach((cue) => {
        let cueRatio = 0.5;
        if (cue.position === "start") cueRatio = 0.05;
        else if (cue.position === "end") cueRatio = 0.95;
        else cueRatio = Math.min(0.95, Math.max(0.05, cue.offset / take.duration));

        const cueX = cueRatio * c.width;
        g.fillStyle = "#ffb300";
        g.beginPath();
        g.arc(cueX, 10, 4.5, 0, Math.PI * 2);
        g.fill();
        g.strokeStyle = "#fff";
        g.lineWidth = 1.5;
        g.stroke();
      });
    }
  }, [peaks, progress, foleyCues, take.duration, start, end, takeMarkers.length, studio.markers]);

  return (
    <>
      <div className="player master-player">
        {/* Track Mixer Bar */}
        <div className="player-track-switcher">
          <div className="track-tabs" role="tablist" aria-label="Playback audio track">
            <button
              type="button"
              role="tab"
              aria-selected={mixMode === "composite"}
              className={`track-tab ${mixMode === "composite" ? "active" : ""}`}
              onClick={() => setMixMode("composite")}
              title="Full Master Scene Mix (Dialogue + Ambience + Foley cues)"
            >
              <span className="track-icon">🎬</span>
              <span>Full Scene Mix</span>
              <span className="track-badge">Master</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mixMode === "solo"}
              className={`track-tab ${mixMode === "solo" ? "active" : ""}`}
              onClick={() => setMixMode("solo")}
              title="Clean isolated dialogue voice track only"
            >
              <span className="track-icon">🎙️</span>
              <span>Dialogue Solo</span>
            </button>
          </div>
          <button
            type="button"
            className="render-mix-btn"
            disabled={renderingComposite}
            onClick={triggerCompositeRender}
            title="Re-mix and re-render master audio with latest soundscapes and cues"
          >
            {renderingComposite ? "Mixing…" : "⚡ Re-render Master Mix"}
          </button>
        </div>

        {/* Audio Meta Header */}
        <div className="player-meta">
          <b>
            {voice} <span>/</span>{" "}
            {take.source === "sample" ? "Sample recording" : "Generated take"}
            {take.engine === "openai" && (
              <span className="engine-badge" title="Chatterbox was unavailable; rendered with the OpenAI backup voice">
                OpenAI backup voice
              </span>
            )}
          </b>
          <div className="player-meta-badges">
            <span className="take-emotion-badge">
              {take.emotion} · {take.duration.toFixed(1)} s
            </span>
            {mixMode === "composite" && (
              <span className="mix-active-badge">Master Scene Composite</span>
            )}
          </div>
        </div>

        {/* Acoustic Soundscape & Foley Badges */}
        {(activeAmbience || foleyCues.length > 0) && (
          <div className="soundscape-live-banner">
            {activeAmbience && (
              <span className="ambience-pill" title={`Scene ambience: ${activeAmbience.type}`}>
                <span className="ambience-icon">
                  {studio.soundscapes?.find((s) => s.id === activeAmbience.type)?.icon || "🌊"}
                </span>
                <b>{studio.soundscapes?.find((s) => s.id === activeAmbience.type)?.name || activeAmbience.type}</b>
                <small>{Math.round((activeAmbience.volume ?? 0.25) * 100)}% bed</small>
              </span>
            )}
            {foleyCues.map((cue) => {
              const preset = studio.foley?.find((f) => f.id === cue.sfx);
              return (
                <span key={cue.id} className="foley-cue-pill" title={`${cue.label} at ${cue.position}`}>
                  <span>{preset?.icon || "💥"}</span>
                  <span>{cue.label}</span>
                  <small>
                    {cue.position === "middle" ? `+${cue.offset.toFixed(1)}s` : cue.position}
                  </small>
                </span>
              );
            })}
          </div>
        )}

        {/* Multi-Track Visual Waveform */}
        <div className="waveform-container">
          <canvas
            ref={canvas}
            width="696"
            height="69"
            aria-label="Dialogue waveform. Click to seek, drag to select an interval to pinpoint."
            role="img"
            style={{ touchAction: "none" }}
            onPointerDown={(e) => {
              e.currentTarget.setPointerCapture(e.pointerId);
              drag.current = { from: ratioAt(e.clientX) * duration, x: e.clientX, moved: false };
            }}
            onPointerMove={(e) => {
              const d = drag.current;
              if (!d) return;
              if (!d.moved && Math.abs(e.clientX - d.x) < 4) return;
              d.moved = true;
              setSelecting(true);
              const t = ratioAt(e.clientX) * duration;
              setStart(Math.min(d.from, t));
              setEnd(Math.max(d.from, t));
            }}
            onPointerUp={(e) => {
              const d = drag.current;
              drag.current = null;
              setSelecting(false);
              if (!d) return;
              if (!d.moved) {
                seek(d.from);
                return;
              }
              const t = ratioAt(e.clientX) * duration;
              const a = Math.min(d.from, t), b = Math.max(d.from, t);
              if (b - a < 0.05) return;
              setStart(a);
              setEnd(b);
              if (details.current) details.current.open = true;
              const inside = words
                .filter((w) => w.end > a && w.start < b)
                .map((w) => w.word.trim())
                .join(" ");
              if (inside && !phrase.trim()) setPhrase(inside.slice(0, 250));
            }}
            onPointerCancel={() => {
              drag.current = null;
              setSelecting(false);
            }}
          />
          <div className="waveform-hint">
            {selecting
              ? `Selecting ${start.toFixed(2)}–${end.toFixed(2)} s`
              : "Click to seek · drag to select an interval · times are on the dialogue take"}
          </div>

          {/* Dynamic Emotion Arc Visual Strip */}
          {emotionSpans.length > 0 && (
            <div className="emotion-arc-strip" title="Dynamic emotion delivery across phrases">
              {emotionSpans.map((span, idx) => {
                const color = EMOTION_COLORS[span.emotion] || "#a8c7b8";
                return (
                  <div
                    key={span.id || idx}
                    className="emotion-arc-segment"
                    style={{
                      borderBottom: `3px solid ${color}`,
                      flex: Math.max(1, span.phrase.length),
                    }}
                    title={`"${span.phrase}" (${span.emotion})`}
                  >
                    <span className="arc-segment-dot" style={{ backgroundColor: color }} />
                    <span className="arc-segment-text">{span.phrase}</span>
                    <span className="arc-segment-tag" style={{ color }}>
                      {span.emotion}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* HTML5 Audio Player */}
        <audio
          ref={audio}
          key={activeUrl}
          controls
          preload="metadata"
          src={activeUrl}
          aria-label={`Play ${mixMode === "composite" ? "master composite" : "dialogue take"} by ${voice}`}
          onTimeUpdate={(e) => {
            const t = toTake(e.currentTarget.currentTime);
            setProgress(t / duration);
            // Fallback for when animation frames are throttled (hidden tab).
            if (stopAt.current !== null && t >= stopAt.current) {
              e.currentTarget.pause();
              stopAt.current = null;
            }
          }}
          onSeeked={(e) => setProgress(toTake(e.currentTarget.currentTime) / duration)}
        />

        {/* Master Export Links */}
        <div className="master-downloads-bar">
          <a
            href={mediaUrl(`/api/takes/${take.id}/composite-audio`)}
            className="master-download-btn primary-download"
            download={`${voice}_scene_master.wav`}
            title="Download high-fidelity uncompressed 24 kHz WAV master combining dialogue, ambience, and foley"
          >
            <span>📥</span> Download Master Scene Mix (WAV)
          </a>
          <a
            href={soloUrl}
            className="master-download-btn secondary-download"
            download={`${voice}_dialogue.mp3`}
            title="Download isolated clean vocal dialogue track"
          >
            <span>🎙️</span> Dialogue Solo (MP3)
          </a>
        </div>
      </div>

      {/* Director Correction & Performance Notes */}
      <details className="correction" ref={details}>
        <summary>
          Pinpoint a performance issue
          {takeMarkers.length > 0 && ` · ${takeMarkers.length} saved`}
        </summary>
        <p className="pin-help">
          Drag across the waveform, or play and use the mark buttons. Times are measured on the
          dialogue take, so they are the same in Full Scene Mix and Dialogue Solo.
        </p>
        <div className="buttons">
          <button type="button" onClick={markStart}>
            Mark start · {start.toFixed(2)} s
          </button>
          <button type="button" onClick={markEnd}>
            Mark end · {end.toFixed(2)} s
          </button>
          <button type="button" disabled={end <= start} onClick={() => replay(start, end)}>
            ▶ Replay interval
          </button>
          <button
            type="button"
            disabled={start <= 0 && end >= duration}
            onClick={() => {
              setStart(0);
              setEnd(duration);
            }}
          >
            Clear selection
          </button>
        </div>
        {heard && (
          <p className="pin-heard">
            <b>Heard in interval</b> “{heard}”{" "}
            {heard !== phrase && (
              <button type="button" onClick={() => setPhrase(heard.slice(0, 250))}>
                Use as affected words
              </button>
            )}
          </p>
        )}
        <label>
          Affected words
          <input
            value={phrase}
            maxLength={250}
            onChange={(e) => setPhrase(e.target.value)}
            placeholder={line?.text ? `e.g. a phrase from “${line.text.slice(0, 40)}”` : ""}
          />
        </label>
        <label>
          Requested change
          <input
            value={note}
            maxLength={500}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Let the last word trail off"
          />
        </label>
        <button
          type="button"
          disabled={readOnly || !note.trim() || end <= start || saving}
          onClick={mark}
        >
          {saving ? "Saving…" : "Save issue"}
        </button>
        {takeMarkers.map((m) => (
          <section key={m.id}>
            <strong>{m.phrase || "Marked interval"}</strong>
            <p>{m.note}</p>
            <div className="buttons">
              <button type="button" onClick={() => replay(m.start, m.end)}>
                ▶ Play {m.start.toFixed(2)}–{m.end.toFixed(2)} s
              </button>
              <button
                type="button"
                onClick={() =>
                  apply((m.phrase ? "On “" + m.phrase + "”, " : "") + m.note)
                }
              >
                Use in retake
              </button>
              <button
                type="button"
                disabled={readOnly}
                onClick={() => removeMarker(m.id)}
              >
                Delete
              </button>
            </div>
          </section>
        ))}
      </details>
    </>
  );
}
