import React, { useMemo, useState } from "react";
import { api, mediaUrl, type ExportRecord, type Scene, type Studio } from "./model";

export function timecode(seconds: number) {
  const ms = Math.round(seconds * 1000);
  const h = Math.floor(ms / 3600000);
  const m = Math.floor((ms % 3600000) / 60000);
  const s = Math.floor((ms % 60000) / 1000);
  const pad = (n: number, w = 2) => String(n).padStart(w, "0");
  return `${pad(h)}:${pad(m)}:${pad(s)}.${pad(ms % 1000, 3)}`;
}

function duration(seconds: number) {
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return m ? `${m} min ${s} s` : `${seconds.toFixed(1)} s`;
}

function cueSheetCsv(record: ExportRecord) {
  const esc = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const rows = [
    ["#", "Scene", "Line", "Type", "Speaker", "Text", "Start", "End", "Start (s)", "End (s)", "Take", "Take source"],
    ...record.cues.map((c, i) => [
      i + 1, c.scene_title, c.line, c.kind, c.speaker, c.text,
      timecode(c.start), timecode(c.end), c.start.toFixed(3), c.end.toFixed(3), c.take ?? "", c.source,
    ]),
  ];
  return rows.map((r) => r.map(esc).join(",")).join("\r\n");
}

