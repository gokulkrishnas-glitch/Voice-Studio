import hashlib
import io
import json
import os
import sqlite3
import uuid
import wave
from contextlib import contextmanager
from pathlib import Path

from mutagen import File as MutagenFile

from .emotion_director import compile_chatterbox_direction
from .provider import PRESETS, mp3_duration
from .soundscapes import (
    FOLEY_PRESETS,
    MUSIC_PRESETS,
    SOUNDSCAPE_PRESETS,
    ensure_sound_assets,
    mix_entire_scene,
    mix_master_scene,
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
        ensure_sound_assets(ROOT)
        self.path = self.root / "studio.sqlite3"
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
                    duration REAL NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0);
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
                ("custom_sounds", "description", "TEXT NOT NULL DEFAULT ''"),
                ("custom_sounds", "project", "TEXT NOT NULL DEFAULT ''"),
                ("custom_sounds", "duration", "REAL NOT NULL DEFAULT 0"),
                ("custom_sounds", "archived", "INTEGER NOT NULL DEFAULT 0"),
            ]:
                try:
                    db.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {defn}")
                except sqlite3.OperationalError:
                    pass
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM scenes LIMIT 1").fetchone():
                self.seed(db)
            self.ensure_projects(db)

            # Sanitize character JSON lists and speakers if brackets/quotes slipped in
            try:
                for row in db.execute("SELECT id, characters FROM scenes WHERE characters IS NOT NULL").fetchall():
                    if row["characters"] and ("[" in row["characters"] or '"' in row["characters"]):
                        try:
                            parsed = json.loads(row["characters"])
                            if isinstance(parsed, list):
                                cleaned = [str(c).strip().strip("[]\"'") for c in parsed if str(c).strip()]
                                db.execute("UPDATE scenes SET characters=? WHERE id=?", (json.dumps(cleaned), row["id"]))
                        except Exception:
                            pass
                for row in db.execute("SELECT id, speaker FROM lines WHERE speaker LIKE '[%' OR speaker LIKE '%]' OR speaker LIKE '%\"%'").fetchall():
                    clean_spk = row["speaker"].strip().strip("[]\"'")
                    db.execute("UPDATE lines SET speaker=? WHERE id=?", (clean_spk, row["id"]))
            except Exception:
                pass

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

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
                    ("takes", "SELECT id,line,revision,source,duration,note,voice,emotion,composite_media FROM takes ORDER BY rowid", ()),
                    ("jobs", "SELECT id,line,state,message,take FROM jobs ORDER BY rowid", ()),
                ]
            }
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
                        "description": "User uploaded atmosphere",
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
                        "description": "User uploaded sound effect",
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
            "reviews": [row for row in state["reviews"] if row["take"] in take_ids],
            "markers": [row for row in state["markers"] if row["take"] in take_ids],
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
                "source": "upload", "project": sound["project"],
                "duration": sound["duration"], "archived": bool(sound["archived"]),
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
            db.execute("INSERT INTO scene_movies VALUES(?,?)", (sid, movie))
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
                        if not row["note"]:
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

    def finish(self, job, audio, duration, auto_review=False):
        take = identifier()
        filename = take + ".mp3"
        file = self.root / "media" / filename
        temp = file.with_suffix(".tmp")
        temp.write_bytes(audio)
        os.replace(temp, file)
        recipe = json.loads(job["recipe"])
        with self.connection(True) as db:
            db.execute(
                "INSERT INTO takes VALUES(?,?,?,'generated',?,?,?,?,?,'')",
                (
                    take,
                    job["line"],
                    job["revision"],
                    filename,
                    duration,
                    recipe["direction_note"],
                    recipe["character_id"],
                    recipe["emotion"],
                ),
            )
            if auto_review:
                db.execute(
                    "INSERT INTO reviews(take,status) VALUES(?,'pending')", (take,)
                )
            db.execute(
                "UPDATE jobs SET state='complete',take=? WHERE id=?", (take, job["id"])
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

    def render_master_composite(self, line_id: str, take_id: str | None = None) -> tuple[str, float]:
        with self.connection() as db:
            line_row = db.execute("SELECT * FROM lines WHERE id=?", (line_id,)).fetchone()
            if not line_row:
                raise Problem(404, "Line not found.")
            if not take_id:
                take_id = line_row["approved"]
                if not take_id:
                    last_take = db.execute("SELECT id FROM takes WHERE line=? ORDER BY rowid DESC LIMIT 1", (line_id,)).fetchone()
                    if not last_take:
                        raise Problem(404, "No take available to render composite.")
                    take_id = last_take["id"]
            take_row = db.execute("SELECT * FROM takes WHERE id=?", (take_id,)).fetchone()
            if not take_row:
                raise Problem(404, "Take not found.")
            scene_row = db.execute("SELECT * FROM scenes WHERE id=?", (line_row["scene"],)).fetchone()

        dialogue_path = self.media(take_id)

        # Ambience: check line override then scene setting
        ambience_data = None
        if line_row["ambience"]:
            try:
                ambience_data = json.loads(line_row["ambience"]) if isinstance(line_row["ambience"], str) else line_row["ambience"]
            except Exception:
                pass
        if not ambience_data and scene_row and scene_row["ambience"]:
            try:
                ambience_data = json.loads(scene_row["ambience"]) if isinstance(scene_row["ambience"], str) else scene_row["ambience"]
            except Exception:
                pass

        amb_path = None
        amb_vol = 0.25
        if ambience_data and isinstance(ambience_data, dict):
            amb_type = ambience_data.get("type", "beach")
            amb_vol = float(ambience_data.get("volume", 0.25))
            amb_path = self.resolve_soundscape_path(amb_type, ambience_data.get("custom", ""))

        foley_cues = []
        if line_row["foley"]:
            try:
                raw_cues = json.loads(line_row["foley"]) if isinstance(line_row["foley"], str) else line_row["foley"]
                for cue in raw_cues:
                    cue_sfx = cue.get("sfx", "")
                    cue_path = self.resolve_foley_path(cue_sfx, cue.get("custom", ""))
                    if cue_path and cue_path.is_file():
                        foley_cues.append({
                            "path": str(cue_path),
                            "position": cue.get("position", "middle"),
                            "offset": float(cue.get("offset", 0.0)),
                            "volume": float(cue.get("volume", 0.8)),
                        })
            except Exception:
                pass

        wav_bytes, duration = mix_master_scene(
            dialogue_path=dialogue_path,
            ambience_path=amb_path,
            ambience_volume=amb_vol,
            foley_cues=foley_cues,
        )

        comp_filename = f"composite_{take_id}.wav"
        comp_file = self.root / "media" / comp_filename
        comp_file.write_bytes(wav_bytes)

        with self.connection(True) as db:
            db.execute("UPDATE takes SET composite_media=? WHERE id=?", (comp_filename, take_id))

        return comp_filename, duration

    def composite_media(self, take_id: str) -> Path:
        with self.connection() as db:
            row = db.execute("SELECT line,composite_media FROM takes WHERE id=?", (take_id,)).fetchone()
            if not row:
                raise Problem(404, "Take not found.")
        comp_name = row["composite_media"]
        if comp_name:
            file = self.root / "media" / comp_name
            if file.is_file():
                return file
        comp_filename, _ = self.render_master_composite(row["line"], take_id)
        return self.root / "media" / comp_filename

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

    def render_scene_master(self, scene_id: str) -> tuple[str, float]:
        with self.connection() as db:
            scene_row = db.execute("SELECT * FROM scenes WHERE id=?", (scene_id,)).fetchone()
            if not scene_row:
                raise Problem(404, "Scene not found.")
            lines = [dict(r) for r in db.execute(
                "SELECT * FROM lines WHERE scene=? ORDER BY sort_order ASC, rowid ASC", (scene_id,)
            ).fetchall()]

        if not lines:
            raise Problem(409, "This scene has no dialogue or music cues to render.")

        # Ambience for scene
        ambience_data = None
        if scene_row["ambience"]:
            try:
                ambience_data = json.loads(scene_row["ambience"]) if isinstance(scene_row["ambience"], str) else scene_row["ambience"]
            except Exception:
                pass

        amb_path = None
        amb_vol = 0.25
        if ambience_data and isinstance(ambience_data, dict):
            amb_type = ambience_data.get("type", "beach")
            amb_vol = float(ambience_data.get("volume", 0.25))
            amb_path = self.resolve_soundscape_path(amb_type, ambience_data.get("custom", ""))

        elements = []
        for l in lines:
            take_id = l["approved"]
            if not take_id:
                with self.connection() as db:
                    t_row = db.execute("SELECT id FROM takes WHERE line=? ORDER BY rowid DESC LIMIT 1", (l["id"],)).fetchone()
                    take_id = t_row["id"] if t_row else None

            if take_id:
                try:
                    audio_path = self.composite_media(take_id)
                except Exception:
                    audio_path = self.media(take_id)
                elements.append({
                    "id": l["id"],
                    "type": l.get("line_type", "dialogue"),
                    "speaker": l["speaker"],
                    "audio_path": str(audio_path),
                })
            elif l.get("line_type") == "music" and l.get("music_track"):
                m_path = self.resolve_music_path(l["music_track"])
                if m_path.is_file():
                    elements.append({
                        "id": l["id"],
                        "type": "music",
                        "speaker": "Musical Score",
                        "audio_path": str(m_path),
                    })

        if not elements:
            raise Problem(409, "None of the lines in this scene have a recording. Render at least one take.")

        wav_bytes, duration = mix_entire_scene(
            elements=elements,
            ambience_path=amb_path,
            ambience_volume=amb_vol,
            pause_between_sec=0.45,
        )

        filename = f"scene_{scene_id}_master.wav"
        out_file = self.root / "media" / filename
        out_file.write_bytes(wav_bytes)

        with self.connection(True) as db:
            db.execute("UPDATE scenes SET composite_media=? WHERE id=?", (filename, scene_id))

        return filename, duration

    def scene_master_media(self, scene_id: str) -> Path:
        with self.connection() as db:
            row = db.execute("SELECT composite_media FROM scenes WHERE id=?", (scene_id,)).fetchone()
            if not row:
                raise Problem(404, "Scene not found.")
        if row["composite_media"]:
            f = self.root / "media" / row["composite_media"]
            if f.is_file():
                return f
        filename, _ = self.render_scene_master(scene_id)
        return self.root / "media" / filename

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
                          description: str = "", project: str = "") -> dict:
        name = " ".join(name.split())
        category = " ".join(category.split()) or "Custom"
        description = description.strip()
        kind = kind.strip().lower()
        extension = extension.strip().lower()
        if not 1 <= len(name) <= 100 or len(category) > 60 or len(description) > 500:
            raise Problem(422, "Enter a sound name and keep its notes concise.")
        if kind not in {"ambience", "foley", "music"}:
            raise Problem(422, "Choose ambience, sound effect, or music.")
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
        import time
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
                    id,name,kind,category,filename,created_at,description,project,duration,archived
                    ) VALUES(?,?,?,?,?,?,?,?,?,0)""",
                (sid, name, kind, category, filename, time.time(), description, project, duration),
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
            "source": "upload",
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
