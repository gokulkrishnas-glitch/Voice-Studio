import fcntl
import hmac
import json
import os
import re
import threading
import time
from typing import Any
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import BackgroundTasks, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from .auth import AuthStore, SESSION_COOKIE, cookie_secure
from .characters import VoiceProfile, save_version, select_version, set_archived
from .correction import OpenAIReview, review
from .provider import PRESETS, REFERENCE_LIMIT, ProviderFailure, VoiceDirector
from .mailer import Mailer
from .mixdown import MixOptions
from .soundscapes import COMPOSITE_LEAD_IN
from .sound_direction import compile_prompt
from .sound_provider import (
    MUSIC_MODEL,
    SFX_MODEL,
    SoundDirector,
    SoundProviderFailure,
    sound_generation_available,
)
from .store import CAST, SAMPLE_MOVIE, ROOT, Problem, Store
from .voice_profiler import VoiceAIError, ai_predict_voice, generate_reference


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    kind: str = Field(default="film", max_length=50)
    description: str = Field(default="", max_length=500)


class Import(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    script: str = Field(default="", max_length=30000)
    voice: str = ""
    movie: str = Field(default=SAMPLE_MOVIE, max_length=100)
    project: str | None = None
    setting: str = Field(default="Original scene", max_length=200)
    characters: list[str] = Field(default_factory=list)
    ambience: dict[str, Any] | str | None = None


class LineCreate(BaseModel):
    speaker: str = Field(default="", max_length=80)
    text: str = Field(default="", max_length=2500)
    voice: str = ""
    emotion: str = "neutral"
    line_type: str = "dialogue"  # "dialogue" | "music"
    music_track: str = ""
    seconds: float | None = None


class LineMove(BaseModel):
    direction: str = "up"  # "up" | "down"


class SceneReorder(BaseModel):
    lines: list[str] = Field(default_factory=list)


class Direction(BaseModel):
    revision: int
    note: str = Field(max_length=2000)
    voice: str
    emotion: str
    emotion_arc: list[dict[str, Any]] | None = None
    foley: list[dict[str, Any]] | None = None
    ambience: dict[str, Any] | str | None = None


class SceneAmbience(BaseModel):
    type: str = "beach"
    volume: float = Field(ge=0.0, le=1.0, default=0.25)
    name: str = ""
    custom: str = ""


class ExportOptions(BaseModel):
    ambience: bool = True
    foley: bool = True
    music: bool = True
    line_gap: float = Field(default=0.45, ge=0, le=5, allow_inf_nan=False)
    scene_gap: float = Field(default=2.0, ge=0, le=15, allow_inf_nan=False)
    normalize: bool = True


class ExportRequest(BaseModel):
    project: str = Field(min_length=1, max_length=64)
    scenes: list[str] = Field(min_length=1, max_length=200)
    format: str = Field(default="wav", pattern="^(wav|mp3)$")
    bitrate: int = 192
    approved_only: bool = False
    title: str = Field(default="", max_length=120)
    package: bool = False
    options: ExportOptions = Field(default_factory=ExportOptions)


class ReferenceVoice(BaseModel):
    openai_voice: str = Field(min_length=1, max_length=20)
    reference_script: str = Field(min_length=3, max_length=400)
    name: str = Field(default="", max_length=60)
    brief: str = Field(default="", max_length=1200)
    role: str = Field(default="", max_length=300)
    look: str = Field(default="", max_length=500)
    sound: str = Field(default="", max_length=400)
    delivery: str = Field(default="", max_length=400)
    emotion: str = Field(default="", max_length=20)


class Approval(BaseModel):
    revision: int
    take: str | None
    previous: str | None


class Marker(BaseModel):
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)
    phrase: str = Field(max_length=250)
    note: str = Field(min_length=1, max_length=500)


class Render(BaseModel):
    revision: int
    request_key: UUID


class Register(BaseModel):
    display_name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=256)


