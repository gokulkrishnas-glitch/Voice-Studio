import hashlib
import io
import json
import os
import re
import sqlite3
import time
import uuid
import wave
from contextlib import contextmanager
from pathlib import Path

from mutagen import File as MutagenFile

from .db import open_database

from .emotion_director import compile_chatterbox_direction
from .provider import PRESETS, mp3_duration
from .mixdown import (
    SR,
    Decoder,
    MixError,
    MixOptions,
    encode_mp3,
    encode_wav,
    finish,
    fingerprint,
    render_program,
    render_scene,
)
from .soundscapes import (
    COMPOSITE_LEAD_IN,
    FOLEY_PRESETS,
    MUSIC_PRESETS,
    SOUNDSCAPE_PRESETS,
    ensure_sound_assets,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/wolf"
SAMPLE_MOVIE = "The Boy Who Cried Wolf"
CAST = {
    "Theo": "Young · Quick and cheeky",
    "Mara": "Elder · Warm and unhurried",
    "Ben": "Blacksmith · Deep and gruff",
}


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def identifier():
    return uuid.uuid4().hex


class Store:
    def __init__(self, directory):
        self.root = Path(directory)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "media").mkdir(exist_ok=True)
        (self.root / "images").mkdir(exist_ok=True)
        (self.root / "sounds").mkdir(exist_ok=True)
        (self.root / "exports").mkdir(exist_ok=True)
        ensure_sound_assets(ROOT)
        self.path = self.root / "studio.sqlite3"
        self.db = open_database(self.root, "studio.sqlite3", tenant=True)
        if self.db.dialect == "sqlite":
            self._sqlite_schema()
        with self.connection(True) as db:
            if not db.execute("SELECT 1 FROM scenes LIMIT 1").fetchone():
                self.seed(db)
            self.ensure_projects(db)
            self._sanitize(db)

    def _sqlite_schema(self):
        """Local-development schema. PostgreSQL uses backend/migrations/."""
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS markers(id INTEGER PRIMARY KEY, take TEXT REFERENCES takes, start REAL, end REAL, phrase TEXT, note TEXT);
                CREATE TABLE IF NOT EXISTS reviews(take TEXT PRIMARY KEY REFERENCES takes,status TEXT,transcript TEXT DEFAULT '',listening TEXT DEFAULT '',findings TEXT DEFAULT '[]',error TEXT DEFAULT '',words TEXT DEFAULT '[]');
                CREATE TABLE IF NOT EXISTS scenes(id TEXT PRIMARY KEY,title TEXT,setting TEXT,ambience TEXT DEFAULT '',characters TEXT DEFAULT '[]',composite_media TEXT DEFAULT '');
                CREATE TABLE IF NOT EXISTS lines(id TEXT PRIMARY KEY,scene TEXT REFERENCES scenes,shot TEXT,speaker TEXT,
                    text TEXT,voice TEXT,note TEXT,emotion TEXT,seconds REAL,revision INTEGER DEFAULT 1,approved TEXT,
                    emotion_arc TEXT DEFAULT '[]',ambience TEXT DEFAULT '',foley TEXT DEFAULT '[]',
                    line_type TEXT DEFAULT 'dialogue',sort_order INTEGER DEFAULT 0,music_track TEXT DEFAULT '');
                CREATE TABLE IF NOT EXISTS takes(id TEXT PRIMARY KEY,line TEXT REFERENCES lines,revision INTEGER,
                    source TEXT,media TEXT,duration REAL,note TEXT,voice TEXT,emotion TEXT,composite_media TEXT DEFAULT '');
                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,line TEXT REFERENCES lines,revision INTEGER,
                    recipe TEXT,state TEXT,message TEXT DEFAULT '', take TEXT);
                CREATE TABLE IF NOT EXISTS scene_movies(scene TEXT PRIMARY KEY REFERENCES scenes, movie TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS projects(
                    id TEXT PRIMARY KEY, title TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    kind TEXT NOT NULL, description TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS scene_projects(
                    scene TEXT PRIMARY KEY REFERENCES scenes, project TEXT NOT NULL REFERENCES projects);
                CREATE TABLE IF NOT EXISTS characters(id TEXT PRIMARY KEY, active TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS archived_characters(character TEXT PRIMARY KEY REFERENCES characters);
                CREATE TABLE IF NOT EXISTS voice_versions(
                    id TEXT PRIMARY KEY, character TEXT NOT NULL REFERENCES characters, version INTEGER NOT NULL,
                    profile TEXT NOT NULL, reference TEXT NOT NULL, UNIQUE(character,version));
                CREATE TABLE IF NOT EXISTS custom_sounds(
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
                    category TEXT NOT NULL, filename TEXT NOT NULL, created_at REAL NOT NULL,
                    description TEXT NOT NULL DEFAULT '', project TEXT NOT NULL DEFAULT '',
                    duration REAL NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'upload', provider TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '', prompt TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS sound_jobs(
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
                    category TEXT NOT NULL, project TEXT NOT NULL DEFAULT '',
                    recipe TEXT NOT NULL, compiled_prompt TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL, message TEXT NOT NULL DEFAULT '', sound TEXT,
                    provider TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
                    usage TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS sound_jobs_active ON sound_jobs(state, created_at);
                CREATE TABLE IF NOT EXISTS exports(
                    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects,
                    title TEXT NOT NULL, scenes TEXT NOT NULL, format TEXT NOT NULL,
                    options TEXT NOT NULL, filename TEXT NOT NULL, duration REAL NOT NULL,
                    size INTEGER NOT NULL, fingerprint TEXT NOT NULL,
                    cues TEXT NOT NULL DEFAULT '[]', sections TEXT NOT NULL DEFAULT '[]',
                    skipped TEXT NOT NULL DEFAULT '[]', created_at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS exports_project ON exports(project, created_at);
            """)
            for tbl, col, defn in [
                ("scenes", "ambience", "TEXT DEFAULT ''"),
                ("scenes", "characters", "TEXT DEFAULT '[]'"),
                ("scenes", "composite_media", "TEXT DEFAULT ''"),
                ("lines", "emotion_arc", "TEXT DEFAULT '[]'"),
                ("lines", "ambience", "TEXT DEFAULT ''"),
                ("lines", "foley", "TEXT DEFAULT '[]'"),
                ("lines", "line_type", "TEXT DEFAULT 'dialogue'"),
                ("lines", "sort_order", "INTEGER DEFAULT 0"),
                ("lines", "music_track", "TEXT DEFAULT ''"),
                ("takes", "composite_media", "TEXT DEFAULT ''"),
                ("reviews", "words", "TEXT DEFAULT '[]'"),
                ("takes", "engine", "TEXT DEFAULT ''"),
                ("custom_sounds", "description", "TEXT NOT NULL DEFAULT ''"),
                ("custom_sounds", "project", "TEXT NOT NULL DEFAULT ''"),
                ("custom_sounds", "duration", "REAL NOT NULL DEFAULT 0"),
                ("custom_sounds", "archived", "INTEGER NOT NULL DEFAULT 0"),
                ("exports", "package", "TEXT NOT NULL DEFAULT ''"),
                ("custom_sounds", "source", "TEXT NOT NULL DEFAULT 'upload'"),
                ("custom_sounds", "provider", "TEXT NOT NULL DEFAULT ''"),
                ("custom_sounds", "model", "TEXT NOT NULL DEFAULT ''"),
                ("custom_sounds", "prompt", "TEXT NOT NULL DEFAULT ''"),
            ]:
                try:
                    db.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {defn}")
                except sqlite3.OperationalError:
                    pass

    def _sanitize(self, db):
        """Repair character JSON lists and speakers if brackets/quotes slipped in."""
        for row in db.execute("SELECT id, characters FROM scenes WHERE characters IS NOT NULL").fetchall():
            if row["characters"] and ("[" in row["characters"] or '"' in row["characters"]):
                try:
                    parsed = json.loads(row["characters"])
                except ValueError:
                    continue
                if isinstance(parsed, list):
                    cleaned = json.dumps([str(c).strip().strip("[]\"'") for c in parsed if str(c).strip()])
                    if cleaned != row["characters"]:
                        db.execute("UPDATE scenes SET characters=? WHERE id=?", (cleaned, row["id"]))
        for row in db.execute(
            "SELECT id, speaker FROM lines WHERE speaker LIKE '[%' OR speaker LIKE '%]' OR speaker LIKE '%\"%'"
        ).fetchall():
            db.execute("UPDATE lines SET speaker=? WHERE id=?",
                       (row["speaker"].strip().strip("[]\"'"), row["id"]))

    @contextmanager
    def connection(self, write=False):
        with self.db.connection(write) as db:
            yield db

    def seed(self, db):
        default_ambiences = {
            "S01": json.dumps({"type": "forest", "volume": 0.25, "name": "Deep Forest & Woodland Birds"}),
            "S02": json.dumps({"type": "city", "volume": 0.22, "name": "Urban Metropolis Street"}),
            "S03": json.dumps({"type": "forest", "volume": 0.28, "name": "Deep Forest & Woodland Birds"}),
        }
        wolf_cast = json.dumps(list(CAST.keys()))
        for order, scene in enumerate(
            json.loads((FIXTURE / "scene.json").read_text()), 1
        ):
            sid = f"S{order:02}"
            db.execute(
                """INSERT INTO scenes(id,title,setting,ambience,characters,composite_media)
                   VALUES(?,?,?,?,?,?)""",
                (sid, scene["title"], scene["setting"], default_ambiences.get(sid, ""), wolf_cast, ""),
            )
            for n, (shot, speaker, text, note, emotion, seconds) in enumerate(scene["shots"], 1):
                line = shot + "_L01"
                db.execute(
                    """INSERT INTO lines(id,scene,shot,speaker,text,voice,note,emotion,seconds,revision,
                       approved,emotion_arc,ambience,foley,line_type,sort_order,music_track)
                       VALUES(?,?,?,?,?,?,?,?,?,1,NULL,'[]','','[]','dialogue',?,'')""",
                    (line, sid, shot, speaker, text, speaker, note, emotion, seconds, n),
                )
                filename = line + ".mp3"
                audio = (FIXTURE / "audio" / filename).read_bytes()
                db.execute(
                    """INSERT INTO takes(id,line,revision,source,media,duration,note,voice,emotion,composite_media)
                       VALUES(?,?,1,'sample',?,?,?,?,?,'')""",
                    (
                        line + "-sample",
                        line,
                        filename,
                        mp3_duration(audio),
                        note,
                        speaker,
                        emotion,
                    ),
                )

    def ensure_projects(self, db):
        """Migrate existing scene labels into durable projects without losing scenes."""
        rows = db.execute(
            """SELECT s.id,COALESCE(m.movie,?) AS title
            FROM scenes s LEFT JOIN scene_movies m ON m.scene=s.id""",
            (SAMPLE_MOVIE,),
        ).fetchall()
        projects = {
            row["title"].casefold(): row["id"]
            for row in db.execute("SELECT id,title FROM projects")
        }
        for row in rows:
            key = row["title"].casefold()
            if key not in projects:
                project = identifier()
                db.execute(
                    "INSERT INTO projects(id,title,kind,description) VALUES(?,?,?,?)",
                    (project, row["title"], "film", ""),
                )
                projects[key] = project
            db.execute(
                "INSERT OR IGNORE INTO scene_projects(scene,project) VALUES(?,?)",
                (row["id"], projects[key]),
            )

    def state(self):
        with self.connection() as db:
            db.execute("BEGIN")
            state = {
                k: [dict(r) for r in db.execute(query, params)]
                for k, query, params in [
                    ("markers", "SELECT * FROM markers ORDER BY id", ()),
                    ("reviews", "SELECT * FROM reviews", ()),
                    ("projects", "SELECT * FROM projects ORDER BY rowid", ()),
                    ("scenes", """SELECT scenes.*, COALESCE(p.id, '') AS project, COALESCE(p.title, ?) AS movie
                        FROM scenes LEFT JOIN scene_projects sp ON sp.scene=scenes.id
                        LEFT JOIN projects p ON p.id=sp.project ORDER BY scenes.rowid""", (SAMPLE_MOVIE,)),
                    ("lines", "SELECT * FROM lines WHERE scene IS NOT NULL ORDER BY sort_order ASC, rowid ASC", ()),
                    ("takes", "SELECT id,line,revision,source,duration,note,voice,emotion,composite_media,engine FROM takes ORDER BY rowid", ()),
                    ("jobs", "SELECT id,line,state,message,take FROM jobs ORDER BY rowid", ()),
                    ("sound_jobs", """SELECT id,name,kind,category,project,state,message,sound,
                        provider,model,compiled_prompt,created_at FROM sound_jobs ORDER BY rowid DESC""", ()),
                ]
            }
            state["exports"] = [
                self._export_record(row)
                for row in db.execute("SELECT * FROM exports ORDER BY created_at DESC")
            ]
            state["versions"] = [
                {"id": row["id"], "character": row["character"], "version": row["version"],
                 "active": bool(row["active"]), "archived": bool(row["archived"]), **json.loads(row["profile"])}
                for row in db.execute(
                    "SELECT v.*, c.active=v.id AS active, a.character IS NOT NULL AS archived FROM voice_versions v "
                    "JOIN characters c ON c.id=v.character LEFT JOIN archived_characters a ON a.character=c.id ORDER BY v.rowid DESC"
                )
            ]
            state["cast"] = CAST

            # Include built-in and user custom soundscapes, foley, and music
            custom_sounds = [dict(r) for r in db.execute(
                "SELECT * FROM custom_sounds WHERE archived=0 ORDER BY created_at DESC"
            )]
            soundscapes = list(SOUNDSCAPE_PRESETS.values())
            for cs in custom_sounds:
                if cs["kind"] == "ambience":
                    soundscapes.append({
                        "id": cs["id"],
                        "name": cs["name"],
                        "category": cs["category"] or "Custom",
                        "description": cs["description"] or "Reusable atmosphere",
                        "icon": "🎵",
                        "default_volume": 0.25,
                        "custom": cs["filename"],
                        "project": cs["project"],
                    })

            foley_library = list(FOLEY_PRESETS.values())
            for cs in custom_sounds:
                if cs["kind"] == "foley":
                    foley_library.append({
                        "id": cs["id"],
                        "name": cs["name"],
                        "category": cs["category"] or "Custom",
                        "description": cs["description"] or "Reusable sound effect",
                        "icon": "🔊",
                        "default_volume": 0.80,
                        "custom": cs["filename"],
                        "project": cs["project"],
                    })

            state["soundscapes"] = soundscapes
            state["foley"] = foley_library
            music_library = list(MUSIC_PRESETS.values())
            for cs in custom_sounds:
                if cs["kind"] == "music":
                    music_library.append({
                        "id": cs["id"], "name": cs["name"],
                        "category": cs["category"] or "Custom",
                        "description": cs["description"] or "Uploaded score or music cue",
                        "icon": "🎼", "duration": cs["duration"],
                        "custom": cs["filename"], "project": cs["project"],
                    })
            state["music"] = music_library
            state["sounds"] = self._sound_library(custom_sounds)
            return state

    def project_state(self, project_id):
        """Return one project and only its reachable project-scoped records."""
        state = self.state()
        project = next((p for p in state["projects"] if p["id"] == project_id), None)
        if not project:
            raise Problem(404, "Shared project not found.")
        scenes = [scene for scene in state["scenes"] if scene["project"] == project_id]
        scene_ids = {scene["id"] for scene in scenes}
        lines = [line for line in state["lines"] if line["scene"] in scene_ids]
        line_ids = {line["id"] for line in lines}
        takes = [take for take in state["takes"] if take["line"] in line_ids]
        take_ids = {take["id"] for take in takes}
        state.update({
            "projects": [project],
            "scenes": scenes,
            "lines": lines,
            "takes": takes,
            "jobs": [job for job in state["jobs"] if job["line"] in line_ids],
            "sound_jobs": [
                job for job in state.get("sound_jobs", [])
                if not job.get("project") or job.get("project") == project_id
            ],
            "reviews": [row for row in state["reviews"] if row["take"] in take_ids],
            "markers": [row for row in state["markers"] if row["take"] in take_ids],
            "exports": [row for row in state["exports"] if row["project"] == project_id],
            "versions": [
                version for version in state["versions"]
                if not version.get("movie") or version.get("movie", "").casefold() == project["title"].casefold()
            ],
            "sounds": [
                sound for sound in state.get("sounds", [])
                if not sound.get("project") or sound.get("project") == project_id
            ],
        })
        for key in ("soundscapes", "foley", "music"):
            state[key] = [
                sound for sound in state.get(key, [])
                if not sound.get("project") or sound.get("project") == project_id
            ]
        return state

    def resource_project(self, resource, value):
        queries = {
            "project": ("SELECT id AS project FROM projects WHERE id=?",),
            "scene": ("SELECT project FROM scene_projects WHERE scene=?",),
            "line": ("""SELECT sp.project FROM lines l JOIN scene_projects sp
                ON sp.scene=l.scene WHERE l.id=?""",),
            "take": ("""SELECT sp.project FROM takes t JOIN lines l ON l.id=t.line
                JOIN scene_projects sp ON sp.scene=l.scene WHERE t.id=?""",),
            "sound": ("SELECT NULLIF(project,'') AS project FROM custom_sounds WHERE id=?",),
            "sound_job": ("SELECT NULLIF(project,'') AS project FROM sound_jobs WHERE id=?",),
            "export": ("SELECT project FROM exports WHERE id=?",),
        }
        if resource not in queries:
            raise Problem(500, "Unknown project resource.")
        with self.connection() as db:
            row = db.execute(queries[resource][0], (value,)).fetchone()
        return row["project"] if row else None

    def voice_available_for_project(self, voice, project_id):
        if voice in CAST:
            return True
        with self.connection() as db:
            row = db.execute(
                "SELECT profile FROM voice_versions WHERE id=?", (voice,)
            ).fetchone()
            project = db.execute(
                "SELECT title FROM projects WHERE id=?", (project_id,)
            ).fetchone()
        if not row or not project:
            return False
        profile = json.loads(row["profile"])
        return not profile.get("movie") or profile["movie"].casefold() == project["title"].casefold()

    def _sound_library(self, custom_sounds):
        assets = []
        for kind, presets, icon, route in [
            ("ambience", SOUNDSCAPE_PRESETS, "🌊", "ambience"),
            ("foley", FOLEY_PRESETS, "💥", "foley"),
            ("music", MUSIC_PRESETS, "🎼", "music"),
        ]:
            for preset in presets.values():
                assets.append({
                    **preset, "kind": kind, "source": "built_in", "project": "",
                    "archived": False,
                    "audio_url": f"/api/soundscapes/{route}/{preset['id']}/audio"
                    if kind != "music" else f"/api/music/{preset['id']}/audio",
                })
        for sound in custom_sounds:
            assets.append({
                "id": sound["id"], "name": sound["name"], "kind": sound["kind"],
                "category": sound["category"], "description": sound["description"],
                "source": sound.get("source") or "upload", "project": sound["project"],
                "duration": sound["duration"], "archived": bool(sound["archived"]),
                "provider": sound.get("provider") or "",
                "model": sound.get("model") or "",
                "prompt": sound.get("prompt") or "",
                "audio_url": f"/api/sounds/{sound['id']}/audio",
            })
        return assets

    def create_project(self, title, kind="film", description=""):
        title = " ".join(title.split())
        description = description.strip()
        kind = (kind or "").strip().lower() or "film"
        kinds = {"film", "series", "education", "advertising", "audiobook", "game", "podcast", "other"}
        if not 1 <= len(title) <= 100 or kind not in kinds or len(description) > 500:
            raise Problem(422, "Enter a project name and choose a project type.")
        project = identifier()
        with self.connection(True) as db:
            if db.execute(
                "SELECT 1 FROM projects WHERE title=? COLLATE NOCASE", (title,)
            ).fetchone():
                raise Problem(409, "A project with this name already exists.")
            db.execute(
                "INSERT INTO projects(id,title,kind,description) VALUES(?,?,?,?)",
                (project, title, kind, description),
            )
        return project

    def voice_options(self, db, movie):
        """Only the chosen revision can be newly cast. Existing lines pin their revision."""
        options = {v: (v, "neutral") for v in CAST}
        for row in db.execute("SELECT v.id,v.profile FROM characters c JOIN voice_versions v ON c.active=v.id "
                              "WHERE c.id NOT IN (SELECT character FROM archived_characters)"):
            profile = json.loads(row["profile"])
            if not profile["movie"] or profile["movie"].casefold() == movie.casefold():
                options[row["id"]] = (profile["name"], profile["emotion"])
        return options

    def reference(self, voice):
        source = voice
        if voice not in CAST:
            with self.connection() as db:
                row = db.execute("SELECT reference FROM voice_versions WHERE id=?", (voice,)).fetchone()
            if not row:
                raise Problem(404, "Voice version not found.")
            source = row["reference"]
        if source in CAST:
            return FIXTURE / "audio" / (source.lower() + "_reference.mp3")
        return self.root / "references" / source

    def import_scene(self, title, script="", voice="", movie=SAMPLE_MOVIE, project=None, setting="Original scene", characters=None, ambience=None):
        movie = movie.strip() or SAMPLE_MOVIE
        with self.connection(True) as db:
            if project:
                project_row = db.execute(
                    "SELECT * FROM projects WHERE id=?", (project,)
                ).fetchone()
            else:
                project_row = db.execute(
                    "SELECT * FROM projects WHERE title=? COLLATE NOCASE", (movie,)
                ).fetchone()
            if not project_row:
                pid = identifier()
                db.execute(
                    "INSERT INTO projects(id,title,kind,description) VALUES(?,?,?,?)",
                    (pid, movie, "film", ""),
                )
                project_row = {"id": pid, "title": movie}
            project, movie = project_row["id"], project_row["title"]
            options = self.voice_options(db, movie)
        if not title.strip():
            raise Problem(422, "Enter a scene name.")

        # Characters present in scene
        chars_list = []
        if isinstance(characters, list):
            chars_list = [str(c).strip().strip("[]\"'") for c in characters if str(c).strip()]
        elif isinstance(characters, str) and characters.strip():
            try:
                parsed = json.loads(characters)
                if isinstance(parsed, list):
                    chars_list = [str(c).strip().strip("[]\"'") for c in parsed if str(c).strip()]
            except Exception:
                chars_list = [c.strip().strip("[]\"'") for c in characters.split(",") if c.strip()]
        if not chars_list and options:
            chars_list = [next(iter(options))]

        # Validate or choose default voice
        if voice:
            if voice not in options:
                raise Problem(422, "Choose a character available to this movie.")
        else:
            voice = chars_list[0] if (chars_list and chars_list[0] in options) else (next(iter(options)) if options else "Theo")

        entries = []
        if script and script.strip():
            for raw in script.splitlines():
                raw = raw.strip()
                if not raw:
                    continue
                speaker, sep, text = raw.partition(":")
                if not sep or len(speaker) > 60:
                    speaker, text = options[voice][0], raw
                speaker, text = speaker.strip(), text.strip()
                if not speaker or not text or len(text) > 250:
                    raise Problem(
                        422, "Each line needs a speaker and 1–250 dialogue characters."
                    )
                cast_voice = voice if options[voice][0].casefold() == speaker.casefold() else next(
                    (v for v, (name, _) in options.items() if name.casefold() == speaker.casefold()), voice)
                entries.append((speaker, text, cast_voice))

        with self.connection(True) as db:
            current_options = self.voice_options(db, movie)
            if entries and any(cast not in current_options for _, _, cast in entries):
                raise Problem(409, "The cast changed. Refresh the scene form and try again.")
            number = db.execute("SELECT count(*)+1 FROM scenes").fetchone()[0]
            sid = f"S{number:02}"

            amb_data = ambience
            if not amb_data:
                amb_data = {"type": "beach", "volume": 0.25, "name": "Coastal Beach Waves"}
            amb_json = json.dumps(amb_data) if isinstance(amb_data, dict) else str(amb_data)
            chars_json = json.dumps(chars_list)

            db.execute(
                """INSERT INTO scenes(id,title,setting,ambience,characters,composite_media)
                   VALUES(?,?,?,?,?,?)""",
                (sid, title.strip(), setting.strip() or "Original scene", amb_json, chars_json, ""),
            )
            db.execute("INSERT INTO scene_movies(scene,movie) VALUES(?,?)", (sid, movie))
            db.execute(
                "INSERT INTO scene_projects(scene,project) VALUES(?,?)",
                (sid, project),
            )
            for n, (speaker, text, cast) in enumerate(entries, 1):
                shot = f"{sid}_SH{n:02}"
                db.execute(
                    """INSERT INTO lines(id,scene,shot,speaker,text,voice,note,emotion,seconds,revision,
                       approved,emotion_arc,ambience,foley,line_type,sort_order,music_track)
                       VALUES(?,?,?,?,?,?,?,?,NULL,1,NULL,'[]','','[]','dialogue',?,'')""",
                    (shot + "_L01", sid, shot, speaker, text, cast, "", options.get(cast, ("", "neutral"))[1], n),
                )
            return sid

    def current(self, db, line, revision):
        row = db.execute("SELECT * FROM lines WHERE id=?", (line,)).fetchone()
        if not row:
            raise Problem(404, "Line not found.")
        if row["revision"] != revision:
            raise Problem(
                409, "This line changed. Reload the current version and try again."
            )
        return row

    def direct(self, line, revision, note, voice, emotion, emotion_arc=None, foley=None, ambience=None):
        if emotion not in PRESETS:
            raise Problem(422, "Unknown cast or emotion preset.")
        with self.connection(True) as db:
            old = self.current(db, line, revision)
            if old["scene"] is None:
                raise Problem(409, "Save a new character version to change its audition.")
            project = db.execute(
                """SELECT p.title FROM scene_projects sp JOIN projects p ON p.id=sp.project
                WHERE sp.scene=?""",
                (old["scene"],),
            ).fetchone()
            if voice != old["voice"] and voice not in self.voice_options(db, project[0] if project else SAMPLE_MOVIE):
                raise Problem(422, "Choose a character available to this movie.")

            if foley is not None:
                for cue in foley:
                    self._validate_custom_sound_scope(
                        db, str(cue.get("sfx", "")), old["scene"], "foley"
                    )

            arc_str = json.dumps(emotion_arc) if emotion_arc is not None else (old["emotion_arc"] or "[]")
            foley_str = json.dumps(foley) if foley is not None else (old["foley"] or "[]")
            amb_str = (json.dumps(ambience) if isinstance(ambience, (dict, list)) else str(ambience)) if ambience is not None else (old["ambience"] or "")

            changed = (old["note"], old["voice"], old["emotion"], old["emotion_arc"] or "[]", old["foley"] or "[]", old["ambience"] or "") != (
                note.strip(),
                voice,
                emotion,
                arc_str,
                foley_str,
                amb_str,
            )
            if changed:
                db.execute(
                    "UPDATE lines SET note=?,voice=?,emotion=?,emotion_arc=?,foley=?,ambience=?,revision=revision+1,approved=NULL WHERE id=?",
                    (note.strip(), voice, emotion, arc_str, foley_str, amb_str, line),
                )

    def save_scene_ambience(self, scene_id, ambience_data):
        with self.connection(True) as db:
            row = db.execute("SELECT id FROM scenes WHERE id=?", (scene_id,)).fetchone()
            if not row:
                raise Problem(404, "Scene not found.")
            if isinstance(ambience_data, dict):
                self._validate_custom_sound_scope(
                    db, str(ambience_data.get("type", "")), scene_id, "ambience"
                )
            val = json.dumps(ambience_data) if isinstance(ambience_data, (dict, list)) else str(ambience_data or "")
            db.execute("UPDATE scenes SET ambience=? WHERE id=?", (val, scene_id))

    def _validate_custom_sound_scope(self, db, sound_id, scene_id, expected_kind):
        """Validate custom assets; built-in preset IDs intentionally pass through."""
        sound = db.execute(
            "SELECT * FROM custom_sounds WHERE id=?", (sound_id,)
        ).fetchone()
        if not sound:
            return
        if sound["archived"]:
            raise Problem(409, "This sound is archived. Restore it before using it.")
        if sound["kind"] != expected_kind:
            raise Problem(422, f"Choose a {expected_kind} sound for this placement.")
        if sound["project"]:
            scene_project = db.execute(
                "SELECT project FROM scene_projects WHERE scene=?", (scene_id,)
            ).fetchone()
            if not scene_project or scene_project["project"] != sound["project"]:
                raise Problem(422, "This sound is scoped to a different project.")

    def approve(self, line, revision, take, previous):
        with self.connection(True) as db:
            row = self.current(db, line, revision)
            if row["approved"] != previous:
                raise Problem(
                    409, "The current approval changed. Refresh the take list."
                )
            if (
                take is not None
                and not db.execute(
                    "SELECT 1 FROM takes WHERE id=? AND line=? AND revision=?",
                    (take, line, revision),
                ).fetchone()
            ):
                raise Problem(409, "Choose a take of this line’s current direction.")
            db.execute("UPDATE lines SET approved=? WHERE id=?", (take, line))

    def enqueue(self, line, revision, key, enabled):
        with self.connection(True) as db:
            old = db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone()
            if old:
                if old["line"] != line or old["revision"] != revision:
                    raise Problem(
                        409, "This request key belongs to a different render."
                    )
                return old["id"]
            row = self.current(db, line, revision)
            if not enabled:
                raise Problem(409, "Live generation is disabled on this server.")
            if db.execute(
                "SELECT 1 FROM jobs WHERE line=? AND state IN ('queued','running')",
                (line,),
            ).fetchone():
                raise Problem(409, "This line already has a render in progress.")
            if db.execute(
                "SELECT 1 FROM jobs WHERE line=? AND state='uncertain'", (line,)
            ).fetchone():
                raise Problem(
                    409,
                    "Check the uncertain render with the provider and reconcile the job before trying again.",
                )
            recipe = {
                "text": row["text"],
                "character_id": row["voice"],
                "shot_id": row["shot"],
                "line_id": line.rsplit("_", 1)[-1],
                "emotion": row["emotion"],
                "direction_note": row["note"],
                # The director's own words, kept separate from compiled guidance
                # so the backup renderer can send a compact prompt.
                "note": row["note"] or "",
            }
            if row["voice"] not in CAST:
                profile = json.loads(db.execute("SELECT profile FROM voice_versions WHERE id=?", (row["voice"],)).fetchone()[0])
                recipe["direction_note"] = "\n".join(filter(None, [
                    profile["brief"], profile["sound"], profile["delivery"], profile["correction"], row["note"],
                ]))
            if row["emotion_arc"]:
                try:
                    spans = json.loads(row["emotion_arc"])
                    if spans:
                        compiled = compile_chatterbox_direction(row["text"], spans, recipe["direction_note"])
                        recipe["tagged_text"] = compiled["tagged_text"]
                        recipe["emotion_arc"] = spans
                        # compiled guidance already includes the note: keep the arc either way.
                        recipe["direction_note"] = compiled["direction_note"]
                except Exception:
                    pass
            db.execute(
                "INSERT INTO jobs(id,line,revision,recipe,state) VALUES(?,?,?,?,'queued')",
                (key, line, revision, json.dumps(recipe)),
            )
            return key

    def next_job(self):
        with self.connection(True) as db:
            row = db.execute(
                "SELECT * FROM jobs WHERE state='queued' ORDER BY rowid LIMIT 1"
            ).fetchone()
            if row:
                db.execute("UPDATE jobs SET state='running' WHERE id=?", (row["id"],))
            return dict(row) if row else None

    def enqueue_sound(self, recipe):
        name = " ".join(str(recipe.get("name", "")).split())
        kind = str(recipe.get("kind", "")).strip().lower()
        category = " ".join(str(recipe.get("category", "Custom")).split()) or "Custom"
        project = str(recipe.get("project", "")).strip()
        if not 1 <= len(name) <= 100:
            raise Problem(422, "Give this sound a concise library name.")
        if kind not in {"ambience", "foley", "music"}:
            raise Problem(422, "Choose ambience, sound effect, or music.")
        if len(category) > 60:
            raise Problem(422, "Keep the category under 60 characters.")
        key = str(recipe.get("request_key") or identifier())
        recipe = {**recipe, "name": name, "kind": kind, "category": category, "project": project}
        with self.connection(True) as db:
            existing = db.execute("SELECT id FROM sound_jobs WHERE id=?", (key,)).fetchone()
            if existing:
                return key
            active = db.execute(
                "SELECT COUNT(*) AS total FROM sound_jobs WHERE state IN ('queued','running')"
            ).fetchone()
            if active and active["total"] >= 3:
                raise Problem(429, "Finish one of the three active sound jobs before queueing another.")
            if project and not db.execute(
                "SELECT 1 FROM projects WHERE id=?", (project,)
            ).fetchone():
                raise Problem(422, "Choose an existing project or make the sound reusable everywhere.")
            db.execute(
                """INSERT INTO sound_jobs(
                    id,name,kind,category,project,recipe,state,created_at
                    ) VALUES(?,?,?,?,?,?,'queued',?)""",
                (key, name, kind, category, project, json.dumps(recipe), time.time()),
            )
        return key

    def next_sound_job(self):
        with self.connection(True) as db:
            row = db.execute(
                "SELECT * FROM sound_jobs WHERE state='queued' ORDER BY rowid LIMIT 1"
            ).fetchone()
            if row:
                db.execute("UPDATE sound_jobs SET state='running' WHERE id=?", (row["id"],))
            return dict(row) if row else None

    def finish_sound_job(self, job, audio, metadata, prompt, compiler):
        recipe = json.loads(job["recipe"])
        description = str(recipe.get("brief") or prompt)[:500]
        sound = self.save_custom_sound(
            audio,
            recipe["name"],
            recipe["category"],
            recipe["kind"],
            metadata.get("format", "mp3"),
            description,
            recipe.get("project", ""),
            source="generated",
            provider=metadata.get("provider", ""),
            model=metadata.get("model", ""),
            prompt=prompt,
        )
        usage = {
            key: value
            for key, value in metadata.items()
            if key in {"request_id", "song_id", "character_cost"} and value
        }
        message = (
            "Prompt optimized with GPT-6.2 Sol."
            if compiler == "gpt-6.2-sol"
            else "Generated from the structured sound brief."
        )
        if compiler == "structured-fallback":
            message = "Generated with the structured compiler because prompt optimization was unavailable."
        with self.connection(True) as db:
            db.execute(
                """UPDATE sound_jobs SET state='complete',message=?,sound=?,provider=?,model=?,
                    compiled_prompt=?,usage=? WHERE id=?""",
                (
                    message, sound["id"], metadata.get("provider", ""),
                    metadata.get("model", ""), prompt, json.dumps(usage), job["id"],
                ),
            )
        return sound

    def fail_sound_job(self, job_id, message, uncertain=False):
        with self.connection(True) as db:
            db.execute(
                "UPDATE sound_jobs SET state=?,message=? WHERE id=?",
                ("uncertain" if uncertain else "failed", str(message)[:500], job_id),
            )

    def finish(self, job, audio, duration, auto_review=False, engine="chatterbox", message=""):
        take = identifier()
        filename = take + ".mp3"
        file = self.root / "media" / filename
        temp = file.with_suffix(".tmp")
        temp.write_bytes(audio)
        os.replace(temp, file)
        recipe = json.loads(job["recipe"])
        with self.connection(True) as db:
            db.execute(
                """INSERT INTO takes(id,line,revision,source,media,duration,note,voice,emotion,composite_media,engine)
                   VALUES(?,?,?,'generated',?,?,?,?,?,'',?)""",
                (
                    take,
                    job["line"],
                    job["revision"],
                    filename,
                    duration,
                    recipe["direction_note"],
                    recipe["character_id"],
                    recipe["emotion"],
                    engine,
                ),
            )
            if auto_review:
                db.execute(
                    "INSERT INTO reviews(take,status) VALUES(?,'pending')", (take,)
                )
            db.execute(
                "UPDATE jobs SET state='complete',take=?,message=? WHERE id=?", (take, message, job["id"])
            )

        return take

    def resolve_soundscape_path(self, preset_id: str, custom_filename: str = "") -> Path:
        if custom_filename:
            custom_path = self.root / "sounds" / custom_filename
            if custom_path.is_file():
                return custom_path
        custom_path = self.custom_sound_path(preset_id, "ambience")
        if custom_path:
            return custom_path
        preset_file = ROOT / "assets" / "soundscapes" / f"{preset_id}.wav"
        if preset_file.is_file():
            return preset_file
        ensure_sound_assets(ROOT)
        return preset_file

    def resolve_foley_path(self, preset_id: str, custom_filename: str = "") -> Path:
        if custom_filename:
            custom_path = self.root / "sounds" / custom_filename
            if custom_path.is_file():
                return custom_path
        custom_path = self.custom_sound_path(preset_id, "foley")
        if custom_path:
            return custom_path
        preset_file = ROOT / "assets" / "foley" / f"{preset_id}.wav"
        if preset_file.is_file():
            return preset_file
        ensure_sound_assets(ROOT)
        return preset_file

    # ---- Mix plans -------------------------------------------------------
    @staticmethod
    def _parse(raw, default):
        if not raw:
            return default
        if not isinstance(raw, str):
            return raw
        try:
            return json.loads(raw)
        except ValueError:
            return default

    def _bed(self, raw):
        data = self._parse(raw, None)
        if not isinstance(data, dict) or not data.get("type"):
            return None
        path = self.resolve_soundscape_path(str(data["type"]), str(data.get("custom", "")))
        if not path.is_file():
            return None
        try:
            volume = min(1.0, max(0.0, float(data.get("volume", 0.25))))
        except (TypeError, ValueError):
            volume = 0.25
        return {"path": str(path), "volume": volume, "name": data.get("name") or data["type"]}

    def _foley(self, raw):
        cues = []
        for cue in self._parse(raw, []) or []:
            if not isinstance(cue, dict):
                continue
            path = self.resolve_foley_path(str(cue.get("sfx", "")), str(cue.get("custom", "")))
            if not path.is_file():
                continue
            try:
                cues.append({
                    "path": str(path),
                    "position": cue.get("position", "middle"),
                    "offset": float(cue.get("offset", 0.0)),
                    "volume": float(cue.get("volume", 0.8)),
                    "label": str(cue.get("label", "")),
                })
            except (TypeError, ValueError):
                continue
        return cues

    def _line_item(self, db, line, approved_only=False, take_id=None):
        """Resolve the audio for one sequence line. Returns (item, skip_reason)."""
        kind = "music" if line["line_type"] == "music" else "dialogue"
        source = "chosen"
        if not take_id:
            take_id, source = line["approved"], "approved"
        if not take_id and not approved_only:
            latest = db.execute(
                "SELECT id FROM takes WHERE line=? ORDER BY rowid DESC LIMIT 1", (line["id"],)
            ).fetchone()
            take_id, source = (latest["id"], "latest") if latest else (None, "")
        path = None
        if take_id:
            try:
                path = self.media(take_id)
            except Problem:
                return None, "recording file is missing"
        elif kind == "music" and line["music_track"]:
            candidate = self.resolve_music_path(line["music_track"])
            if candidate.is_file():
                path, source = candidate, "score"
        if not path:
            return None, ("not approved" if approved_only and kind == "dialogue" else "no recording yet")
        return {
            "line": line["id"], "kind": kind, "speaker": line["speaker"],
            "text": line["text"], "take": take_id, "source": source,
            "path": str(path), "ambience": self._bed(line["ambience"]),
            "foley": self._foley(line["foley"]),
        }, ""

    def scene_plan(self, scene_id, approved_only=False):
        with self.connection() as db:
            scene = db.execute("SELECT * FROM scenes WHERE id=?", (scene_id,)).fetchone()
            if not scene:
                raise Problem(404, "Scene not found.")
            lines = db.execute(
                "SELECT * FROM lines WHERE scene=? ORDER BY sort_order ASC, rowid ASC", (scene_id,)
            ).fetchall()
            items, skipped = [], []
            for line in lines:
                item, reason = self._line_item(db, line, approved_only)
                if item:
                    items.append(item)
                else:
                    skipped.append({"scene": scene_id, "line": line["id"],
                                    "speaker": line["speaker"], "reason": reason})
        return {"scene": scene_id, "title": scene["title"],
                "ambience": self._bed(scene["ambience"]), "items": items, "skipped": skipped}

    @staticmethod
    def _renderable(plan, opts):
        return [p for p in plan["items"] if opts.music or p["kind"] != "music"]

    def _write_media(self, name, data):
        path = self.root / "media" / name
        temp = path.with_name(path.name + ".tmp")
        temp.write_bytes(data)
        os.replace(temp, path)
        return path

    def _prune(self, folder, prefix, keep):
        for old in folder.glob(prefix + "*"):
            if old.name not in keep:
                try:
                    old.unlink()
                except OSError:
                    pass

    # ---- Per-line composite (dialogue + bed + foley) ----------------------
    def _composite_plan(self, line_id, take_id):
        with self.connection() as db:
            line = db.execute("SELECT * FROM lines WHERE id=?", (line_id,)).fetchone()
            if not line:
                raise Problem(404, "Line not found.")
            if not take_id:
                take_id = line["approved"] or (db.execute(
                    "SELECT id FROM takes WHERE line=? ORDER BY rowid DESC LIMIT 1", (line_id,)
                ).fetchone() or {"id": None})["id"]
                if not take_id:
                    raise Problem(404, "No take available to render composite.")
            if not db.execute("SELECT 1 FROM takes WHERE id=? AND line=?", (take_id, line_id)).fetchone():
                raise Problem(404, "Take not found.")
            scene = db.execute("SELECT ambience FROM scenes WHERE id=?", (line["scene"],)).fetchone()
            item, reason = self._line_item(db, line, take_id=take_id)
        if not item:
            raise Problem(404, "Recording unavailable.")
        opts = MixOptions(lead_in=COMPOSITE_LEAD_IN, lead_out=0.8, line_gap=0, normalize=False)
        plan = {"scene": line["scene"], "title": "", "items": [item],
                "ambience": self._bed(scene["ambience"]) if scene else None}
        return take_id, plan, opts

    def render_master_composite(self, line_id: str, take_id: str | None = None) -> tuple[str, float]:
        take_id, plan, opts = self._composite_plan(line_id, take_id)
        name = f"composite_{take_id}_{fingerprint([plan], opts)[:12]}.wav"
        try:
            samples, _ = render_scene(plan, opts, Decoder())
        except MixError as exc:
            raise Problem(422, str(exc)) from None
        samples = finish(samples, normalize=False)
        self._write_media(name, encode_wav(samples))
        self._prune(self.root / "media", f"composite_{take_id}", {name})
        with self.connection(True) as db:
            db.execute("UPDATE takes SET composite_media=? WHERE id=?", (name, take_id))
        return name, len(samples) / SR

    def composite_media(self, take_id: str) -> Path:
        with self.connection() as db:
            row = db.execute("SELECT line FROM takes WHERE id=?", (take_id,)).fetchone()
        if not row:
            raise Problem(404, "Take not found.")
        _, plan, opts = self._composite_plan(row["line"], take_id)
        file = self.root / "media" / f"composite_{take_id}_{fingerprint([plan], opts)[:12]}.wav"
        if file.is_file():
            return file
        name, _ = self.render_master_composite(row["line"], take_id)
        return self.root / "media" / name

    def add_line(self, scene_id, speaker="", text="", voice="", emotion="neutral", line_type="dialogue", music_track="", seconds=None):
        with self.connection(True) as db:
            scene_row = db.execute("SELECT * FROM scenes WHERE id=?", (scene_id,)).fetchone()
            if not scene_row:
                raise Problem(404, "Scene not found.")

            project_row = db.execute(
                """SELECT p.title FROM scene_projects sp JOIN projects p ON p.id=sp.project WHERE sp.scene=?""",
                (scene_id,),
            ).fetchone()
            movie = project_row["title"] if project_row else SAMPLE_MOVIE
            options = self.voice_options(db, movie)

            line_type = "music" if line_type == "music" else "dialogue"
            if line_type == "dialogue":
                voice = voice.strip().strip("[]\"'")
                if not voice or voice not in options:
                    voice = next(iter(options)) if options else "Theo"
                speaker = speaker.strip().strip("[]\"'") or options.get(voice, ("Character", "neutral"))[0]
                text = text.strip()
                if not text:
                    raise Problem(422, "Please enter dialogue text.")
                if len(text) > 2500:
                    raise Problem(422, "Dialogue text must be under 2,500 characters.")
            else:
                speaker = "Musical Score"
                text = text.strip() or (MUSIC_PRESETS.get(music_track, {}).get("name", "Music Interlude"))
                voice = "score"
                self._validate_custom_sound_scope(db, music_track, scene_id, "music")

            last_line = db.execute(
                "SELECT count(*) as cnt, max(sort_order) as max_ord FROM lines WHERE scene=?", (scene_id,)
            ).fetchone()
            count = (last_line["cnt"] or 0) + 1
            sort_order = (last_line["max_ord"] or 0) + 1

            shot = f"{scene_id}_SH{count:02}"
            line_id = f"{shot}_L01"
            while db.execute("SELECT 1 FROM lines WHERE id=?", (line_id,)).fetchone():
                count += 1
                shot = f"{scene_id}_SH{count:02}"
                line_id = f"{shot}_L01"

            db.execute(
                """INSERT INTO lines(id,scene,shot,speaker,text,voice,note,emotion,seconds,
                   revision,approved,emotion_arc,ambience,foley,line_type,sort_order,music_track)
                   VALUES(?,?,?,?,?,?,?,?,?,1,NULL,'[]','','[]',?,?,?)""",
                (line_id, scene_id, shot, speaker, text, voice, "", emotion, seconds, line_type, sort_order, music_track),
            )

            # If music line, create take automatically
            if line_type == "music" and music_track:
                music_file = self.resolve_music_path(music_track)
                if music_file.is_file():
                    audio_data = music_file.read_bytes()
                    take_id = identifier()
                    filename = f"{take_id}.wav"
                    (self.root / "media" / filename).write_bytes(audio_data)
                    dur = seconds or MUSIC_PRESETS.get(music_track, {}).get("duration", 4.0)
                    db.execute(
                        """INSERT INTO takes(id,line,revision,source,media,duration,note,voice,emotion,composite_media)
                           VALUES(?,?,1,'generated',?,?,?,?,?,'')""",
                        (take_id, line_id, filename, dur, f"Score: {music_track}", voice, emotion),
                    )
                    db.execute("UPDATE lines SET approved=? WHERE id=?", (take_id, line_id))

            return line_id

    def reorder_lines(self, scene_id: str, line_ids: list[str]):
        with self.connection(True) as db:
            for order, lid in enumerate(line_ids, 1):
                db.execute("UPDATE lines SET sort_order=? WHERE id=? AND scene=?", (order, lid, scene_id))

    def move_line(self, line_id: str, direction: str):
        with self.connection(True) as db:
            current = db.execute("SELECT id, scene, sort_order FROM lines WHERE id=?", (line_id,)).fetchone()
            if not current:
                raise Problem(404, "Line not found.")
            scene_id = current["scene"]
            all_lines = [dict(r) for r in db.execute(
                "SELECT id, sort_order FROM lines WHERE scene=? ORDER BY sort_order ASC, rowid ASC", (scene_id,)
            ).fetchall()]

            idx = next((i for i, l in enumerate(all_lines) if l["id"] == line_id), -1)
            if idx == -1:
                return
            if direction == "up" and idx > 0:
                all_lines[idx], all_lines[idx - 1] = all_lines[idx - 1], all_lines[idx]
            elif direction == "down" and idx < len(all_lines) - 1:
                all_lines[idx], all_lines[idx + 1] = all_lines[idx + 1], all_lines[idx]
            else:
                return

            for ord_num, l in enumerate(all_lines, 1):
                db.execute("UPDATE lines SET sort_order=? WHERE id=?", (ord_num, l["id"]))

    def delete_line(self, line_id: str):
        with self.connection(True) as db:
            line_row = db.execute("SELECT id, scene FROM lines WHERE id=?", (line_id,)).fetchone()
            if not line_row:
                raise Problem(404, "Line not found.")
            db.execute("DELETE FROM markers WHERE take IN (SELECT id FROM takes WHERE line=?)", (line_id,))
            db.execute("DELETE FROM reviews WHERE take IN (SELECT id FROM takes WHERE line=?)", (line_id,))
            db.execute("DELETE FROM jobs WHERE line=?", (line_id,))
            db.execute("DELETE FROM takes WHERE line=?", (line_id,))
            db.execute("DELETE FROM lines WHERE id=?", (line_id,))

    def resolve_music_path(self, preset_id: str, custom_filename: str = "") -> Path:
        if custom_filename:
            custom_path = self.root / "sounds" / custom_filename
            if custom_path.is_file():
                return custom_path
        custom_path = self.custom_sound_path(preset_id, "music")
        if custom_path:
            return custom_path
        preset_file = ROOT / "assets" / "music" / f"{preset_id}.wav"
        if preset_file.is_file():
            return preset_file
        ensure_sound_assets(ROOT)
        return preset_file

    # ---- Scene master ---------------------------------------------------
    def _scene_master(self, scene_id):
        plan, opts = self.scene_plan(scene_id), MixOptions()
        return plan, opts, f"scene_{scene_id}_master_{fingerprint([plan], opts)[:12]}"

    def render_scene_master(self, scene_id: str) -> tuple[str, float]:
        plan, opts, stem = self._scene_master(scene_id)
        if not plan["items"] and not plan["skipped"]:
            raise Problem(409, "This scene has no dialogue or music cues to render.")
        if not plan["items"]:
            raise Problem(409, "None of the lines in this scene have a recording. Render at least one take.")
        samples, _, _ = render_program([plan], opts)
        name = stem + ".wav"
        self._write_media(name, encode_wav(samples))
        self._prune(self.root / "media", f"scene_{scene_id}_master", {name})
        with self.connection(True) as db:
            db.execute("UPDATE scenes SET composite_media=? WHERE id=?", (name, scene_id))
        return name, len(samples) / SR

    def scene_master_media(self, scene_id: str, fmt: str = "wav") -> Path:
        if fmt not in ("wav", "mp3"):
            raise Problem(422, "Choose WAV or MP3.")
        _, _, stem = self._scene_master(scene_id)
        wav = self.root / "media" / (stem + ".wav")
        if not wav.is_file():
            name, _ = self.render_scene_master(scene_id)
            wav = self.root / "media" / name
        if fmt == "wav":
            return wav
        mp3 = wav.with_suffix(".mp3")
        if not mp3.is_file():
            self._write_media(mp3.name, encode_mp3(Decoder().load(wav)))
        return mp3

    # ---- Multi-scene exports -----------------------------------------------
    @staticmethod
    def _export_record(row):
        record = dict(row)
        for key, default in (("scenes", []), ("options", {}), ("cues", []),
                             ("sections", []), ("skipped", [])):
            try:
                record[key] = json.loads(record[key])
            except (TypeError, ValueError):
                record[key] = default
        record.pop("filename", None)
        record.pop("fingerprint", None)
        package = record.pop("package", "") or ""
        record["audio_url"] = f"/api/exports/{row['id']}/audio"
        record["package_url"] = f"/api/exports/{row['id']}/package" if package else ""
        return record

    def create_export(self, project, scene_ids, fmt="wav", bitrate=192, opts=None,
                      approved_only=False, title="", package=False):
        opts = (opts or MixOptions()).clean()
        if fmt not in ("wav", "mp3"):
            raise Problem(422, "Choose WAV or MP3.")
        if fmt == "mp3" and bitrate not in (128, 192, 256, 320):
            raise Problem(422, "Choose an MP3 bitrate of 128, 192, 256 or 320 kbps.")
        if not scene_ids or len(scene_ids) > 200 or len(set(scene_ids)) != len(scene_ids):
            raise Problem(422, "Choose between 1 and 200 different scenes.")
        with self.connection() as db:
            project_row = db.execute("SELECT title FROM projects WHERE id=?", (project,)).fetchone()
            if not project_row:
                raise Problem(404, "Project not found.")
            owned = {r["scene"] for r in db.execute(
                "SELECT scene FROM scene_projects WHERE project=?", (project,))}
        if any(s not in owned for s in scene_ids):
            raise Problem(422, "Every scene must belong to the chosen project.")

        plans, skipped = [], []
        for sid in scene_ids:
            plan = self.scene_plan(sid, approved_only)
            skipped.extend(plan["skipped"])
            if self._renderable(plan, opts):
                plans.append(plan)
            else:
                skipped.append({"scene": sid, "line": None, "speaker": "",
                                "reason": f"scene “{plan['title']}” has nothing to render"})
        if not plans:
            raise Problem(409, "None of the chosen scenes have audio to export with these options.")

        extra = {"format": fmt, "bitrate": bitrate if fmt == "mp3" else None, "package": bool(package)}
        digest = fingerprint(plans, opts, extra)
        with self.connection() as db:
            same = db.execute(
                "SELECT * FROM exports WHERE project=? AND fingerprint=?", (project, digest)
            ).fetchone()
        if same and (self.root / "exports" / same["filename"]).is_file() and (
            not package or (same["package"] and (self.root / "exports" / same["package"]).is_file())
        ):
            return self._export_record(same)

        try:
            samples, cues, sections = render_program(plans, opts)
        except MixError as exc:
            raise Problem(422, str(exc)) from None
        data = encode_mp3(samples, bitrate) if fmt == "mp3" else encode_wav(samples)
        eid = identifier()
        filename = f"{eid}.{fmt}"
        target = self.root / "exports" / filename
        temp = target.with_name(filename + ".tmp")
        temp.write_bytes(data)
        os.replace(temp, target)
        default_title = (
            sections[0]["title"] if len(sections) == 1
            else f"{project_row['title']} · {len(sections)} scenes"
        )
        title = " ".join((title or "").split())[:120] or default_title
        options = {**opts.__dict__, "approved_only": approved_only, "bitrate": extra["bitrate"],
                   "package": bool(package)}
        package_name = ""
        if package:
            package_name = self._write_package(
                eid, project_row["title"], title, fmt, bitrate, samples, data,
                cues, sections, skipped, options)
        with self.connection(True) as db:
            db.execute(
                """INSERT INTO exports(id,project,title,scenes,format,options,filename,duration,
                   size,fingerprint,cues,sections,skipped,created_at,package)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (eid, project, title, json.dumps([p["scene"] for p in plans]), fmt,
                 json.dumps(options), filename, len(samples) / SR, len(data), digest,
                 json.dumps(cues), json.dumps(sections), json.dumps(skipped), time.time(),
                 package_name),
            )
            row = db.execute("SELECT * FROM exports WHERE id=?", (eid,)).fetchone()
        return self._export_record(row)

    @staticmethod
    def _slug(text, limit=60):
        return re.sub(r"[^A-Za-z0-9]+", "_", str(text or "")).strip("_")[:limit] or "untitled"

    def _write_package(self, eid, project_title, title, fmt, bitrate, samples, full,
                       cues, sections, skipped, options):
        """ZIP: full programme, one file per scene, every dialogue take, cue sheet."""
        import csv
        import zipfile

        top = self._slug(title, 80)
        enc = (lambda x: encode_mp3(x, bitrate)) if fmt == "mp3" else encode_wav
        name = f"{eid}.zip"
        target = self.root / "exports" / name
        temp = target.with_name(name + ".tmp")

        def tc(seconds):
            ms = int(round(seconds * 1000))
            return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"

        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as z:
            store_only = {"compress_type": zipfile.ZIP_STORED}
            z.writestr(f"{top}/{top}_full_movie.{fmt}", full, **store_only)
            scene_dirs = {}
            for n, sec in enumerate(sections, 1):
                scene_name = f"{n:02}_{self._slug(sec['title'])}"
                scene_dirs[sec["scene"]] = scene_name
                part = samples[int(round(sec["start"] * SR)):int(round(sec["end"] * SR))]
                z.writestr(f"{top}/scenes/{scene_name}.{fmt}", enc(part), **store_only)
            counters = {}
            for cue in cues:
                if cue.get("kind") != "dialogue" or not cue.get("take"):
                    continue
                try:
                    path = self.media(cue["take"])
                except Problem:
                    continue
                folder = scene_dirs.get(cue["scene"], "scene")
                counters[folder] = counters.get(folder, 0) + 1
                z.write(path, f"{top}/dialogue/{folder}/{counters[folder]:02}_"
                              f"{self._slug(cue.get('speaker'), 30)}_{cue['line']}{path.suffix}",
                        **store_only)
            sheet = io.StringIO()
            writer = csv.writer(sheet)
            writer.writerow(["#", "Scene", "Line", "Type", "Speaker", "Text", "Start", "End",
                             "Start (s)", "End (s)", "Take", "Take source"])
            for i, c in enumerate(cues, 1):
                writer.writerow([i, c.get("scene_title"), c.get("line"), c.get("kind"), c.get("speaker"),
                                 c.get("text"), tc(c["start"]), tc(c["end"]), f"{c['start']:.3f}",
                                 f"{c['end']:.3f}", c.get("take") or "", c.get("source")])
            z.writestr(f"{top}/cue_sheet.csv", sheet.getvalue())
            mix = [k for k in ("ambience", "foley", "music") if options.get(k)]
            lines = [
                f"{title}", f"Project: {project_title}",
                f"Created: {time.strftime('%Y-%m-%d %H:%M')}",
                f"Format: {fmt.upper()}" + (f" {bitrate} kbps" if fmt == "mp3" else " 24 kHz 16-bit"),
                f"Mix: dialogue{(', ' + ', '.join(mix)) if mix else ' only'}",
                f"Takes: {'approved only' if options.get('approved_only') else 'approved, else latest'}",
                "", "Contents:",
                f"  {top}_full_movie.{fmt}  all scenes in order",
                "  scenes/              each scene on its own (cut from the full movie)",
                "  dialogue/            every dialogue take used, as recorded",
                "  cue_sheet.csv        start/end timecode of every line in the full movie",
            ]
            if skipped:
                lines += ["", "Not included:"] + [
                    f"  {s.get('speaker') or s.get('line') or s.get('scene')}: {s.get('reason')}" for s in skipped]
            z.writestr(f"{top}/README.txt", "\n".join(lines) + "\n")
        os.replace(temp, target)
        return name

    def export_package(self, export_id):
        with self.connection() as db:
            row = db.execute("SELECT title,package FROM exports WHERE id=?", (export_id,)).fetchone()
        if not row or not row["package"]:
            raise Problem(404, "This export has no package. Export again with the package option.")
        path = self.root / "exports" / row["package"]
        if not path.is_file():
            raise Problem(410, "This package file is gone. Export again.")
        return path, f"{self._slug(row['title'], 80)}.zip"

    def voices_package(self, versions, all_versions=False):
        """ZIP of character voices: reference recording, latest audition per
        version and the voice profile, plus a summary CSV."""
        import csv
        import zipfile

        buf = io.BytesIO()
        summary = io.StringIO()
        writer = csv.writer(summary)
        writer.writerow(["Character", "Version", "Movie", "Vocal pattern", "Voice source", "Emotion",
                         "Audition line", "Folder"])
        with self.connection() as db, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, v in enumerate(versions, 1):
                folder = f"{n:02}_{self._slug(v.get('name'))}" + (f"_v{v.get('version')}" if all_versions else "")
                try:
                    ref = self.reference(v["id"])
                    if ref.is_file():
                        z.write(ref, f"character_voices/{folder}/reference_voice{ref.suffix}",
                                compress_type=zipfile.ZIP_STORED)
                except Problem:
                    pass
                take = db.execute(
                    "SELECT id FROM takes WHERE line=? ORDER BY rowid DESC LIMIT 1", (v["id"],)
                ).fetchone()
                if take:
                    try:
                        path = self.media(take["id"])
                        z.write(path, f"character_voices/{folder}/latest_audition{path.suffix}",
                                compress_type=zipfile.ZIP_STORED)
                    except Problem:
                        pass
                keep = ("name", "version", "movie", "role", "personality", "look", "vocal_pattern", "brief",
                        "sound", "delivery", "emotion", "audition", "correction", "reference_label",
                        "openai_voice", "reference_script")
                z.writestr(f"character_voices/{folder}/profile.json",
                           json.dumps({k: v.get(k) for k in keep if v.get(k) not in (None, "")}, indent=2))
                writer.writerow([v.get("name"), v.get("version"), v.get("movie") or "Independent",
                                 v.get("vocal_pattern"), v.get("reference_label"), v.get("emotion"),
                                 v.get("audition"), folder])
            z.writestr("character_voices/characters.csv", summary.getvalue())
        return buf.getvalue()

    def export_file(self, export_id):
        with self.connection() as db:
            row = db.execute("SELECT title,format,filename FROM exports WHERE id=?", (export_id,)).fetchone()
        if not row:
            raise Problem(404, "Export not found.")
        path = self.root / "exports" / row["filename"]
        if not path.is_file():
            raise Problem(410, "This export file is gone. Render it again.")
        slug = re.sub(r"[^A-Za-z0-9]+", "_", row["title"]).strip("_")[:80] or "export"
        media = "audio/mpeg" if row["format"] == "mp3" else "audio/wav"
        return path, media, f"{slug}.{row['format']}"

    def delete_export(self, export_id):
        with self.connection(True) as db:
            row = db.execute("SELECT filename FROM exports WHERE id=?", (export_id,)).fetchone()
            if not row:
                raise Problem(404, "Export not found.")
            db.execute("DELETE FROM exports WHERE id=?", (export_id,))
        try:
            (self.root / "exports" / row["filename"]).unlink()
        except OSError:
            pass

    def custom_sound_path(self, sound_id: str, kind: str | None = None) -> Path | None:
        with self.connection() as db:
            row = db.execute(
                "SELECT filename,kind,archived FROM custom_sounds WHERE id=?", (sound_id,)
            ).fetchone()
        if not row or (kind and row["kind"] != kind):
            return None
        path = self.root / "sounds" / row["filename"]
        return path if path.is_file() else None

    def save_custom_sound(self, data: bytes, name: str, category: str,
                          kind: str = "foley", extension: str = "wav",
                          description: str = "", project: str = "",
                          source: str = "upload", provider: str = "",
                          model: str = "", prompt: str = "") -> dict:
        name = " ".join(name.split())
        category = " ".join(category.split()) or "Custom"
        description = description.strip()
        kind = kind.strip().lower()
        extension = extension.strip().lower()
        source = source.strip().lower()
        provider = provider.strip()[:80]
        model = model.strip()[:100]
        prompt = " ".join(prompt.split())[:4100]
        if not 1 <= len(name) <= 100 or len(category) > 60 or len(description) > 500:
            raise Problem(422, "Enter a sound name and keep its notes concise.")
        if kind not in {"ambience", "foley", "music"}:
            raise Problem(422, "Choose ambience, sound effect, or music.")
        if source not in {"upload", "recording", "generated"}:
            raise Problem(422, "Unknown sound source.")
        if extension not in {"wav", "mp3", "m4a", "ogg"}:
            raise Problem(422, "Please upload a WAV, MP3, M4A, or OGG file.")
        if not data:
            raise Problem(422, "Choose an audio file to upload.")
        try:
            if data.startswith(b"RIFF"):
                with wave.open(io.BytesIO(data), "rb") as clip:
                    if clip.getframerate() <= 0 or clip.getnframes() <= 0:
                        raise ValueError
                    duration = clip.getnframes() / clip.getframerate()
            else:
                clip = MutagenFile(io.BytesIO(data))
                duration = float(clip.info.length) if clip and clip.info else 0
        except (ValueError, OSError, EOFError, wave.Error):
            duration = 0
        if not 0 < duration <= 3600:
            raise Problem(422, "Choose a readable audio file up to 60 minutes long.")
        sid = identifier()
        filename = f"{sid}.{extension}"
        path = self.root / "sounds" / filename
        with self.connection(True) as db:
            if project and not db.execute(
                "SELECT 1 FROM projects WHERE id=?", (project,)
            ).fetchone():
                raise Problem(422, "Choose an existing project or make the sound reusable everywhere.")
            temp = path.with_suffix(path.suffix + ".tmp")
            temp.write_bytes(data)
            os.replace(temp, path)
            db.execute(
                """INSERT INTO custom_sounds(
                    id,name,kind,category,filename,created_at,description,project,duration,archived,
                    source,provider,model,prompt
                    ) VALUES(?,?,?,?,?,?,?,?,?,0,?,?,?,?)""",
                (
                    sid, name, kind, category, filename, time.time(), description, project,
                    duration, source, provider, model, prompt,
                ),
            )
        return {
            "id": sid,
            "name": name,
            "kind": kind,
            "category": category,
            "filename": filename,
            "description": description,
            "project": project,
            "duration": duration,
            "source": source,
            "provider": provider,
            "model": model,
            "prompt": prompt,
            "audio_url": f"/api/sounds/{sid}/audio",
        }

    def archive_custom_sound(self, sound_id: str, archived: bool):
        with self.connection(True) as db:
            changed = db.execute(
                "UPDATE custom_sounds SET archived=? WHERE id=?",
                (1 if archived else 0, sound_id),
            ).rowcount
            if not changed:
                raise Problem(404, "Sound not found.")

    def delete_marker(self, take_id: str, marker_id: int):
        with self.connection(True) as db:
            removed = db.execute(
                "DELETE FROM markers WHERE id=? AND take=?", (marker_id, take_id)
            ).rowcount
            if not removed:
                raise Problem(404, "Issue not found on this take.")

    def media(self, tid):
        with self.connection() as db:
            row = db.execute(
                "SELECT source,media FROM takes WHERE id=?", (tid,)
            ).fetchone()
            if not row:
                raise Problem(404, "Take not found.")
            folder = (
                FIXTURE / "audio" if row["source"] == "sample" else self.root / "media"
            )
            file = folder / row["media"]
            if not file.is_file():
                raise Problem(404, "Recording unavailable.")
            return file

    def save_image(self, data, extension="png"):
        h = hashlib.sha256(data).hexdigest()
        filename = f"{h}.{extension}"
        path = self.root / "images" / filename
        if not path.exists():
            path.write_bytes(data)
        return filename

    def image_path(self, filename):
        path = self.root / "images" / filename
        if not path.is_file():
            raise Problem(404, "Image not found.")
        return path
