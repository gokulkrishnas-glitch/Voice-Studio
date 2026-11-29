import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, Line, mediaUrl, SoundAsset, Studio } from "./model";

const kindLabel = { ambience: "Ambience", foley: "Sound effect", music: "Music" };

function legacyAssets(studio: Studio): SoundAsset[] {
  const groups = [
    ["ambience", studio.soundscapes ?? [], "/api/soundscapes/ambience/"],
    ["foley", studio.foley ?? [], "/api/soundscapes/foley/"],
    ["music", studio.music ?? [], "/api/music/"],
  ] as const;
  return groups.flatMap(([kind, rows, route]) =>
    rows.map((row) => ({
      id: row.id,
      name: row.name,
      kind,
      category: row.category,
      description: row.description,
      icon: row.icon,
      source: row.custom ? "upload" as const : "built_in" as const,
      project: row.project ?? "",
      duration: "duration" in row ? row.duration : undefined,
      audio_url: row.custom
        ? `${route}${row.id}/audio?custom=${encodeURIComponent(row.custom)}`
        : `${route}${row.id}/audio`,
      archived: false,
    })),
  );
}

export function SoundLibrary({
  studio,
  refresh,
  report,
  activeProjectId,
  readOnly = false,
  canManageLibrary = true,
}: {
  studio: Studio;
  refresh: () => Promise<void>;
  report: (message: string) => void;
  activeProjectId: string;
  readOnly?: boolean;
  canManageLibrary?: boolean;
}) {
  const assets = studio.sounds?.length ? studio.sounds : legacyAssets(studio);
  const [filter, setFilter] = useState<"all" | SoundAsset["kind"]>("all");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState(assets[0]?.id ?? "");
  const [showUpload, setShowUpload] = useState(false);
  const [busy, setBusy] = useState(false);
  const [targetScene, setTargetScene] = useState("");
  const [targetLine, setTargetLine] = useState("");
  const [position, setPosition] = useState<"start" | "middle" | "end">("middle");
  const [offset, setOffset] = useState(1);
  const [volume, setVolume] = useState(0.75);
  const fileRef = useRef<HTMLInputElement>(null);

  const filtered = useMemo(() => assets.filter((asset) => {
    const text = `${asset.name} ${asset.category} ${asset.description}`.toLowerCase();
    return (filter === "all" || asset.kind === filter) && text.includes(query.toLowerCase().trim());
  }), [assets, filter, query]);
  const selected = assets.find((asset) => asset.id === selectedId) ?? filtered[0];
  const compatibleScenes = selected
    ? studio.scenes.filter((scene) => !selected.project || scene.project === selected.project)
    : [];
  const preferredScenes = compatibleScenes.filter((scene) =>
    !activeProjectId || activeProjectId === "all" || scene.project === activeProjectId
  );
  const placementScenes = preferredScenes.length ? preferredScenes : compatibleScenes;
  const chosenScene = placementScenes.find((scene) => scene.id === targetScene) ?? placementScenes[0];
  const sceneLines = chosenScene
    ? studio.lines.filter((line) => line.scene === chosenScene.id && line.line_type !== "music")
    : [];
  const chosenLine = sceneLines.find((line) => line.id === targetLine) ?? sceneLines[0];

  useEffect(() => {
    if (selected && !assets.some((asset) => asset.id === selectedId)) setSelectedId(selected.id);
  }, [assets.length]);

  async function placeAsset() {
    if (!selected || !chosenScene) return;
    setBusy(true);
    try {
      if (selected.kind === "ambience") {
        await api(`/api/scenes/${chosenScene.id}/ambience`, "PUT", {
          type: selected.id,
          volume,
          name: selected.name,
        });
        report(`${selected.name} is now the ambience for ${chosenScene.title}.`);
      } else if (selected.kind === "foley") {
        if (!chosenLine) throw new Error("Add a dialogue line before placing this sound effect.");
        let cues: unknown[] = [];
        try { cues = chosenLine.foley ? JSON.parse(chosenLine.foley) : []; } catch {}
        await api(`/api/lines/${chosenLine.id}/direction`, "PUT", {
          revision: chosenLine.revision,
          note: chosenLine.note,
          voice: chosenLine.voice,
          emotion: chosenLine.emotion,
          emotion_arc: chosenLine.emotion_arc ? JSON.parse(chosenLine.emotion_arc) : [],
          ambience: chosenLine.ambience ? JSON.parse(chosenLine.ambience) : null,
          foley: [...(Array.isArray(cues) ? cues : []), {
            id: `cue_${Date.now()}`,
            sfx: selected.id,
            label: selected.name,
            position,
            offset,
            volume,
          }],
        });
        report(`${selected.name} was placed on ${chosenLine.speaker}’s line.`);
      } else {
        await api(`/api/scenes/${chosenScene.id}/lines`, "POST", {
          line_type: "music",
          music_track: selected.id,
          text: selected.name,
          seconds: selected.duration || null,
        });
        report(`${selected.name} was added to the ${chosenScene.title} sequence.`);
      }
      await refresh();
    } catch (error) {
      report((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function upload(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    setBusy(true);
    try {
      const data = new FormData(form);
      data.set("file", file);
      const created = await api<SoundAsset>("/api/sounds", "POST", data);
      await refresh();
      setSelectedId(created.id);
      setShowUpload(false);
      form.reset();
      report(`${created.name} was added to the Sound Library.`);
    } catch (error) {
      report((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sound-library workspace">
      <div className="library-hero">
        <div>
          <span className="eyebrow">REUSABLE AUDIO ASSETS</span>
          <h1>Sound Library</h1>
          <p>Keep ambience, Foley, sound effects, and background scores once—then reuse them across scenes and projects.</p>
        </div>
        {canManageLibrary && <button className="primary" onClick={() => setShowUpload((value) => !value)}>
          {showUpload ? "Close upload" : "＋ Add sound"}
        </button>}
      </div>

      <div className="sound-provider-note">
        <b>Creation pipeline</b>
        <span>Chatterbox remains the dialogue and voice-cloning engine. Sound effects and music use a separate provider boundary; uploaded and built-in assets already share the same library and placement workflow.</span>
      </div>

      {showUpload && (
        <form className="sound-upload-card" onSubmit={upload}>
          <div className="sound-form-grid">
            <label>Name<input name="name" required maxLength={100} placeholder="e.g. Express train passing" /></label>
            <label>Type<select name="kind" defaultValue="foley"><option value="foley">Sound effect / Foley</option><option value="ambience">Ambience loop</option><option value="music">Music / score</option></select></label>
            <label>Category<input name="category" maxLength={60} defaultValue="Custom" /></label>
            <label>Availability<select name="project" defaultValue={activeProjectId === "all" ? "" : activeProjectId}><option value="">All projects</option>{studio.projects.map((project) => <option key={project.id} value={project.id}>{project.title} only</option>)}</select></label>
          </div>
          <label>Creative or sourcing brief<textarea name="description" maxLength={500} rows={2} placeholder="What should the sound contain, how close or distant is it, and what emotion should it support?" /></label>
          <label>Audio file<input ref={fileRef} name="file" type="file" required accept="audio/wav,audio/mpeg,audio/mp4,audio/ogg,.wav,.mp3,.m4a,.ogg" /><small>Readable WAV, MP3, M4A, or OGG · up to 50 MiB and 60 minutes.</small></label>
          <button className="primary" disabled={busy}>{busy ? "Adding…" : "Add to library"}</button>
        </form>
      )}

      <div className="sound-toolbar">
        <div className="sound-tabs" role="tablist" aria-label="Sound type">
          {(["all", "ambience", "foley", "music"] as const).map((value) => <button key={value} className={filter === value ? "selected" : ""} onClick={() => setFilter(value)}>{value === "all" ? "All sounds" : kindLabel[value]}</button>)}
        </div>
        <input aria-label="Search sounds" placeholder="Search sounds…" value={query} onChange={(event) => setQuery(event.target.value)} />
      </div>

      <div className="sound-library-layout">
        <section className="sound-grid" aria-label="Sound assets">
          {filtered.map((asset) => {
            const project = studio.projects.find((item) => item.id === asset.project);
            return <button key={`${asset.kind}:${asset.id}`} className={`sound-card ${selected?.id === asset.id ? "selected" : ""}`} onClick={() => { setSelectedId(asset.id); setTargetScene(""); setTargetLine(""); }}>
              <span className="sound-icon">{asset.icon || (asset.kind === "music" ? "🎼" : asset.kind === "ambience" ? "🌊" : "💥")}</span>
              <span><b>{asset.name}</b><small>{kindLabel[asset.kind]} · {asset.category}</small><em>{project?.title || "All projects"}</em></span>
            </button>;
          })}
          {!filtered.length && <p className="empty-hint">No sounds match this filter.</p>}
        </section>

        {selected && <section className="sound-detail">
          <span className="sound-detail-icon">{selected.icon || "🔊"}</span>
          <span className="eyebrow">{kindLabel[selected.kind]} · {selected.source === "upload" ? "YOUR ASSET" : "BUILT IN"}</span>
          <h2>{selected.name}</h2>
          <p>{selected.description || "Ready to audition and place in a scene."}</p>
          <audio controls preload="none" src={mediaUrl(selected.audio_url)} />
          <hr />
          <h3>Use in a scene</h3>
          {placementScenes.length ? <>
            <label>Scene<select value={chosenScene?.id ?? ""} onChange={(event) => { setTargetScene(event.target.value); setTargetLine(""); }}>{placementScenes.map((scene) => { const project = studio.projects.find((item) => item.id === scene.project); return <option key={scene.id} value={scene.id}>{project?.title} / {scene.title}</option>; })}</select></label>
            {selected.kind === "foley" && <>
              <label>Dialogue line<select value={chosenLine?.id ?? ""} onChange={(event) => setTargetLine(event.target.value)}>{sceneLines.map((line: Line) => <option key={line.id} value={line.id}>{line.speaker}: {line.text.slice(0, 48)}</option>)}</select></label>
              <div className="sound-place-row"><label>Position<select value={position} onChange={(event) => setPosition(event.target.value as typeof position)}><option value="start">Before line</option><option value="middle">During line</option><option value="end">After line</option></select></label>{position === "middle" && <label>Offset<input type="number" min={0} max={120} step={0.1} value={offset} onChange={(event) => setOffset(Number(event.target.value))} /></label>}</div>
            </>}
            {selected.kind !== "music" && <label>Level · {Math.round(volume * 100)}%<input type="range" min={0} max={1} step={0.05} value={volume} onChange={(event) => setVolume(Number(event.target.value))} /></label>}
            <button className="primary" disabled={readOnly || busy || (selected.kind === "foley" && !chosenLine)} onClick={() => void placeAsset()}>{readOnly ? "Viewer access · Read only" : busy ? "Placing…" : selected.kind === "music" ? "Add to sequence" : selected.kind === "ambience" ? "Set scene ambience" : "Place sound effect"}</button>
          </> : <p className="empty-hint">This asset has no compatible scene yet. Add a scene to its project first.</p>}
          {canManageLibrary && selected.source === "upload" && <button className="danger-link" onClick={async () => { if (!confirm(`Archive “${selected.name}”? Existing scene references will remain, but it will leave the active library.`)) return; await api(`/api/sounds/${selected.id}/archive`, "PUT", { archived: true }); await refresh(); report(`${selected.name} was archived.`); }}>Archive asset</button>}
        </section>}
      </div>
    </div>
  );
}