class Login(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    remember: bool = False


class Recover(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    recovery_code: str = Field(min_length=10, max_length=200)
    new_password: str = Field(min_length=12, max_length=256)


class ResetRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class Archive(BaseModel):
    archived: bool


class SoundGeneration(BaseModel):
    request_key: UUID
    name: str = Field(min_length=1, max_length=100)
    kind: str = Field(pattern="^(ambience|foley|music)$")
    category: str = Field(default="Custom", max_length=60)
    project: str = Field(default="", max_length=64)
    brief: str = Field(min_length=3, max_length=800)
    source: str = Field(default="", max_length=180)
    action: str = Field(default="", max_length=180)
    environment: str = Field(default="", max_length=180)
    perspective: str = Field(default="", max_length=180)
    texture: str = Field(default="", max_length=180)
    timing: str = Field(default="", max_length=180)
    mood: str = Field(default="", max_length=180)
    style: str = Field(default="", max_length=180)
    avoid: str = Field(default="", max_length=250)
    duration: float | None = Field(default=None, ge=0.5, le=300, allow_inf_nan=False)
    loop: bool = False
    prompt_influence: float = Field(default=0.45, ge=0, le=1, allow_inf_nan=False)
    instruments: str = Field(default="", max_length=240)
    tempo: str = Field(default="", max_length=100)
    structure: str = Field(default="", max_length=240)
    instrumental: bool = True


class CollaboratorInvite(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: str = Field(default="editor", pattern="^(editor|viewer)$")


class CollaboratorRole(BaseModel):
    role: str = Field(pattern="^(editor|viewer)$")


def backup_available():
    """gpt-audio backup renderer: on unless VOICE_BACKUP=0 or no OpenAI key."""
    return bool(os.getenv("OPENAI_API_KEY")) and os.getenv("VOICE_BACKUP", "1").strip() != "0"


def render_backup(store, recipe):
    """Render a recipe with gpt-audio. Raises ProviderFailure (definite) on error."""
    from .provider import mp3_duration
    from .voice_profiler import VoiceAIError, backup_voice, perform_line

    profile = None
    if recipe["character_id"] not in CAST:
        with store.connection() as db:
            row = db.execute(
                "SELECT profile FROM voice_versions WHERE id=?", (recipe["character_id"],)
            ).fetchone()
        profile = json.loads(row["profile"]) if row else None
    profile = profile or {}
    note = recipe.get("note", recipe.get("direction_note", "")) or ""
    arc = recipe.get("emotion_arc") or []
    direction = "\n".join(filter(None, [
        f"Voice and accent: {profile['sound']}" if profile.get("sound") else "",
        f"Delivery: {profile['delivery']}" if profile.get("delivery") else "",
        f"Correction: {profile['correction']}" if profile.get("correction") else "",
        f"Director: {note.strip()}" if note.strip() else "",
        ("Emotion arc (shift clearly at each phrase): "
         + " -> ".join(f'"{s.get("phrase", "").strip()}" {s.get("emotion", "")}' for s in arc)) if arc else "",
    ]))
    voice = backup_voice(profile, recipe["character_id"])
    try:
        spans = arc_spans(recipe["text"], arc)
        audio = None
        if spans:
            # gpt-audio holds one mood per call, so an emotion arc is performed
            # phrase by phrase in the same voice and joined with short breaths.
            # The whole-line note is left out of phrase calls: it describes the
            # line's overall shape ("build to a shout, then collapse"), which the
            # arc already encodes, and per phrase it invites improvisation.
            base = "\n".join(l for l in direction.splitlines()
                             if not l.startswith(("Emotion arc", "Director:")))
            try:
                parts = []
                for i, (phrase, emotion) in enumerate(spans, 1):
                    cue = f"Phrase {i} of {len(spans)} of one continuous line; play it {emotion}."
                    parts.append(perform_line(phrase, voice, "\n".join(filter(None, [base, cue])), emotion))
                audio = join_phrases(parts, [e for _, e in spans])
            except VoiceAIError:
                audio = None  # fall back to one whole-line performance
        if audio is None:
            audio = perform_line(recipe["text"], voice, direction, recipe["emotion"])
        duration = mp3_duration(audio)
    except VoiceAIError as exc:
        raise ProviderFailure(f"Backup voice failed: {exc}") from None
    except ProviderFailure:
        raise ProviderFailure("Backup voice returned unreadable audio.") from None
    return audio, duration


def arc_spans(text, arc):
    """[(phrase, emotion)] when an arc covers the line with 2+ emotions, else []."""
    spans = [(str(a.get("phrase", "")).strip(), str(a.get("emotion", "")).strip())
             for a in arc or [] if str(a.get("phrase", "")).strip()]
    if len(spans) < 2 or len({e for _, e in spans}) < 2:
        return []
    squash = lambda t: re.sub(r"\W+", "", t.lower())  # noqa: E731
    return spans if squash("".join(p for p, _ in spans)) == squash(text) else []


# gpt-audio normalises every response to the same loudness, so a shout comes
# back as loud as a murmur. Re-apply the dynamics an arc implies (dB).
EMOTION_GAIN_DB = {"panic": 4.0, "angry": 4.0, "happy": 1.5, "playful": 1.5, "fear": 0.0,
                   "neutral": 0.0, "bored": -2.0, "calm": -2.0, "gentle": -2.0, "sad": -3.0}


def join_phrases(parts, emotions=None, gap=0.18):
    """Concatenate MP3 phrases with short breaths, trimming edge silence and
    restoring per-emotion loudness; the result is peak-limited."""
    import numpy as np
    from .mixdown import SR, Decoder, encode_mp3
    import tempfile as _tmp

    chunks = []
    for i, data in enumerate(parts):
        with _tmp.NamedTemporaryFile(suffix=".mp3") as f:
            f.write(data)
            f.flush()
            x = Decoder().load(f.name).copy()
        loud = np.flatnonzero(np.abs(x) > 0.01)
        if len(loud):
            x = x[max(0, loud[0] - int(0.03 * SR)): loud[-1] + int(0.06 * SR)]
        if emotions and i < len(emotions):
            x = x * (10 ** (EMOTION_GAIN_DB.get(emotions[i], 0.0) / 20))
        if i:
            chunks.append(np.zeros(int(gap * SR), dtype=np.float32))
        chunks.append(x)
    from .mixdown import finish
    out = np.concatenate(chunks)
    return encode_mp3(finish(out, normalize=float(np.max(np.abs(out))) > 0.95), 128)


# Chatterbox circuit breaker, per provider instance: after a definite failure
# (quota used, credentials missing, request rejected) skip Chatterbox and its
# Sol planning call for a while and render with the backup directly. Saves a
# failing request plus ~400 planning tokens per render while it is down.
_chatterbox_paused: dict[int, tuple[float, str]] = {}


def _chatterbox_pause(provider):
    until, reason = _chatterbox_paused.get(id(provider), (0.0, ""))
    return reason if until > time.time() else ""


def run_one(store, provider, ai=None):
    job = store.next_job()
    if not job:
        return False
    try:
        recipe = json.loads(job["recipe"])
        forced_off = os.getenv("VOICE_RENDERER", "auto").strip().lower() == "openai"
        paused = "" if forced_off else _chatterbox_pause(provider)
        use_chatterbox = not forced_off and not (paused and backup_available())
        if use_chatterbox and ai and recipe["direction_note"].strip():
            try:
                recipe["emotion"] = ai.plan(recipe)
            except Exception as exc:
                raise ProviderFailure(
                    "Direction planning failed before synthesis. "
                    + (
                        str(exc)
                        if isinstance(exc, ProviderFailure)
                        else "Invalid plan."
                    )
                ) from None
            job["recipe"] = json.dumps(recipe)
            with store.connection(True) as db:
                db.execute(
                    "UPDATE jobs SET recipe=? WHERE id=?", (job["recipe"], job["id"])
                )
        engine, note = "chatterbox", ""
        if forced_off:
            primary = ProviderFailure("Chatterbox is switched off (VOICE_RENDERER=openai).")
        elif not use_chatterbox:
            primary = ProviderFailure(paused)
        else:
            primary = None
            try:
                reference = store.reference(recipe["character_id"])
                audio, duration = provider.generate(recipe, reference)
            except ProviderFailure as exc:
                primary = exc
                if not exc.uncertain:
                    wait = float(os.getenv("VOICE_CHATTERBOX_RETRY_SECONDS", "600"))
                    _chatterbox_paused[id(provider)] = (time.time() + wait, str(exc))
        if primary is not None:
            # Fall back only when Chatterbox definitely produced nothing; an
            # uncertain dispatch may have been generated and billed already.
            if primary.uncertain or not backup_available():
                raise primary
            try:
                audio, duration = render_backup(store, recipe)
            except ProviderFailure as backup_exc:
                raise ProviderFailure(f"Chatterbox: {primary} {backup_exc}"[:500]) from None
            engine = "openai"
            note = f"Rendered with the OpenAI backup voice. Chatterbox: {primary}"[:500]
        take = store.finish(job, audio, duration, auto_review=bool(ai), engine=engine, message=note)
    except Exception as exc:  # noqa: BLE001 -- the worker boundary must preserve unknown dispatch outcomes.
        uncertain = not isinstance(exc, ProviderFailure) or exc.uncertain
        message = (
            str(exc)
            if isinstance(exc, ProviderFailure)
            else "Render interrupted. Check the provider before retrying."
        )
        with store.connection(True) as db:
            db.execute(
                "UPDATE jobs SET state=?,message=? WHERE id=?",
                ("uncertain" if uncertain else "failed", message, job["id"]),
            )
    else:
        if ai:
            review(store, take, ai)
    return True


def run_one_sound(store, provider, ai=None):
    job = store.next_sound_job()
    if not job:
        return False
    try:
        recipe = json.loads(job["recipe"])
        prompt, compiler = compile_prompt(recipe, ai)
        audio, _, metadata = provider.generate(recipe, prompt)
        store.finish_sound_job(job, audio, metadata, prompt, compiler)
    except Exception as exc:  # provider boundary: preserve uncertain dispatches
        uncertain = not isinstance(exc, (SoundProviderFailure, ValueError)) or getattr(
            exc, "uncertain", False
        )
        message = (
            str(exc)
            if isinstance(exc, (SoundProviderFailure, ValueError))
            else "Sound generation was interrupted. Check provider history before retrying."
        )
        store.fail_sound_job(job["id"], message, uncertain)
    return True


def build_app(directory=None, provider=None, live=None, sound_provider=None):
    directory = Path(directory or os.getenv("STUDIO_DATA_DIR", ROOT / ".data"))
    enabled = live if live is not None else os.getenv("VOICE_ENABLE_GENERATION") == "1"
    sound_enabled = sound_provider is not None or sound_generation_available()
    allowed_hosts = {
        host.strip().casefold()
        for host in os.getenv("STUDIO_ALLOWED_HOSTS", "127.0.0.1,localhost,::1").split(",")
        if host.strip()
    }

    @asynccontextmanager
    async def lifespan(app):
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / "worker.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError(
                    "This studio data directory is already in use by another "
                    "Voice Studio server. Stop that server before starting a new one."
                ) from exc
            auth = AuthStore(directory)
            app.state.auth = auth
            app.state.mailer = Mailer.from_environment()
            app.state.stores = {}
            for user in auth.users():
                store = Store(auth.workspace(user))
                app.state.stores[user["id"]] = store
                with store.connection(True) as db:
                    db.execute(
                        "UPDATE jobs SET state='uncertain',message='Server restarted during dispatch. Check provider history.' WHERE state='running'"
                    )
                    if not enabled:
                        db.execute(
                            "UPDATE jobs SET state='failed',message='Live generation disabled before dispatch.' WHERE state='queued'"
                        )
                    db.execute(
                        "UPDATE reviews SET status='failed',error='Review interrupted by restart.' WHERE status IN ('pending','running')"
                    )
                    db.execute(
                        "UPDATE sound_jobs SET state='uncertain',message='Server restarted during provider dispatch. Check provider history.' WHERE state='running'"
                    )
                    if not sound_enabled:
                        db.execute(
                            "UPDATE sound_jobs SET state='failed',message='AI sound generation is not configured on this server.' WHERE state='queued'"
                        )
            stop = threading.Event()
            engine = provider or VoiceDirector()
            sound_engine = sound_provider or (SoundDirector() if sound_enabled else None)

            def loop():
                while not stop.is_set():
                    worked = False
                    for account_store in list(app.state.stores.values()):
                        worked = run_one(
                            account_store,
                            engine,
                            OpenAIReview() if os.getenv("OPENAI_API_KEY") else None,
                        ) or worked
                    if not worked:
                        stop.wait(0.4)

            worker = threading.Thread(target=loop, daemon=True)
            def sound_loop():
                while not stop.is_set():
                    worked = False
                    for account_store in list(app.state.stores.values()):
                        worked = run_one_sound(
                            account_store,
                            sound_engine,
                            OpenAIReview() if os.getenv("OPENAI_API_KEY") else None,
                        ) or worked
                    if not worked:
                        stop.wait(0.5)

            sound_worker = threading.Thread(target=sound_loop, daemon=True)
            if enabled:
                worker.start()
            if sound_enabled:
                sound_worker.start()
            try:
                yield
            finally:
                stop.set()
                if enabled:
                    worker.join()
                if sound_enabled:
                    sound_worker.join()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)

    def user_store(user):
        store = app.state.stores.get(user["id"])
        if store is None:
            store = Store(app.state.auth.workspace(user))
            app.state.stores[user["id"]] = store
        return store

    def account_store(req: Request):
        access = getattr(req.state, "access", None)
        return user_store(access["owner"] if access else req.state.user)

    def request_access(req: Request):
        access = getattr(req.state, "access", None)
        return access or app.state.auth.collaboration_access(req.state.user, None)

    def project_catalog(user):
        own_store = user_store(user)
        with own_store.connection() as db:
            projects = [
                {**dict(row), "context": "", "role": "owner", "shared": False,
                 "owner_id": user["id"], "owner_name": user["display_name"]}
                for row in db.execute("SELECT * FROM projects ORDER BY rowid")
            ]
        for membership in app.state.auth.memberships(user["id"]):
            owner = app.state.auth.user(membership["owner_id"])
            store = user_store(owner)
            with store.connection() as db:
                row = db.execute(
                    "SELECT * FROM projects WHERE id=?", (membership["project_id"],)
                ).fetchone()
            if row:
                projects.append({
                    **dict(row), "context": membership["id"],
                    "role": membership["role"], "shared": True,
                    "owner_id": membership["owner_id"],
                    "owner_name": membership["owner_name"],
                })
        return projects

    @app.middleware("http")
    async def security(req: Request, call_next):
        if req.url.path == "/api/health" and req.method in ("GET", "HEAD"):
            # Liveness for container health checks. Reveals nothing and is
            # answered before the host allowlist so probes on 127.0.0.1 work.
            ready = getattr(app.state, "auth", None) is not None
            return JSONResponse({"status": "ok" if ready else "starting"}, 200 if ready else 503)
        host = req.url.hostname
        if not host or host.casefold() not in allowed_hosts:
            return JSONResponse({"detail": "This host is not trusted by Voice Studio."}, 403)
        origin = req.headers.get("origin")
        if req.method not in ("GET", "HEAD", "OPTIONS") and origin:
            parsed = urlsplit(origin)
            # Same origin, or an explicitly trusted hostname (a TLS-terminating
            # proxy may forward a different Host than the browser's Origin).
            if parsed.netloc != req.headers.get("host") and (
                (parsed.hostname or "").casefold() not in allowed_hosts
            ):
                return JSONResponse({"detail": "Cross-origin write refused."}, 403)
        token = req.cookies.get(SESSION_COOKIE)
        session = app.state.auth.authenticate(token)
        req.state.user = session["user"] if session else None
        req.state.csrf = session["csrf"] if session else None
        public = {
            "/api/auth/session",
            "/api/auth/register",
            "/api/auth/login",
            "/api/auth/recover",
            "/api/auth/request-password-reset",
        }
        if req.url.path.startswith("/api/") and req.url.path not in public:
            if not session:
                return JSONResponse({"detail": "Sign in to continue."}, 401)
            if req.method not in ("GET", "HEAD", "OPTIONS") and not hmac.compare_digest(
                req.headers.get("x-csrf-token", ""), session["csrf"]
            ):
                return JSONResponse({"detail": "Security token expired. Refresh and try again."}, 403)
            try:
                req.state.access = app.state.auth.collaboration_access(
                    session["user"], req.query_params.get("context")
                )
            except Problem as exc:
                return JSONResponse({"detail": str(exc)}, exc.status)
            access = req.state.access
            if access["shared"]:
                if req.method not in ("GET", "HEAD", "OPTIONS") and access["role"] == "viewer":
                    return JSONResponse({"detail": "Viewer access is read-only."}, 403)
                path = req.url.path
                if req.method not in ("GET", "HEAD", "OPTIONS") and (
                    path == "/api/projects"
                    or path.startswith("/api/characters")
                    or path in {"/api/sounds", "/api/sound-generations", "/api/soundscapes/upload"}
                    or (path.startswith("/api/sounds/") and path.endswith("/archive"))
                ):
                    return JSONResponse(
                        {"detail": "Project collaborators cannot change the owner’s reusable libraries."}, 403
                    )
                match = re.match(r"^/api/(scenes|lines|takes|exports)/([^/]+)", path)
                if match:
                    resource = {"scenes": "scene", "lines": "line", "takes": "take",
                                "exports": "export"}[match.group(1)]
                    actual = account_store(req).resource_project(resource, match.group(2))
                    if actual and actual != access["project"]:
                        return JSONResponse({"detail": "That item belongs to another project."}, 403)
                sound_match = re.match(
                    r"^/api/(?:sounds|music|soundscapes/(?:ambience|foley))/([^/]+)", path
                )
                if sound_match:
                    actual = account_store(req).resource_project("sound", sound_match.group(1))
                    if actual and actual != access["project"]:
                        return JSONResponse({"detail": "That sound belongs to another project."}, 403)
                cast_match = re.match(r"^/api/cast/([^/]+)/audio$", path)
                if cast_match and not account_store(req).voice_available_for_project(
                    cast_match.group(1), access["project"]
                ):
                    return JSONResponse({"detail": "That voice is unavailable in this project."}, 403)
                if path.startswith("/api/images/"):
                    return JSONResponse({"detail": "Character artwork is owner-managed."}, 403)
        response = await call_next(req)
        response.headers["Cache-Control"] = "no-store" if req.url.path.startswith("/api/") else "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        )
        return response

    @app.exception_handler(Problem)
    async def problem(req, exc):
        return JSONResponse({"detail": str(exc)}, exc.status)

    def set_session(response, token, seconds):
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=seconds,
            httponly=True,
            secure=cookie_secure(),
            samesite="strict",
            path="/",
        )

    @app.get("/api/auth/session")
    def auth_session(req: Request):
        if not req.state.user:
            return {"user": None, "csrf": None}
        return {"user": req.state.user, "csrf": req.state.csrf}

    @app.post("/api/auth/register", status_code=201)
    def register(data: Register, tasks: BackgroundTasks):
        user, recovery_code = app.state.auth.register(
            data.display_name, data.email, data.password
        )
        app.state.stores[user["id"]] = Store(app.state.auth.workspace(user))
        token, csrf, seconds, user = app.state.auth.create_session(user["id"], False)
        response = JSONResponse(
            {"user": user, "csrf": csrf, "recovery_code": recovery_code}, 201
        )
        set_session(response, token, seconds)
        if app.state.mailer:
            tasks.add_task(app.state.mailer.send_welcome, user)
        return response

    @app.post("/api/auth/login")
    def login(data: Login):
        token, csrf, seconds, user = app.state.auth.login(
            data.email, data.password, data.remember
        )
        response = JSONResponse({"user": user, "csrf": csrf})
        set_session(response, token, seconds)
        return response

    @app.post("/api/auth/recover")
    def recover(data: Recover):
        if data.recovery_code.strip().isdigit() and len(data.recovery_code.strip()) == 6:
            token, csrf, seconds, user, recovery_code = app.state.auth.recover_with_email_code(
                data.email, data.recovery_code, data.new_password
            )
        else:
            token, csrf, seconds, user, recovery_code = app.state.auth.recover(
                data.email, data.recovery_code, data.new_password
            )
        response = JSONResponse(
            {"user": user, "csrf": csrf, "recovery_code": recovery_code}
        )
        set_session(response, token, seconds)
        return response

    @app.post("/api/auth/request-password-reset")
    def request_password_reset(data: ResetRequest, tasks: BackgroundTasks):
        if not app.state.mailer:
            raise Problem(409, "Email delivery is not configured on this server.")
        user, code = app.state.auth.request_password_reset(data.email)
        if user and code:
            tasks.add_task(app.state.mailer.send_password_reset, user, code)
        return {"sent": True, "message": "If that email has an account, a reset code is on its way."}

    @app.post("/api/auth/logout")
    def logout(req: Request):
        app.state.auth.logout(req.cookies.get(SESSION_COOKIE))
        response = JSONResponse({"signed_out": True})
        response.delete_cookie(SESSION_COOKIE, path="/", samesite="strict")
        return response

    @app.get("/api/studio")
    def state(req: Request):
        access = request_access(req)
        store = account_store(req)
        current = (
            store.project_state(access["project"])
            if access["shared"] else store.state()
        )
        return {
            **current,
            "projects": project_catalog(req.state.user),
            "collaboration": {
                "context": access["context"], "role": access["role"],
                "shared": access["shared"], "project": access["project"],
                "owner": {
                    "id": access["owner"]["id"],
                    "display_name": access["owner"]["display_name"],
                },
            },
            "presets": PRESETS,
            "generation_enabled": enabled,
            "ai_enabled": bool(os.getenv("OPENAI_API_KEY")),
            "sound_generation": {
                "enabled": sound_enabled,
                "provider": "ElevenLabs" if sound_enabled else "",
                "sfx_model": SFX_MODEL,
                "music_model": MUSIC_MODEL,
                "prompt_optimizer": bool(os.getenv("OPENAI_API_KEY")),
            },
            "composite_lead_in": COMPOSITE_LEAD_IN,
        }

    @app.post("/api/projects", status_code=201)
    def create_project(req: Request, data: ProjectCreate):
        pid = account_store(req).create_project(data.title, data.kind, data.description)
        return {
            "id": pid,
            "title": data.title.strip(),
            "kind": (data.kind or "film").strip().lower(),
            "description": data.description.strip(),
        }

    @app.get("/api/projects")
    def list_projects(req: Request):
        return project_catalog(req.state.user)

    def require_project(req: Request, project: str, owner_only=False):
        access = request_access(req)
        if access["shared"]:
            if access["project"] != project:
                raise Problem(403, "That project is outside this collaboration.")
            if owner_only:
                raise Problem(403, "Only the project owner can manage collaborators.")
        elif account_store(req).resource_project("project", project) != project:
            raise Problem(404, "Project not found.")
        return access

    @app.get("/api/projects/{project}/members")
    def project_members(req: Request, project: str):
        access = require_project(req, project)
        return {
            "owner": {
                "id": access["owner"]["id"],
                "display_name": access["owner"]["display_name"],
                "email": access["owner"]["email"],
            },
            "members": app.state.auth.project_collaborators(access["owner"]["id"], project),
            "can_manage": access["role"] == "owner",
        }

    @app.post("/api/projects/{project}/members", status_code=201)
    def invite_project_member(req: Request, project: str, data: CollaboratorInvite,
                              tasks: BackgroundTasks):
        access = require_project(req, project, owner_only=True)
        with account_store(req).connection() as db:
            row = db.execute("SELECT title FROM projects WHERE id=?", (project,)).fetchone()
        if not row:
            raise Problem(404, "Project not found.")
        result = app.state.auth.invite_project(req.state.user, project, data.email, data.role)
        if app.state.mailer:
            tasks.add_task(
                app.state.mailer.send_project_invite, result["email"], result["display_name"],
                req.state.user["display_name"], row["title"], result["role"],
            )
            result["email_sent"] = True
        else:
            result["email_sent"] = False
        return result

    @app.put("/api/projects/{project}/members/{access_id}")
    def change_project_member(req: Request, project: str, access_id: str,
                              data: CollaboratorRole):
        require_project(req, project, owner_only=True)
        app.state.auth.update_project_access(
            req.state.user["id"], project, access_id, role=data.role
        )
        return {"saved": True}

    @app.delete("/api/projects/{project}/members/{access_id}")
    def remove_project_member(req: Request, project: str, access_id: str):
        require_project(req, project, owner_only=True)
        app.state.auth.update_project_access(
            req.state.user["id"], project, access_id, remove=True
        )
        return {"removed": True}

    @app.post("/api/scenes", status_code=201)
    def create_scene(req: Request, data: Import):
        access = request_access(req)
        if access["shared"] and data.project != access["project"]:
            raise Problem(403, "Add scenes only to the shared project.")
        return {
            "id": account_store(req).import_scene(
                title=data.title,
                script=data.script,
                voice=data.voice,
                movie=data.movie,
                project=data.project,
                setting=data.setting,
                characters=data.characters,
                ambience=data.ambience,
            )
        }

    @app.post("/api/scenes/{scene}/lines", status_code=201)
    def add_scene_line(req: Request, scene: str, data: LineCreate):
        lid = account_store(req).add_line(
            scene_id=scene,
            speaker=data.speaker,
            text=data.text,
            voice=data.voice,
            emotion=data.emotion,
            line_type=data.line_type,
            music_track=data.music_track,
            seconds=data.seconds,
        )
        return {"id": lid, "saved": True}

    @app.put("/api/scenes/{scene}/reorder")
    def reorder_scene_lines(req: Request, scene: str, data: SceneReorder):
        account_store(req).reorder_lines(scene, data.lines)
        return {"saved": True}

    @app.put("/api/lines/{line}/move")
    def move_line_endpoint(req: Request, line: str, data: LineMove):
        account_store(req).move_line(line, data.direction)
        return {"saved": True}

    @app.delete("/api/lines/{line}")
    def delete_line_endpoint(req: Request, line: str):
        account_store(req).delete_line(line)
        return {"deleted": True}

    @app.post("/api/scenes/{scene}/master-composite")
    def render_scene_master_endpoint(req: Request, scene: str):
        store = account_store(req)
        filename, duration = store.render_scene_master(scene)
        return {"composite": filename, "duration": duration}

    @app.get("/api/scenes/{scene}/master-audio")
    def stream_scene_master_audio(req: Request, scene: str, format: str = "wav"):
        store = account_store(req)
        path = store.scene_master_media(scene, format)
        return FileResponse(
            path,
            media_type="audio/mpeg" if format == "mp3" else "audio/wav",
            filename=f"scene_{scene}_master.{format}",
        )

    @app.post("/api/exports", status_code=201)
    def create_export(req: Request, data: ExportRequest):
        require_project(req, data.project)
        opts = data.options
        return account_store(req).create_export(
            data.project,
            data.scenes,
            fmt=data.format,
            bitrate=data.bitrate,
            opts=MixOptions(
                ambience=opts.ambience, foley=opts.foley, music=opts.music,
                line_gap=opts.line_gap, scene_gap=opts.scene_gap, normalize=opts.normalize,
            ),
            approved_only=data.approved_only,
            title=data.title,
            package=data.package,
        )

    @app.get("/api/exports/{export}/package")
    def export_package(req: Request, export: str):
        path, name = account_store(req).export_package(export)
        return FileResponse(path, media_type="application/zip", filename=name)

    @app.get("/api/characters/export")
    def export_character_voices(req: Request, collection: str = "*", character: str = ""):
        """ZIP of character voices visible here: one character (all its
        versions) or the casting version of every character in a collection."""
        access = request_access(req)
        store = account_store(req)
        state = store.project_state(access["project"]) if access["shared"] else store.state()
        versions = [v for v in state["versions"] if not v.get("archived")]
        if character:
            chosen = sorted((v for v in versions if v["character"] == character), key=lambda v: v["version"])
            label = chosen[0]["name"] if chosen else "character"
        else:
            chosen = [v for v in versions if v["active"] and (
                collection == "*" or (v.get("movie") or "").casefold() == collection.casefold())]
            chosen.sort(key=lambda v: (v.get("movie") or "", v.get("name") or ""))
            label = "all" if collection == "*" else (collection or "independent")
        if not chosen:
            raise Problem(404, "No character voices to export here.")
        data = store.voices_package(chosen, all_versions=bool(character))
        slug = re.sub(r"[^A-Za-z0-9]+", "_", f"{label}_voices").strip("_")[:80]
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{slug}.zip"'})

    @app.get("/api/exports/{export}/audio")
    def export_audio(req: Request, export: str, download: int = 0):
        path, media_type, name = account_store(req).export_file(export)
        return FileResponse(
            path, media_type=media_type, filename=name,
            content_disposition_type="attachment" if download else "inline",
        )

    @app.delete("/api/exports/{export}")
    def delete_export(req: Request, export: str):
        account_store(req).delete_export(export)
        return {"deleted": True}

    @app.get("/api/music/{preset}/audio")
    def stream_music_preset(req: Request, preset: str, custom: str = ""):
        store = account_store(req)
        path = store.resolve_music_path(preset, custom)
        if not path.is_file():
            raise Problem(404, "Music preset not found.")
        return FileResponse(path, media_type="audio/wav")

    @app.post("/api/characters/predict-voice")
    def predict_voice_endpoint(
        req: Request,
        role: str = Form(""),
        personality: str = Form(""),
        look: str = Form(""),
        movie: str = Form(""),
        name: str = Form(""),
        image: UploadFile | None = File(None),
    ):
        store = account_store(req)
        image_bytes = None
        image_type = None
        saved_filename = ""
        if image and image.filename:
            content = image.file.read(10 * 1024 * 1024 + 1)
            if len(content) > 10 * 1024 * 1024:
                raise Problem(422, "Character image must be under 10 MiB.")
            ext = Path(image.filename).suffix.lstrip(".").lower()
            if ext in ("jpg", "jpeg"):
                image_type = "jpeg"
            elif ext == "png":
                image_type = "png"
            elif ext == "webp":
                image_type = "webp"
            else:
                raise Problem(422, "Please upload a JPG, PNG, or WebP image.")
            image_bytes = content
            saved_filename = store.save_image(content, "jpg" if ext == "jpeg" else ext)

        prediction = ai_predict_voice(
            role=role,
            personality=personality,
            look=look,
            movie=movie,
            character_name=name,
            image_bytes=image_bytes,
            image_type=image_type,
        )
        if saved_filename:
            prediction["image"] = saved_filename
            prediction["image_url"] = f"/api/images/{saved_filename}"
        return prediction

    @app.post("/api/characters/reference-voice")
    def reference_voice_endpoint(req: Request, data: ReferenceVoice):
        """Generate a character-specific reference clip (WAV) with an AI voice."""
        try:
            wav = generate_reference(data.model_dump())
        except VoiceAIError as exc:
            raise Problem(502, str(exc)) from None
        return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    @app.get("/api/images/{filename}")
    def get_image(req: Request, filename: str):
        store = account_store(req)
        path = store.image_path(filename)
        ext = path.suffix.lower()
        media_type = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png" if ext == ".png" else "image/webp"
        return FileResponse(path, media_type=media_type)

    @app.post("/api/characters", status_code=201)
    @app.post("/api/characters/{character}/versions", status_code=201)
    def character_version(req: Request, profile: str = Form(max_length=8000),
                          reference: UploadFile | None = File(None),
                          image: UploadFile | None = File(None),
                          character: str | None = None):
        try:
            draft = VoiceProfile.model_validate_json(profile)
        except ValidationError as exc:
            error = exc.errors(include_input=False)[0]
            raise Problem(422, f"Check {'.'.join(map(str, error['loc'])) or 'voice details'}: {error['msg']}") from None
        if image and image.filename and not draft.image:
            img_data = image.file.read(10 * 1024 * 1024 + 1)
            if len(img_data) <= 10 * 1024 * 1024:
                ext = Path(image.filename).suffix.lstrip(".").lower()
                if ext in ("jpg", "jpeg", "png", "webp"):
                    draft.image = account_store(req).save_image(img_data, "jpg" if ext == "jpeg" else ext)
        audio = reference.file.read(REFERENCE_LIMIT + 1) if reference else None
        return save_version(account_store(req), draft, audio, character)

    @app.put("/api/characters/{character}/casting/{version}")
    def choose_character(req: Request, character: str, version: str):
        select_version(account_store(req), character, version)
        return {"saved": True}

    @app.put("/api/characters/{character}/archive")
    def archive_character(req: Request, character: str, data: Archive):
        set_archived(account_store(req), character, data.archived)
        return {"saved": True}

    @app.put("/api/lines/{line}/direction")
    def update(req: Request, line: str, data: Direction):
        account_store(req).direct(
            line,
            data.revision,
            data.note,
            data.voice,
            data.emotion,
            data.emotion_arc,
            data.foley,
            data.ambience,
        )
        return {"saved": True}

    @app.put("/api/scenes/{scene}/ambience")
    def update_scene_ambience(req: Request, scene: str, data: SceneAmbience):
        account_store(req).save_scene_ambience(scene, data.model_dump())
        return {"saved": True}

    @app.post("/api/lines/{line}/predict-emotion-arc")
    def predict_arc_endpoint(req: Request, line: str):
        store = account_store(req)
        with store.connection() as db:
            row = db.execute("SELECT text, emotion FROM lines WHERE id=?", (line,)).fetchone()
            if not row:
                raise Problem(404, "Line not found.")
        from .emotion_director import predict_emotion_arc
        spans = predict_emotion_arc(row["text"], row["emotion"] or "neutral")
        return {"spans": spans}

    @app.get("/api/soundscapes/ambience/{preset}/audio")
    def stream_ambience(req: Request, preset: str, custom: str = ""):
        store = account_store(req)
        path = store.resolve_soundscape_path(preset, custom)
        if not path.is_file():
            raise Problem(404, "Ambience audio not found.")
        return FileResponse(path, media_type="audio/wav")

    @app.get("/api/soundscapes/foley/{preset}/audio")
    def stream_foley(req: Request, preset: str, custom: str = ""):
        store = account_store(req)
        path = store.resolve_foley_path(preset, custom)
        if not path.is_file():
            raise Problem(404, "Foley audio not found.")
        return FileResponse(path, media_type="audio/wav")

    @app.post("/api/sounds", status_code=201)
    def create_sound_asset(
        req: Request,
        name: str = Form(..., min_length=1, max_length=100),
        category: str = Form("Custom", max_length=60),
        kind: str = Form("foley"),
        description: str = Form("", max_length=500),
        project: str = Form(""),
        source: str = Form("upload"),
        file: UploadFile = File(...),
    ):
        if source not in {"upload", "recording"}:
            raise Problem(422, "Sound source must be an upload or an in-app recording.")
        data = file.file.read(50 * 1024 * 1024 + 1)
        if len(data) > 50 * 1024 * 1024:
            raise Problem(422, "Audio file must be under 50 MiB.")
        ext = Path(file.filename or "sound.wav").suffix.lstrip(".").lower()
        return account_store(req).save_custom_sound(
            data, name, category, kind, ext, description, project, source=source
        )

    @app.post("/api/sound-generations", status_code=202)
    def create_sound_generation(req: Request, data: SoundGeneration):
        if not sound_enabled:
            raise Problem(
                409,
                "AI sound generation is not configured. Add ELEVENLABS_API_KEY on the server and restart it.",
            )
        if data.kind == "music":
            if data.duration is not None and data.duration < 3:
                raise Problem(422, "Music must be at least 3 seconds long.")
        elif data.duration is not None and data.duration > 30:
            raise Problem(422, "Sound effects and ambience can be up to 30 seconds; use looping for longer beds.")
        recipe = data.model_dump(mode="json")
        job = account_store(req).enqueue_sound(recipe)
        return {"id": job, "state": "queued", "message": "Sound generation queued."}

    @app.get("/api/sounds/{sound}/audio")
    def stream_sound_asset(req: Request, sound: str):
        path = account_store(req).custom_sound_path(sound)
        if not path:
            raise Problem(404, "Sound not found.")
        media_types = {
            ".wav": "audio/wav", ".mp3": "audio/mpeg",
            ".m4a": "audio/mp4", ".ogg": "audio/ogg",
        }
        return FileResponse(path, media_type=media_types.get(path.suffix.lower(), "application/octet-stream"))

    @app.put("/api/sounds/{sound}/archive")
    def archive_sound_asset(req: Request, sound: str, data: Archive):
        account_store(req).archive_custom_sound(sound, data.archived)
        return {"saved": True}

    @app.post("/api/soundscapes/upload", status_code=201)
    def upload_custom_sound(
        req: Request,
        name: str = Form(...),
        category: str = Form("Custom"),
        kind: str = Form("foley"),
        file: UploadFile = File(...),
    ):
        store = account_store(req)
        data = file.file.read(15 * 1024 * 1024 + 1)
        if len(data) > 15 * 1024 * 1024:
            raise Problem(422, "Audio file must be under 15 MiB.")
        ext = Path(file.filename or "sound.wav").suffix.lstrip(".").lower()
        if ext not in ("wav", "mp3", "m4a", "ogg"):
            raise Problem(422, "Please upload a WAV, MP3, M4A, or OGG file.")
        return store.save_custom_sound(data, name, category, kind, ext)

    @app.post("/api/lines/{line}/composite")
    def render_composite_endpoint(req: Request, line: str, take: str | None = None):
        store = account_store(req)
        access = request_access(req)
        if access["shared"] and take:
            take_project = store.resource_project("take", take)
            if take_project and take_project != access["project"]:
                raise Problem(403, "That take belongs to another project.")
        filename, duration = store.render_master_composite(line, take)
        return {"composite": filename, "duration": duration}

    @app.get("/api/lines/{line}/composite-audio")
    def get_line_composite_audio(req: Request, line: str):
        store = account_store(req)
        with store.connection() as db:
            line_row = db.execute("SELECT approved FROM lines WHERE id=?", (line,)).fetchone()
            take_id = line_row["approved"] if line_row else None
            if not take_id:
                last_take = db.execute("SELECT id FROM takes WHERE line=? ORDER BY rowid DESC LIMIT 1", (line,)).fetchone()
                take_id = last_take["id"] if last_take else None
        if not take_id:
            raise Problem(404, "No take available to play composite.")
        path = store.composite_media(take_id)
        return FileResponse(path, media_type="audio/wav", filename=f"{line}_master_scene.wav")

    @app.get("/api/takes/{take}/composite-audio")
    def get_take_composite_audio(req: Request, take: str):
        store = account_store(req)
        path = store.composite_media(take)
        return FileResponse(path, media_type="audio/wav", filename=f"{take}_master_scene.wav")

    @app.put("/api/lines/{line}/approval")
    def approve(req: Request, line: str, data: Approval):
        account_store(req).approve(line, data.revision, data.take, data.previous)
        return {"saved": True}

    @app.post("/api/lines/{line}/renders", status_code=202)
    def render(req: Request, line: str, data: Render):
        return {
            "id": account_store(req).enqueue(
                line, data.revision, str(data.request_key), enabled
            )
        }

    @app.post("/api/takes/{take}/markers", status_code=201)
    def mark(req: Request, take: str, data: Marker):
        with account_store(req).connection(True) as db:
            row = db.execute(
                "SELECT duration FROM takes WHERE id=?", (take,)
            ).fetchone()
            if not row:
                raise Problem(404, "Take not found.")
            if (
                not data.note.strip()
                or not data.start < data.end <= row["duration"] + 0.01
            ):
                raise Problem(
                    422, "Choose an interval inside the take and describe the issue."
                )
            db.execute(
                'INSERT INTO markers(take,start,"end",phrase,note) VALUES(?,?,?,?,?)',
                (take, data.start, data.end, data.phrase.strip(), data.note.strip()),
            )
        return {"saved": True}

    @app.delete("/api/takes/{take}/markers/{marker}")
    def unmark(req: Request, take: str, marker: int):
        account_store(req).delete_marker(take, marker)
        return {"deleted": True}

    @app.post("/api/takes/{take}/review")
    def request_review(req: Request, take: str):
        if not os.getenv("OPENAI_API_KEY"):
            raise Problem(409, "Configure OPENAI_API_KEY on the server.")
        review(account_store(req), take, OpenAIReview())
        return {"take": take}

    @app.get("/api/takes/{take}/audio")
    def audio(req: Request, take: str, download: str = ""):
        path = account_store(req).media(take)
        if download:
            name = re.sub(r"[^A-Za-z0-9]+", "_", download).strip("_")[:80] or "take"
            return FileResponse(path, media_type="audio/mpeg", filename=f"{name}{path.suffix}")
        return FileResponse(path, media_type="audio/mpeg")

    @app.get("/api/lines/{line}/download")
    def download(req: Request, line: str):
        store = account_store(req)
        with store.connection() as db:
            row = db.execute(
                "SELECT approved FROM lines WHERE id=?", (line,)
            ).fetchone()
            if not row or not row[0]:
                raise Problem(409, "Approve a take to download this line.")
        return FileResponse(
            store.media(row[0]),
            media_type="audio/mpeg",
            filename=line + ".mp3",
        )

    @app.get("/api/cast/{voice}/audio")
    def cast_audio(req: Request, voice: str, download: str = ""):
        path = account_store(req).reference(voice)
        media = "audio/wav" if path.suffix == ".wav" else "audio/mpeg"
        if download:
            name = re.sub(r"[^A-Za-z0-9]+", "_", download).strip("_")[:80] or "voice"
            return FileResponse(path, media_type=media, filename=f"{name}{path.suffix}")
        return FileResponse(path, media_type=media)

    dist = ROOT / "frontend/dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="studio")
    return app


app = build_app()
