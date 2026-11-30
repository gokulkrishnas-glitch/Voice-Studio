export interface Project {
  id: string;
  title: string;
  kind: string;
  description: string;
  context?: string;
  role?: "owner" | "editor" | "viewer";
  shared?: boolean;
  owner_id?: string;
  owner_name?: string;
}
export interface Scene {
  id: string;
  title: string;
  setting: string;
  movie: string;
  project?: string;
  characters?: string;
  ambience?: string;
  composite_media?: string;
}
export interface VoiceDraft {
  name: string;
  movie: string;
  role?: string;
  personality?: string;
  look?: string;
  image?: string;
  image_url?: string;
  vocal_pattern?: string;
  brief: string;
  sound: string;
  delivery: string;
  correction: string;
  audition: string;
  basis: string;
  emotion: string;
  authorized: boolean;
  seed: string;
  pitch: number;
  color: number;
  openai_voice?: string;
  reference_script?: string;
}
export interface VoicePrediction {
  name: string;
  role: string;
  personality: string;
  look: string;
  movie: string;
  vocal_pattern: string;
  seed: string;
  pitch: number;
  color: number;
  emotion: string;
  sound: string;
  delivery: string;
  audition: string;
  brief: string;
  rationale: string;
  image?: string;
  image_url?: string;
  openai_voice: string;
  reference_script: string;
  /** "ai" when the model designed it; "estimate" for the keyword fallback. */
  source: "ai" | "estimate";
  notice?: string;
}
export interface VoiceVersion extends VoiceDraft {
  id: string;
  character: string;
  version: number;
  active: boolean;
  archived: boolean;
  reference_label: string;
}
export interface EmotionSpan {
  id: string;
  phrase: string;
  emotion: string;
  confidence?: number;
  start_char?: number;
  end_char?: number;
}

export interface FoleyCue {
  id: string;
  sfx: string;
  label: string;
  position: "start" | "middle" | "end";
  offset: number;
  phrase?: string;
  volume: number;
  custom?: string;
}

export interface SoundscapePreset {
  id: string;
  name: string;
  category: string;
  description: string;
  icon: string;
  default_volume: number;
  custom?: string;
  project?: string;
}

export interface FoleyPreset {
  id: string;
  name: string;
  category: string;
  description: string;
  icon: string;
  default_volume: number;
  custom?: string;
  project?: string;
}

export interface MusicPreset {
  id: string;
  name: string;
  category: string;
  description: string;
  icon: string;
  duration: number;
  custom?: string;
  project?: string;
}

export interface SoundAsset {
  id: string;
  name: string;
  kind: "ambience" | "foley" | "music";
  category: string;
  description: string;
  icon?: string;
  source: "built_in" | "upload" | "recording" | "generated";
  project: string;
  duration?: number;
  audio_url: string;
  archived: boolean;
  provider?: string;
  model?: string;
  prompt?: string;
}

export interface SoundJob {
  id: string;
  name: string;
  kind: SoundAsset["kind"];
  category: string;
  project: string;
  state: "queued" | "running" | "complete" | "failed" | "uncertain";
  message: string;
  sound: string | null;
  provider: string;
  model: string;
  compiled_prompt: string;
  created_at: number;
}

