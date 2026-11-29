"""Immutable character versions inside the creator's studio database."""

import hashlib
import json
import os
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .provider import PRESETS, ProviderFailure, reference_format
from .store import CAST, Problem, identifier


class VoiceProfile(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=60)
    movie: str = Field(default="", max_length=100)
    role: str = Field(default="", max_length=300)
    personality: str = Field(default="", max_length=500)
    look: str = Field(default="", max_length=500)
    image: str = Field(default="", max_length=200)
    vocal_pattern: str = Field(default="", max_length=100)
    brief: str = Field(default="", max_length=1200)
    sound: str = Field(default="", max_length=400)
    delivery: str = Field(default="", max_length=400)
    emotion: str = "neutral"
    audition: str = Field(min_length=1, max_length=250)
    correction: str = Field(default="", max_length=600)
    basis: str = "auto"
    authorized: bool = False
    parent: str = ""
    based_on: str = ""
    seed: str = "Theo"
    pitch: int = Field(default=0, ge=-5, le=5)
    color: int = Field(default=0, ge=-9, le=9)
    # AI-generated reference voice (basis "ai"): the OpenAI base voice and the
    # script it performed, kept so a later version can regenerate it.
    openai_voice: str = Field(default="", max_length=20)
    reference_script: str = Field(default="", max_length=400)


def starting_voice(profile):
    words = set(
        re.findall(
            r"[a-z]+",
            (
                profile.role
                + " "
                + profile.personality
                + " "
                + profile.look
                + " "
                + profile.brief
                + " "
                + profile.sound
                + " "
                + profile.delivery
            ).lower(),
        )
    )
    traits = {
        "Theo": {"young", "bright", "quick", "playful", "child", "cheeky", "stutter", "nervous", "kid"},
        "Mara": {"warm", "gentle", "elder", "patient", "soft", "calm", "measured", "grandmother", "queen"},
        "Ben": {"deep", "low", "gruff", "gravelly", "rough", "baritone", "bass", "heavy"},
    }
    return max(traits, key=lambda name: len(words & traits[name]))


def save_version(store, profile, audio=None, character=None):
    if profile.emotion not in PRESETS:
        raise Problem(422, "Choose an available emotion.")
    upload_type = None
    if profile.basis == "ai":
        from .voice_profiler import VOICES
        if profile.openai_voice not in VOICES:
            raise Problem(422, "Choose one of the AI base voices.")
        profile.authorized = True  # synthetic voice, generated for this character
    if profile.basis in ("upload", "design", "ai"):
        if not profile.authorized or not audio:
            raise Problem(
                422, "Attach a reference and confirm permission to use this voice."
            )
        try:
            upload_type = reference_format(audio)
        except ProviderFailure as exc:
            raise Problem(422, str(exc)) from None
    elif audio is not None:
        raise Problem(422, "Choose uploaded reference as the voice source.")

    version_id = identifier()
    if profile.basis == "design" and profile.seed not in CAST:
        raise Problem(422, "Choose a studio voice for shaping.")
    fields = profile.model_dump(exclude={"parent", "based_on"})
    with store.connection(True) as db:
        last = None
        if character:
            last = db.execute(
                "SELECT * FROM voice_versions WHERE character=? ORDER BY version DESC LIMIT 1",
                (character,),
            ).fetchone()
            if not last:
                raise Problem(404, "Character not found.")
            if last["id"] != profile.parent:
                raise Problem(
                    409, "A newer version exists. Reopen the character to edit it."
                )
            if profile.based_on:
                last_source = db.execute(
                    "SELECT * FROM voice_versions WHERE id=? AND character=?",
                    (profile.based_on, character),
                ).fetchone()
                if not last_source:
                    raise Problem(422, "Choose a version of this character.")
            else:
                last_source = last
        else:
            character = identifier()
            db.execute("INSERT INTO characters(id,active) VALUES(?,?)", (character, version_id))
        if upload_type:
            reference = hashlib.sha256(audio).hexdigest() + "." + upload_type
            directory = store.root / "references"
            directory.mkdir(exist_ok=True)
            target = directory / reference
            if not target.exists():
                temp = directory / (version_id + ".tmp")
                try:
                    temp.write_bytes(audio)
                    os.replace(temp, target)
                finally:
                    temp.unlink(missing_ok=True)
        elif profile.basis == "keep" and last:
            reference = last_source["reference"]
            prior = json.loads(last_source["profile"])
            for key in ("basis", "authorized", "seed", "pitch", "color"):
                fields[key] = prior.get(key, fields[key])
        elif profile.basis == "auto":
            reference = starting_voice(profile)
        elif profile.basis in CAST:
            reference = profile.basis
        else:
            raise Problem(422, "Choose a starting voice or upload a reference.")
        fields["reference_label"] = (
            reference
            if reference in CAST
            else "Uploaded " + Path(reference).suffix[1:].upper()
        )
        if fields["basis"] == "design":
            fields["reference_label"] = f"Studio design · {fields['seed']}"
        if fields["basis"] == "ai":
            fields["reference_label"] = f"AI voice · {fields['openai_voice']}"
        version = last["version"] + 1 if last else 1
        db.execute(
            "INSERT INTO voice_versions(id,character,version,profile,reference) VALUES(?,?,?,?,?)",
            (version_id, character, version, json.dumps(fields), reference),
        )
        # Auditions share the durable render queue and review pipeline with scene lines.
        db.execute(
            "INSERT INTO lines(id,scene,shot,speaker,text,voice,note,emotion,seconds,revision,approved,emotion_arc,ambience,foley) VALUES(?,NULL,'audition',?,?,?,?,?,NULL,1,NULL,'[]','','[]')",
            (
                version_id,
                profile.name,
                profile.audition,
                version_id,
                "",
                profile.emotion,
            ),
        )
    return {"id": version_id, "character": character}


def select_version(store, character, version):
    with store.connection(True) as db:
        if not db.execute(
            "SELECT 1 FROM voice_versions WHERE id=? AND character=?",
            (version, character),
        ).fetchone():
            raise Problem(404, "Character version not found.")
        db.execute("UPDATE characters SET active=? WHERE id=?", (version, character))


def set_archived(store, character, archived):
    with store.connection(True) as db:
        if not db.execute(
            "SELECT 1 FROM characters WHERE id=?", (character,)
        ).fetchone():
            raise Problem(404, "Character not found.")
        if archived:
            db.execute(
                "INSERT OR IGNORE INTO archived_characters(character) VALUES(?)", (character,)
            )
        else:
            db.execute(
                "DELETE FROM archived_characters WHERE character=?", (character,)
            )