function downloadCueSheet(record: ExportRecord) {
  const blob = new Blob([cueSheetCsv(record)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${record.title.replace(/[^A-Za-z0-9]+/g, "_").replace(/^_|_$/g, "") || "export"}_cues.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const SOURCE_LABEL: Record<string, string> = {
  approved: "approved",
  latest: "latest take · not approved",
  chosen: "chosen take",
  score: "score",
};

export function ExportStudio({
  studio,
  projectId,
  projectTitle,
  scenes,
  refresh,
  report,
  readOnly = false,
  embedded = false,
}: {
  studio: Studio;
  projectId: string;
  projectTitle: string;
  scenes: Scene[];
  refresh: () => Promise<void>;
  report: (message: string) => void;
  readOnly?: boolean;
  /** Shown inside the scene workspace's "Export movie" dialog. */
  embedded?: boolean;
}) {
  const [order, setOrder] = useState<string[]>(() => scenes.map((s) => s.id));
  const [chosen, setChosen] = useState<Set<string>>(() => new Set(scenes.map((s) => s.id)));
  const [ambience, setAmbience] = useState(true);
  const [foley, setFoley] = useState(true);
  const [music, setMusic] = useState(true);
  const [approvedOnly, setApprovedOnly] = useState(false);
  const [normalize, setNormalize] = useState(true);
  const [lineGap, setLineGap] = useState(0.45);
  const [sceneGap, setSceneGap] = useState(2);
  const [format, setFormat] = useState<"wav" | "mp3">("mp3");
  const [bitrate, setBitrate] = useState(192);
  const [title, setTitle] = useState("");
  const [makePackage, setMakePackage] = useState(true);
  const [busy, setBusy] = useState(false);
  const [openCues, setOpenCues] = useState<string | null>(null);

  // Keep the order list in sync if scenes are added or removed elsewhere.
  const sceneById = useMemo(() => new Map(scenes.map((s) => [s.id, s])), [scenes]);
  const ordered = [
    ...order.filter((id) => sceneById.has(id)),
    ...scenes.map((s) => s.id).filter((id) => !order.includes(id)),
  ];
  const selected = ordered.filter((id) => chosen.has(id));
  const exports = (studio.exports ?? []).filter((e) => e.project === projectId);

  const stats = (sceneId: string) => {
    const lines = studio.lines.filter((l) => l.scene === sceneId);
    const dialogue = lines.filter((l) => l.line_type !== "music");
    const withTake = new Set(studio.takes.map((t) => t.line));
    return {
      lines: lines.length,
      approved: dialogue.filter((l) => l.approved).length,
      dialogue: dialogue.length,
      recorded: lines.filter((l) => withTake.has(l.id) || (l.line_type === "music" && l.music_track)).length,
    };
  };

  const move = (id: string, dir: -1 | 1) => {
    const list = [...ordered];
    const i = list.indexOf(id), j = i + dir;
    if (i < 0 || j < 0 || j >= list.length) return;
    [list[i], list[j]] = [list[j], list[i]];
    setOrder(list);
  };
  const toggle = (id: string) =>
    setChosen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const render = async () => {
    setBusy(true);
    try {
      const record = await api<ExportRecord>("/api/exports", "POST", {
        project: projectId,
        scenes: selected,
        format,
        bitrate,
        approved_only: approvedOnly,
        title,
        package: makePackage,
        options: { ambience, foley, music, line_gap: lineGap, scene_gap: sceneGap, normalize },
      });
      await refresh();
      const skipped = record.skipped.length ? ` ${record.skipped.length} line(s) skipped — see details.` : "";
      report(`Export ready: ${record.title} (${duration(record.duration)}).${skipped}`);
    } catch (e) {
      report((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (record: ExportRecord) => {
    if (!confirm(`Delete the export “${record.title}”? The audio file is removed.`)) return;
    try {
      await api(`/api/exports/${record.id}`, "DELETE");
      await refresh();
    } catch (e) {
      report((e as Error).message);
    }
  };

  return (
    <div className={"export-studio" + (embedded ? " embedded" : " workspace")}>
      <div className="library-hero">
        <div>
          <span className="eyebrow">FINAL AUDIO</span>
          {!embedded && <h1>Export audio</h1>}
          <p>
            Merge scenes of <b>{projectTitle}</b> into one continuous track, in the order you choose.
            Each line uses its approved take; lines without one use their latest take unless you
            export approved takes only.
          </p>
        </div>
      </div>

      {!scenes.length ? (
        <p className="empty-hint">This project has no scenes yet.</p>
      ) : (
        <div className="export-layout">
          <section className="export-card" aria-label="Scenes to export">
            <div className="export-card-head">
              <h3>Scenes <span>{selected.length} of {ordered.length}</span></h3>
              <div className="export-inline-actions">
                <button type="button" onClick={() => setChosen(new Set(ordered))}>All</button>
                <button type="button" onClick={() => setChosen(new Set())}>None</button>
              </div>
            </div>
            <ol className="export-scenes">
              {ordered.map((id, i) => {
                const scene = sceneById.get(id)!;
                const st = stats(id);
                return (
                  <li key={id} className={chosen.has(id) ? "on" : ""}>
                    <label>
                      <input type="checkbox" checked={chosen.has(id)} onChange={() => toggle(id)} />
                      <em>{String(i + 1).padStart(2, "0")}</em>
                      <span>
                        <b>{scene.title}</b>
                        <small>
                          {st.recorded}/{st.lines} with audio · {st.approved}/{st.dialogue} approved
                        </small>
                      </span>
                    </label>
                    <span className="export-move">
                      <button type="button" aria-label={`Move ${scene.title} up`} disabled={i === 0} onClick={() => move(id, -1)}>▲</button>
                      <button type="button" aria-label={`Move ${scene.title} down`} disabled={i === ordered.length - 1} onClick={() => move(id, 1)}>▼</button>
                    </span>
                  </li>
                );
              })}
            </ol>
          </section>

          <section className="export-card" aria-label="Export options">
            <h3>Mix</h3>
            <div className="export-checks">
              <label><input type="checkbox" checked disabled /> Dialogue</label>
              <label><input type="checkbox" checked={ambience} onChange={(e) => setAmbience(e.target.checked)} /> Ambience</label>
              <label><input type="checkbox" checked={foley} onChange={(e) => setFoley(e.target.checked)} /> Sound effects</label>
              <label><input type="checkbox" checked={music} onChange={(e) => setMusic(e.target.checked)} /> Music cues</label>
            </div>
            <div className="export-inline-actions">
              <button type="button" onClick={() => { setAmbience(true); setFoley(true); setMusic(true); }}>Full mix</button>
              <button type="button" onClick={() => { setAmbience(false); setFoley(false); setMusic(false); }}>Dialogue only</button>
            </div>

            <h3>Takes &amp; timing</h3>
            <label className="export-check-row">
              <input type="checkbox" checked={approvedOnly} onChange={(e) => setApprovedOnly(e.target.checked)} />
              Approved takes only <small>skip lines that have no approved take</small>
            </label>
            <div className="export-grid">
              <label>
                Pause between lines (s)
                <input type="number" min={0} max={5} step={0.05} value={lineGap}
                  onChange={(e) => setLineGap(Math.min(5, Math.max(0, Number(e.target.value) || 0)))} />
              </label>
              <label>
                Gap between scenes (s)
                <input type="number" min={0} max={15} step={0.5} value={sceneGap}
                  onChange={(e) => setSceneGap(Math.min(15, Math.max(0, Number(e.target.value) || 0)))} />
              </label>
            </div>
            <label className="export-check-row">
              <input type="checkbox" checked={normalize} onChange={(e) => setNormalize(e.target.checked)} />
              Normalize peak to −1 dBFS
            </label>

            <h3>File</h3>
            <div className="export-grid">
              <label>
                Format
                <select value={format} onChange={(e) => setFormat(e.target.value as "wav" | "mp3")}>
                  <option value="mp3">MP3 (small, shareable)</option>
                  <option value="wav">WAV 24 kHz 16-bit (lossless)</option>
                </select>
              </label>
              {format === "mp3" && (
                <label>
                  Bitrate
                  <select value={bitrate} onChange={(e) => setBitrate(Number(e.target.value))}>
                    {[128, 192, 256, 320].map((b) => <option key={b} value={b}>{b} kbps</option>)}
                  </select>
                </label>
              )}
            </div>
            <label className="export-check-row">
              <input type="checkbox" checked={makePackage} onChange={(e) => setMakePackage(e.target.checked)} />
              Movie package (ZIP) <small>full movie + each scene + every dialogue line + cue sheet</small>
            </label>
            <label>
              Title <small>(optional)</small>
              <input value={title} maxLength={120} placeholder={`${projectTitle} · ${selected.length} scenes`}
                onChange={(e) => setTitle(e.target.value)} />
            </label>
            <button type="button" className="primary export-go" disabled={readOnly || busy || !selected.length} onClick={render}>
              {readOnly
                ? "Viewer access · cannot export"
                : busy
                  ? "Rendering…"
                  : `${makePackage ? "Export movie package" : "Render"} · ${selected.length} scene${selected.length === 1 ? "" : "s"}`}
            </button>
          </section>
        </div>
      )}

      <section className="export-history" aria-label="Previous exports">
        <h3>Exports <span>{exports.length}</span></h3>
        {!exports.length && <p className="empty-hint">No exports yet. Rendered files appear here to play and download.</p>}
        {exports.map((rec) => (
          <article key={rec.id} className="export-item">
            <div className="export-item-head">
              <div>
                <b>{rec.title}</b>
                <small>
                  {rec.format.toUpperCase()}
                  {rec.format === "mp3" && rec.options.bitrate ? ` ${rec.options.bitrate} kbps` : ""} ·{" "}
                  {duration(rec.duration)} · {(rec.size / 1e6).toFixed(1)} MB · {rec.sections.length} scene
                  {rec.sections.length === 1 ? "" : "s"} ·{" "}
                  {[rec.options.ambience && "ambience", rec.options.foley && "SFX", rec.options.music && "music"]
                    .filter(Boolean).join(", ") || "dialogue only"}
                  {rec.options.approved_only ? " · approved only" : ""} ·{" "}
                  {new Date(rec.created_at * 1000).toLocaleString()}
                </small>
              </div>
              <div className="export-inline-actions">
                {rec.package_url && (
                  <a className="master-download-btn primary-download" href={mediaUrl(rec.package_url)} download>
                    📦 Download package (ZIP)
                  </a>
                )}
                <a className="master-download-btn" href={mediaUrl(`${rec.audio_url}?download=1`)} download>
                  📥 Full movie ({rec.format.toUpperCase()})
                </a>
                <button type="button" onClick={() => downloadCueSheet(rec)}>Cue sheet (CSV)</button>
                <button type="button" onClick={() => setOpenCues(openCues === rec.id ? null : rec.id)}>
                  {openCues === rec.id ? "Hide timeline" : "Timeline"}
                </button>
                {!readOnly && <button type="button" className="danger-link" onClick={() => remove(rec)}>Delete</button>}
              </div>
            </div>
            <audio controls preload="none" src={mediaUrl(rec.audio_url)} />
            {rec.skipped.length > 0 && (
              <details className="export-skipped">
                <summary>{rec.skipped.length} line{rec.skipped.length === 1 ? "" : "s"} not included</summary>
                <ul>
                  {rec.skipped.map((s, i) => (
                    <li key={i}>
                      {sceneById.get(s.scene)?.title ?? s.scene}
                      {s.line ? ` · ${s.speaker || s.line}` : ""} — {s.reason}
                    </li>
                  ))}
                </ul>
              </details>
            )}
            {openCues === rec.id && (
              <div className="export-timeline">
                <table>
                  <thead>
                    <tr><th>Start</th><th>End</th><th>Scene</th><th>Speaker</th><th>Line</th><th>Take</th></tr>
                  </thead>
                  <tbody>
                    {rec.cues.map((c, i) => (
                      <tr key={i} className={c.source === "latest" ? "unapproved" : ""}>
                        <td>{timecode(c.start)}</td>
                        <td>{timecode(c.end)}</td>
                        <td>{c.scene_title}</td>
                        <td>{c.kind === "music" ? "🎵 Score" : c.speaker}</td>
                        <td>{c.text}</td>
                        <td>{SOURCE_LABEL[c.source] ?? c.source}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </article>
        ))}
      </section>
    </div>
  );
}