export interface Line {
  id: string;
  scene: string;
  shot: string;
  speaker: string;
  text: string;
  voice: string;
  note: string;
  emotion: string;
  seconds: number | null;
  revision: number;
  approved: string | null;
  emotion_arc?: string;
  ambience?: string;
  foley?: string;
  line_type?: "dialogue" | "music";
  sort_order?: number;
  music_track?: string;
}
export interface Take {
  id: string;
  line: string;
  revision: number;
  source: "sample" | "generated";
  duration: number;
  note: string;
  voice: string;
  emotion: string;
  composite_media?: string;
  /** Generated takes: "chatterbox", or "openai" for the backup renderer. */
  engine?: string;
}
export interface Job {
  id: string;
  line: string;
  state: string;
  message: string;
  take: string | null;
}
export interface ExportCue {
  scene: string;
  scene_title: string;
  line: string;
  kind: "dialogue" | "music";
  speaker: string;
  text: string;
  take: string | null;
  source: "approved" | "latest" | "chosen" | "score" | string;
  start: number;
  end: number;
}
export interface ExportRecord {
  id: string;
  project: string;
  title: string;
  scenes: string[];
  format: "wav" | "mp3";
  options: {
    ambience: boolean;
    foley: boolean;
    music: boolean;
    line_gap: number;
    scene_gap: number;
    normalize: boolean;
    approved_only: boolean;
    bitrate: number | null;
  };
  duration: number;
  size: number;
  created_at: number;
  cues: ExportCue[];
  sections: { scene: string; title: string; start: number; end: number }[];
  skipped: { scene: string; line: string | null; speaker: string; reason: string }[];
  audio_url: string;
  /** ZIP with full movie, each scene, every dialogue line and cue sheet ("" if none). */
  package_url?: string;
}
export interface Studio {
  projects: Project[];
  versions: VoiceVersion[];
  scenes: Scene[];
  lines: Line[];
  takes: Take[];
  jobs: Job[];
  cast: Record<string, string>;
  presets: string[];
  soundscapes?: SoundscapePreset[];
  foley?: FoleyPreset[];
  music?: MusicPreset[];
  sounds?: SoundAsset[];
  sound_jobs?: SoundJob[];
  generation_enabled: boolean;
  ai_enabled: boolean;
  sound_generation?: {
    enabled: boolean;
    provider: string;
    sfx_model: string;
    music_model: string;
    prompt_optimizer: boolean;
  };
  exports?: ExportRecord[];
  /** Seconds of lead-in before dialogue in a per-line master composite. */
  composite_lead_in?: number;
  collaboration?: {
    context: string;
    role: "owner" | "editor" | "viewer";
    shared: boolean;
    project: string | null;
    owner: { id: string; display_name: string };
  };
  reviews: {
    take: string;
    status: string;
    transcript: string;
    listening: string;
    findings: string;
    error: string;
    /** JSON list of {word,start,end} on the take timeline. */
    words?: string;
  }[];
  markers: {
    id: number;
    take: string;
    start: number;
    end: number;
    phrase: string;
    note: string;
  }[];
}
export interface AuthUser {
  id: string;
  email: string;
  display_name: string;
}
export interface AuthSession {
  user: AuthUser | null;
  csrf: string | null;
  recovery_code?: string;
}

let csrfToken = "";
let projectContext = "";
let unauthorized: (() => void) | undefined;
export function setCsrf(value: string | null) {
  csrfToken = value ?? "";
}
export function onUnauthorized(handler: () => void) {
  unauthorized = handler;
}
export function setProjectContext(value?: string) {
  projectContext = value ?? "";
}
export function mediaUrl(path: string) {
  if (!projectContext || path.startsWith("blob:") || path.startsWith("data:")) return path;
  const url = new URL(path, window.location.origin);
  url.searchParams.set("context", projectContext);
  return url.pathname + url.search;
}
/** POST JSON and return the binary response (for generated audio). */
export async function apiBlob(path: string, body: unknown): Promise<Blob> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
  const reply = await fetch(mediaUrl(path), {
    method: "POST", credentials: "same-origin", headers, body: JSON.stringify(body),
  });
  if (reply.status === 401) unauthorized?.();
  if (!reply.ok) {
    const data = await reply.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "The request failed. Try again.");
  }
  return reply.blob();
}
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (body && !(body instanceof FormData)) headers["Content-Type"] = "application/json";
  if (!["GET", "HEAD"].includes(method) && csrfToken)
    headers["X-CSRF-Token"] = csrfToken;
  const requestPath = path.startsWith("/api/auth/") ? path : mediaUrl(path);
  const reply = await fetch(requestPath, {
    method,
    credentials: "same-origin",
    headers,
    body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined,
  });
  const data = await reply.json().catch(() => ({}));
  if (reply.status === 401 && !path.startsWith("/api/auth/")) unauthorized?.();
  if (!reply.ok)
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "The request could not be saved. Check the fields and try again.",
    );
  return data as T;
}
