import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, Line, mediaUrl, SoundAsset, SoundJob, Studio } from "./model";

const kindLabel = { ambience: "Ambience", foley: "Sound effect", music: "Music" };
const sourceLabel = {
  built_in: "BUILT IN",
  upload: "UPLOADED",
  recording: "RECORDED",
  generated: "AI GENERATED",
};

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

function writeString(view: DataView, offset: number, value: string) {
  for (let i = 0; i < value.length; i += 1) view.setUint8(offset + i, value.charCodeAt(i));
}

async function recordingToWav(blob: Blob): Promise<Blob> {
  const context = new AudioContext();
  try {
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    const frames = decoded.length;
    const pcm = new Float32Array(frames);
    for (let channel = 0; channel < decoded.numberOfChannels; channel += 1) {
      const values = decoded.getChannelData(channel);
      for (let i = 0; i < frames; i += 1) pcm[i] += values[i] / decoded.numberOfChannels;
    }
    const buffer = new ArrayBuffer(44 + frames * 2);
    const view = new DataView(buffer);
    writeString(view, 0, "RIFF");
    view.setUint32(4, 36 + frames * 2, true);
    writeString(view, 8, "WAVE");
    writeString(view, 12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, decoded.sampleRate, true);
    view.setUint32(28, decoded.sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeString(view, 36, "data");
    view.setUint32(40, frames * 2, true);
    for (let i = 0; i < frames; i += 1) {
      const sample = Math.max(-1, Math.min(1, pcm[i]));
      view.setInt16(44 + i * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
    }
    return new Blob([buffer], { type: "audio/wav" });
  } finally {
    await context.close();
  }
}

function MetaFields({ studio, activeProjectId }: { studio: Studio; activeProjectId: string }) {
  return <div className="sound-form-grid">
    <label>Library name<input name="name" required maxLength={100} placeholder="e.g. Night express flyby" /></label>
    <label>Type<select name="kind" defaultValue="foley"><option value="foley">Sound effect / Foley</option><option value="ambience">Ambience loop</option><option value="music">Music / score</option></select></label>
    <label>Category<input name="category" maxLength={60} defaultValue="Custom" placeholder="Transport, weather…" /></label>
    <label>Availability<select name="project" defaultValue={activeProjectId === "all" ? "" : activeProjectId}><option value="">All projects</option>{studio.projects.map((project) => <option key={project.id} value={project.id}>{project.title} only</option>)}</select></label>
  </div>;
}

function JobStatus({ job }: { job: SoundJob }) {
  const active = job.state === "queued" || job.state === "running";
  return <div className={`sound-job ${job.state}`}>
    <span className="sound-job-dot" aria-hidden="true" />
    <span><b>{job.name}</b><small>{active ? (job.state === "queued" ? "Waiting for the sound engine" : "Generating production audio") : job.message || job.state}</small></span>
    <em>{job.state}</em>
  </div>;
}

function CreateSoundPanel({ studio, activeProjectId, refresh, report, close, select }: {
  studio: Studio;
  activeProjectId: string;
  refresh: () => Promise<void>;
  report: (message: string) => void;
  close: () => void;
  select: (id: string) => void;
}) {
  const [mode, setMode] = useState<"generate" | "record" | "upload">("generate");
  const [generationKind, setGenerationKind] = useState<SoundAsset["kind"]>("foley");
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [level, setLevel] = useState(0);
  const [recorded, setRecorded] = useState<Blob | null>(null);
  const [recordedUrl, setRecordedUrl] = useState("");
  const [submittedJob, setSubmittedJob] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<number>();
  const animationRef = useRef<number>();
  const chunksRef = useRef<Blob[]>([]);
  const announcedRef = useRef("");
  const latestJob = studio.sound_jobs?.find((job) => job.id === submittedJob);

  useEffect(() => {
    if (!latestJob || announcedRef.current === `${latestJob.id}:${latestJob.state}`) return;
    if (latestJob.state === "complete" && latestJob.sound) {
      announcedRef.current = `${latestJob.id}:${latestJob.state}`;
      select(latestJob.sound);
      report(`${latestJob.name} is ready in the Sound Library.`);
    } else if (["failed", "uncertain"].includes(latestJob.state)) {
      announcedRef.current = `${latestJob.id}:${latestJob.state}`;
      report(latestJob.message);
    }
  }, [latestJob?.state, latestJob?.sound]);

  useEffect(() => () => {
    if (recordedUrl) URL.revokeObjectURL(recordedUrl);
    if (timerRef.current) window.clearInterval(timerRef.current);
    if (animationRef.current) cancelAnimationFrame(animationRef.current);
    streamRef.current?.getTracks().forEach((track) => track.stop());
  }, [recordedUrl]);

  async function generate(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      const form = new FormData(event.currentTarget);
      const duration = String(form.get("duration") || "").trim();
      const payload: Record<string, unknown> = {};
      form.forEach((value, key) => { payload[key] = value; });
      payload.request_key = crypto.randomUUID();
      payload.duration = duration ? Number(duration) : null;
      payload.loop = form.get("loop") === "on";
      payload.instrumental = form.get("instrumental") === "on";
      payload.prompt_influence = Number(form.get("prompt_influence") || 0.45);
      const job = await api<{ id: string }>("/api/sound-generations", "POST", payload);
      setSubmittedJob(job.id);
      report("Generation queued. You can keep working while the audio is created.");
      await refresh();
    } catch (error) {
      report((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function upload(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    setBusy(true);
    try {
      const data = new FormData(event.currentTarget);
      data.set("file", file);
      data.set("source", "upload");
      const created = await api<SoundAsset>("/api/sounds", "POST", data);
      await refresh();
      select(created.id);
      report(`${created.name} was added to the Sound Library.`);
      close();
    } catch (error) {
      report((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function stopRecording() {
    if (recorderRef.current?.state === "recording") recorderRef.current.stop();
    streamRef.current?.getTracks().forEach((track) => track.stop());
    if (timerRef.current) window.clearInterval(timerRef.current);
    if (animationRef.current) cancelAnimationFrame(animationRef.current);
    setRecording(false);
    setLevel(0);
  }

  async function startRecording() {
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      report("This browser does not support microphone recording. Use a current Chrome, Edge, or Safari build.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      });
      const context = new AudioContext();
      const analyser = context.createAnalyser();
      analyser.fftSize = 512;
      context.createMediaStreamSource(stream).connect(analyser);
      const values = new Uint8Array(analyser.fftSize);
      const meter = () => {
        analyser.getByteTimeDomainData(values);
        let sum = 0;
        values.forEach((value) => { const sample = (value - 128) / 128; sum += sample * sample; });
        setLevel(Math.min(1, Math.sqrt(sum / values.length) * 5));
        animationRef.current = requestAnimationFrame(meter);
      };
      meter();
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (event) => { if (event.data.size) chunksRef.current.push(event.data); };
      recorder.onstop = async () => {
        try {
          const wav = await recordingToWav(new Blob(chunksRef.current, { type: recorder.mimeType }));
          if (recordedUrl) URL.revokeObjectURL(recordedUrl);
          setRecorded(wav);
          setRecordedUrl(URL.createObjectURL(wav));
        } catch {
          report("The recording could not be decoded. Try again or upload a WAV file.");
        } finally {
          await context.close();
        }
      };
      streamRef.current = stream;
      recorderRef.current = recorder;
      setRecorded(null);
      setElapsed(0);
      setRecording(true);
      recorder.start(250);
      const started = Date.now();
      timerRef.current = window.setInterval(() => {
        const seconds = Math.floor((Date.now() - started) / 1000);
        setElapsed(seconds);
        if (seconds >= 60) stopRecording();
      }, 250);
    } catch (error) {
      report((error as DOMException).name === "NotAllowedError" ? "Microphone access was not allowed." : "The microphone could not be started.");
    }
  }

  async function saveRecording(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!recorded) return;
    setBusy(true);
    try {
      const data = new FormData(event.currentTarget);
      data.set("source", "recording");
      data.set("file", new File([recorded], "studio-recording.wav", { type: "audio/wav" }));
      const created = await api<SoundAsset>("/api/sounds", "POST", data);
      await refresh();
      select(created.id);
      report(`${created.name} was recorded into the Sound Library.`);
      close();
    } catch (error) {
      report((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="sound-create-card">
    <div className="sound-create-head"><div><span className="eyebrow">CREATE AN ASSET</span><h2>How do you want to make it?</h2></div><button type="button" onClick={close}>Close</button></div>
    <div className="sound-create-modes" role="tablist" aria-label="Creation method">
      <button className={mode === "generate" ? "selected" : ""} onClick={() => setMode("generate")}><b>✦ Generate with AI</b><small>Describe a production-ready effect or score</small></button>
      <button className={mode === "record" ? "selected" : ""} onClick={() => setMode("record")}><b>● Record</b><small>Capture Foley or room sound from your mic</small></button>
      <button className={mode === "upload" ? "selected" : ""} onClick={() => setMode("upload")}><b>↑ Upload</b><small>Bring an existing master into the library</small></button>
    </div>

    {mode === "generate" && <form className="sound-create-form" onSubmit={generate}>
      {!studio.sound_generation?.enabled && <div className="sound-config-warning"><b>AI generation is not configured</b><span>Add <code>ELEVENLABS_API_KEY</code> to the server environment and restart. Record and Upload remain fully available.</span></div>}
      <div className="sound-form-grid">
        <label>Library name<input name="name" required maxLength={100} placeholder="e.g. Night express flyby" /></label>
        <label>Type<select name="kind" value={generationKind} onChange={(event) => setGenerationKind(event.target.value as SoundAsset["kind"])}><option value="foley">Sound effect / Foley</option><option value="ambience">Ambience loop</option><option value="music">Music / score</option></select></label>
        <label>Category<input name="category" maxLength={60} defaultValue="Custom" /></label>
        <label>Availability<select name="project" defaultValue={activeProjectId === "all" ? "" : activeProjectId}><option value="">All projects</option>{studio.projects.map((project) => <option key={project.id} value={project.id}>{project.title} only</option>)}</select></label>
      </div>
      <label>What should we hear?<textarea name="brief" required minLength={3} maxLength={800} rows={3} placeholder={generationKind === "music" ? "A restrained investigative score beneath a nighttime railway reveal; tension grows without overpowering dialogue." : "A heavy passenger train rushes past from left to right at night, close rail clatter, low engine rumble, realistic cinematic field recording."} /></label>
      <div className="sound-direction-grid">
        <label>{generationKind === "music" ? "Emotional purpose" : "Sound source"}<input name={generationKind === "music" ? "mood" : "source"} maxLength={180} placeholder={generationKind === "music" ? "Uneasy curiosity, slow reveal" : "Steel passenger train on jointed track"} /></label>
        <label>{generationKind === "music" ? "Instrumentation" : "Action / movement"}<input name={generationKind === "music" ? "instruments" : "action"} maxLength={240} placeholder={generationKind === "music" ? "Low strings, felt piano, subtle pulse" : "Approaches, crosses frame, recedes"} /></label>
        <label>{generationKind === "music" ? "Tempo" : "Environment"}<input name={generationKind === "music" ? "tempo" : "environment"} maxLength={180} placeholder={generationKind === "music" ? "72 BPM, measured" : "Open rural platform after rain"} /></label>
        <label>{generationKind === "music" ? "Structure" : "Perspective"}<input name={generationKind === "music" ? "structure" : "perspective"} maxLength={240} placeholder={generationKind === "music" ? "Sparse opening, gradual lift, clean ending" : "Close trackside mic, wide stereo motion"} /></label>
        {generationKind !== "music" && <><label>Texture<input name="texture" maxLength={180} placeholder="Detailed metal rhythm, deep clean low end" /></label><label>Timing<input name="timing" maxLength={180} placeholder="Fast pass at 4 seconds; long natural tail" /></label></>}
        <label>Production style<input name="style" maxLength={180} placeholder="Photoreal, cinematic, clean dynamic range" /></label>
        <label>Avoid<input name="avoid" maxLength={250} placeholder="No horn, voices, clipping, or synthetic artifacts" /></label>
      </div>
      <div className="sound-controls-row">
        <label>Duration<input key={`duration:${generationKind}`} name="duration" type="number" min={generationKind === "music" ? 3 : 0.5} max={generationKind === "music" ? 300 : 30} step={0.5} defaultValue={generationKind === "music" ? 30 : 8} /><small>{generationKind === "music" ? "3–300 seconds" : "0.5–30 seconds"}</small></label>
        {generationKind !== "music" && <label>Prompt adherence<input name="prompt_influence" type="range" min={0} max={1} step={0.05} defaultValue={0.45} /><small>Balanced at 45%</small></label>}
        {generationKind !== "music" && <label className="sound-check"><input key={`loop:${generationKind}`} name="loop" type="checkbox" defaultChecked={generationKind === "ambience"} /> Seamless loop</label>}
        {generationKind === "music" && <label className="sound-check"><input name="instrumental" type="checkbox" defaultChecked /> Instrumental only</label>}
      </div>
      <div className="sound-generation-foot"><span>{studio.sound_generation?.prompt_optimizer ? "Sol optimizes this compact brief, then the dedicated audio model renders it." : "The structured compiler creates a compact provider prompt without an extra model call."}</span><button className="primary" disabled={busy || !studio.sound_generation?.enabled}>{busy ? "Queueing…" : `Generate ${kindLabel[generationKind].toLowerCase()}`}</button></div>
      {latestJob && <JobStatus job={latestJob} />}
    </form>}

    {mode === "record" && <form className="sound-create-form" onSubmit={saveRecording}>
      <MetaFields studio={studio} activeProjectId={activeProjectId} />
      <label>Recording notes<textarea name="description" maxLength={500} rows={2} placeholder="What was recorded, microphone distance, room, and intended scene use." /></label>
      <div className={`recording-console ${recording ? "live" : ""}`}>
        <div className="recording-meter"><span style={{ width: `${Math.max(2, level * 100)}%` }} /></div>
        <b>{recording ? `Recording · 0:${String(elapsed).padStart(2, "0")}` : recorded ? "Take captured" : "Microphone ready"}</b>
        <small>Unprocessed mono capture · WAV conversion · 60 second limit</small>
        <div>{!recording ? <button type="button" className="record-button" onClick={() => void startRecording()}>{recorded ? "Retake" : "Start recording"}</button> : <button type="button" className="stop-button" onClick={stopRecording}>Stop</button>}</div>
        {recordedUrl && !recording && <audio controls src={recordedUrl} />}
      </div>
      <button className="primary" disabled={!recorded || busy}>{busy ? "Saving…" : "Save recording to library"}</button>
    </form>}

    {mode === "upload" && <form className="sound-create-form" onSubmit={upload}>
      <MetaFields studio={studio} activeProjectId={activeProjectId} />
      <label>Creative or sourcing notes<textarea name="description" maxLength={500} rows={2} placeholder="Describe the source, perspective, processing, rights, and intended use." /></label>
      <label className="sound-file-drop">Audio master<input ref={fileRef} name="file" type="file" required accept="audio/wav,audio/mpeg,audio/mp4,audio/ogg,.wav,.mp3,.m4a,.ogg" /><small>Readable WAV, MP3, M4A, or OGG · up to 50 MiB and 60 minutes.</small></label>
      <button className="primary" disabled={busy}>{busy ? "Adding…" : "Add master to library"}</button>
    </form>}
  </section>;
}

export function SoundLibrary({ studio, refresh, report, activeProjectId, readOnly = false, canManageLibrary = true }: {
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
  const [showCreate, setShowCreate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [targetScene, setTargetScene] = useState("");
  const [targetLine, setTargetLine] = useState("");
  const [position, setPosition] = useState<"start" | "middle" | "end">("middle");
  const [offset, setOffset] = useState(1);
  const [volume, setVolume] = useState(0.75);

  const filtered = useMemo(() => assets.filter((asset) => {
    const text = `${asset.name} ${asset.category} ${asset.description}`.toLowerCase();
    return (filter === "all" || asset.kind === filter) && text.includes(query.toLowerCase().trim());
  }), [assets, filter, query]);
  const selected = assets.find((asset) => asset.id === selectedId) ?? filtered[0];
  const compatibleScenes = selected ? studio.scenes.filter((scene) => !selected.project || scene.project === selected.project) : [];
  const preferredScenes = compatibleScenes.filter((scene) => !activeProjectId || activeProjectId === "all" || scene.project === activeProjectId);
  const placementScenes = preferredScenes.length ? preferredScenes : compatibleScenes;
  const chosenScene = placementScenes.find((scene) => scene.id === targetScene) ?? placementScenes[0];
  const sceneLines = chosenScene ? studio.lines.filter((line) => line.scene === chosenScene.id && line.line_type !== "music") : [];
  const chosenLine = sceneLines.find((line) => line.id === targetLine) ?? sceneLines[0];
  const activeJobs = studio.sound_jobs?.filter((job) => ["queued", "running"].includes(job.state)) ?? [];

  useEffect(() => {
    if (selected && !assets.some((asset) => asset.id === selectedId)) setSelectedId(selected.id);
  }, [assets.length]);

  async function placeAsset() {
    if (!selected || !chosenScene) return;
    setBusy(true);
    try {
      if (selected.kind === "ambience") {
        await api(`/api/scenes/${chosenScene.id}/ambience`, "PUT", { type: selected.id, volume, name: selected.name });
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
          foley: [...(Array.isArray(cues) ? cues : []), { id: `cue_${Date.now()}`, sfx: selected.id, label: selected.name, position, offset, volume }],
        });
        report(`${selected.name} was placed on ${chosenLine.speaker}’s line.`);
      } else {
        await api(`/api/scenes/${chosenScene.id}/lines`, "POST", { line_type: "music", music_track: selected.id, text: selected.name, seconds: selected.duration || null });
        report(`${selected.name} was added to the ${chosenScene.title} sequence.`);
      }
      await refresh();
    } catch (error) {
      report((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="sound-library workspace">
    <div className="library-hero">
      <div><span className="eyebrow">REUSABLE AUDIO ASSETS</span><h1>Sound Library</h1><p>Generate, record, or upload ambience, Foley, sound effects, and original scores—then reuse them across scenes and projects.</p></div>
      {canManageLibrary && <button className="primary" onClick={() => setShowCreate((value) => !value)}>{showCreate ? "Close creator" : "＋ Create sound"}</button>}
    </div>

    <div className={`sound-provider-note ${studio.sound_generation?.enabled ? "ready" : ""}`}>
      <b>{studio.sound_generation?.enabled ? "AI sound engine ready" : "Recording and upload ready"}</b>
      <span>{studio.sound_generation?.enabled ? `${studio.sound_generation.provider} ${studio.sound_generation.sfx_model} creates effects and ambience; ${studio.sound_generation.music_model} creates scores. Chatterbox remains dedicated to character speech.` : "AI generation is deliberately disabled until a server-side sound-provider key is configured. No placeholder audio will be returned; recording and upload are production paths now."}</span>
    </div>

    {activeJobs.length > 0 && <div className="sound-job-stack">{activeJobs.slice(0, 3).map((job) => <JobStatus key={job.id} job={job} />)}</div>}
    {showCreate && <CreateSoundPanel studio={studio} activeProjectId={activeProjectId} refresh={refresh} report={report} close={() => setShowCreate(false)} select={setSelectedId} />}

    <div className="sound-toolbar">
      <div className="sound-tabs" role="tablist" aria-label="Sound type">{(["all", "ambience", "foley", "music"] as const).map((value) => <button key={value} className={filter === value ? "selected" : ""} onClick={() => setFilter(value)}>{value === "all" ? "All sounds" : kindLabel[value]}</button>)}</div>
      <input aria-label="Search sounds" placeholder="Search sounds…" value={query} onChange={(event) => setQuery(event.target.value)} />
    </div>

    <div className="sound-library-layout">
      <section className="sound-grid" aria-label="Sound assets">
        {filtered.map((asset) => { const project = studio.projects.find((item) => item.id === asset.project); return <button key={`${asset.kind}:${asset.id}`} className={`sound-card ${selected?.id === asset.id ? "selected" : ""}`} onClick={() => { setSelectedId(asset.id); setTargetScene(""); setTargetLine(""); }}><span className="sound-icon">{asset.icon || (asset.kind === "music" ? "🎼" : asset.kind === "ambience" ? "🌊" : "💥")}</span><span><b>{asset.name}</b><small>{kindLabel[asset.kind]} · {asset.category}</small><em>{project?.title || "All projects"} · {sourceLabel[asset.source]}</em></span></button>; })}
        {!filtered.length && <p className="empty-hint">No sounds match this filter.</p>}
      </section>

      {selected && <section className="sound-detail">
        <span className="sound-detail-icon">{selected.icon || "🔊"}</span><span className="eyebrow">{kindLabel[selected.kind]} · {sourceLabel[selected.source]}</span><h2>{selected.name}</h2><p>{selected.description || "Ready to audition and place in a scene."}</p>
        {selected.source === "generated" && <div className="sound-provenance"><b>{selected.provider} · {selected.model}</b>{selected.prompt && <small title={selected.prompt}>Generation direction saved with this asset</small>}</div>}
        <audio controls preload="none" src={mediaUrl(selected.audio_url)} />
        <hr /><h3>Use in a scene</h3>
        {placementScenes.length ? <><label>Scene<select value={chosenScene?.id ?? ""} onChange={(event) => { setTargetScene(event.target.value); setTargetLine(""); }}>{placementScenes.map((scene) => { const project = studio.projects.find((item) => item.id === scene.project); return <option key={scene.id} value={scene.id}>{project?.title} / {scene.title}</option>; })}</select></label>{selected.kind === "foley" && <><label>Dialogue line<select value={chosenLine?.id ?? ""} onChange={(event) => setTargetLine(event.target.value)}>{sceneLines.map((line: Line) => <option key={line.id} value={line.id}>{line.speaker}: {line.text.slice(0, 48)}</option>)}</select></label><div className="sound-place-row"><label>Position<select value={position} onChange={(event) => setPosition(event.target.value as typeof position)}><option value="start">Before line</option><option value="middle">During line</option><option value="end">After line</option></select></label>{position === "middle" && <label>Offset<input type="number" min={0} max={120} step={0.1} value={offset} onChange={(event) => setOffset(Number(event.target.value))} /></label>}</div></>}{selected.kind !== "music" && <label>Level · {Math.round(volume * 100)}%<input type="range" min={0} max={1} step={0.05} value={volume} onChange={(event) => setVolume(Number(event.target.value))} /></label>}<button className="primary" disabled={readOnly || busy || (selected.kind === "foley" && !chosenLine)} onClick={() => void placeAsset()}>{readOnly ? "Viewer access · Read only" : busy ? "Placing…" : selected.kind === "music" ? "Add to sequence" : selected.kind === "ambience" ? "Set scene ambience" : "Place sound effect"}</button></> : <p className="empty-hint">This asset has no compatible scene yet. Add a scene to its project first.</p>}
        {canManageLibrary && selected.source !== "built_in" && <button className="danger-link" onClick={async () => { if (!confirm(`Archive “${selected.name}”? Existing scene references will remain, but it will leave the active library.`)) return; await api(`/api/sounds/${selected.id}/archive`, "PUT", { archived: true }); await refresh(); report(`${selected.name} was archived.`); }}>Archive asset</button>}
      </section>}
    </div>
  </div>;
}
