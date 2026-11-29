"""AI Voice Profiler and Role Predictor for Character Voices.

Predicts acoustic conditioning attributes (base studio seed, pitch shift,
timbre color, emotion preset, sound texture, delivery cadence, and bespoke audition dialogue)
from character role, personality traits, physical look, and optional reference artwork.
"""

import base64
import json
import os
import re
import urllib.error
import urllib.request

from .provider import NoRedirect, PRESETS
from .store import CAST

VOICE_ARCHETYPES = {
    "stuttering": {
        "vocal_pattern": "Stuttering & Anxious Cadence",
        "seed": "Theo",
        "pitch": 1,
        "color": 2,
        "emotion": "fear",
        "sound": "Slightly breathy, nervous vocal register with variable throat tension and rapid air recovery",
        "delivery": "Hesitant cadence marked by glottal restarts, stuttering sound repetitions ('w-wait', 'b-but'), and anxious micro-pauses",
        "audition": "W-wait, please! I... I didn't touch anything! It just... it st-started making that sound on its own!",
        "rationale": "Anxious and hesitant characters benefit from an elevated pitch (+1 st), bright acoustic presence (+2 dB), and rapid stuttering cadence that highlights vocal vulnerability.",
    },
    "bass": {
        "vocal_pattern": "Deep Bass & Heavy Chest Resonance",
        "seed": "Ben",
        "pitch": -3,
        "color": -3,
        "emotion": "calm",
        "sound": "Deep resonant bass with pronounced chest resonance, gravelly lower frequencies, and authoritative weight",
        "delivery": "Slow, grounded tempo with heavy pauses between thoughts and deliberate emphasis on hard consonants",
        "audition": "Step into the light. In this quarter, nobody makes a move without my say-so.",
        "rationale": "A formidable, grounded character calls for a lowered fundamental pitch (-3 st), warm sub-bass color (-3 dB), and slow, imposing pauses.",
    },
    "childish": {
        "vocal_pattern": "Childish & High-Pitched Energy",
        "seed": "Theo",
        "pitch": 3,
        "color": 4,
        "emotion": "playful",
        "sound": "High-register youthful timbre with light head-voice projection, bright vowel formants, and exuberant breath",
        "delivery": "Brisk, bouncy pace with excited upward pitch inflections, breathless run-on phrasing, and lively energy",
        "audition": "Look at the size of that tree! Bet I can climb all the way to the top before you even count to ten!",
        "rationale": "Youthful and childish characters require an elevated pitch register (+3 st) with bright high-shelf boost (+4 dB) to simulate smaller vocal tract dimensions.",
    },
    "elder": {
        "vocal_pattern": "Weathered Elder & Warm Resonance",
        "seed": "Mara",
        "pitch": -1,
        "color": -1,
        "emotion": "gentle",
        "sound": "Seasoned, warm voice with delicate vocal fry, textured breathiness, and a soothing, grounded center",
        "delivery": "Unrushed, contemplative tempo with gentle rhythmic pauses and nurturing, patient cadence",
        "audition": "Patience, little one. The river carves through stone not by fury, but by enduring.",
        "rationale": "Elderly and mentor roles project wisdom through a relaxed, slightly lowered pitch (-1 st), mellow timbre (-1 dB), and gentle pacing.",
    },
    "sinister": {
        "vocal_pattern": "Raspy & Cold Menace",
        "seed": "Ben",
        "pitch": -2,
        "color": 1,
        "emotion": "angry",
        "sound": "Gritty, controlled baritone with rasping vocal cord friction, dry resonance, and quiet threat",
        "delivery": "Chillingly steady, hushed delivery with deliberate elongation of sibilants and quiet, calculated pauses",
        "audition": "You honestly believed you had escaped me? How delightfully naive.",
        "rationale": "Antagonistic and menacing personas project quiet terror through a dark pitch (-2 st) paired with cutting consonant friction (+1 dB).",
    },
    "fast_comedic": {
        "vocal_pattern": "Fast-Talking & Sarcastic Staccato",
        "seed": "Theo",
        "pitch": 1,
        "color": 1,
        "emotion": "playful",
        "sound": "Crisp, punchy vocal articulation with dynamic pitch hops and sharp, sarcastic undertones",
        "delivery": "Rapid-fire staccato delivery, clipped phrasing, and arched cynical inflections with comedic timing",
        "audition": "Right, plan A is dead, plan B is on fire, so we're pivoting straight to plan C. Try to keep up!",
        "rationale": "Fast-talking comedic and neurotic characters thrive on punchy articulation, slightly elevated pitch (+1 st), and rapid staccato phrasing.",
    },
    "regal": {
        "vocal_pattern": "Regal & Commanding Presence",
        "seed": "Mara",
        "pitch": 0,
        "color": 0,
        "emotion": "calm",
        "sound": "Full-bodied, dignified resonance with pristine diction, noble posture, and balanced harmonic clarity",
        "delivery": "Commanding, articulate speech with formal rhythmic cadence and unshakeable sentence finals",
        "audition": "You stand before the high council. Speak with absolute truth, or do not speak at all.",
        "rationale": "Noble, aristocratic, or formal leadership roles benefit from balanced pitch and neutral timbre with pristine articulation.",
    },
    "whisper": {
        "vocal_pattern": "Hushed & Conspiratorial Whisper",
        "seed": "Theo",
        "pitch": 0,
        "color": 3,
        "emotion": "calm",
        "sound": "Airy, intimate whisper register with close-mic presence and delicate sibilant clarity",
        "delivery": "Low volume, secretive cadence with elongated soft pauses and hushed urgency",
        "audition": "Keep your voice down. The guards are changing watch at the eastern gate. Now is our only chance.",
        "rationale": "Stealthy, conspiratorial characters rely on high air-to-tone ratio with boosted presence (+3 dB) for clear whisper intelligibility.",
    },
}


def heuristic_predict(
    role: str = "",
    personality: str = "",
    look: str = "",
    movie: str = "",
    character_name: str = "",
) -> dict:
    combined = f"{role} {personality} {look}".lower()
    words = set(re.findall(r"[a-z]+", combined))

    # Keyword indicators
    stutter_words = {"stutter", "stuttering", "stammer", "stammering", "nervous", "hesitant", "anxious", "fidgety", "trembling", "timid", "fearful", "insecure"}
    bass_words = {"bass", "deep", "low", "baritone", "booming", "gruff", "gravel", "gravelly", "growl", "heavy", "hulking", "giant", "beast", "brute", "detective", "boss", "godfather", "warrior", "tough", "bulky", "burly"}
    childish_words = {"child", "kid", "childish", "little", "small", "young", "boy", "girl", "squeaky", "teen", "youth", "hyper", "innocent", "playful", "cute", "mischievous"}
    elder_words = {"elder", "elderly", "old", "grandmother", "grandfather", "granny", "ancient", "mentor", "wise", "matriarch", "patriarch", "crone", "seasoned", "veteran"}
    sinister_words = {"villain", "sinister", "raspy", "evil", "wicked", "cold", "creepy", "assassin", "cruel", "menacing", "demon", "dark", "scheming", "vicious"}
    comedic_words = {"fast", "comedic", "comedy", "sarcastic", "witty", "sharp", "dry", "cynical", "quirky", "salesman", "chatterbox", "hyperactive"}
    regal_words = {"queen", "king", "regal", "royal", "noble", "princess", "prince", "lord", "lady", "dignified", "emperor", "empress", "commanding", "ruler"}
    whisper_words = {"whisper", "whispering", "hushed", "secretive", "stealthy", "spy", "shadow", "quiet", "covert"}

    female_words = {"female", "woman", "girl", "lady", "queen", "princess", "mother", "daughter", "she", "her", "sister", "aunt", "grandmother", "heroine"}
    male_words = {"male", "man", "boy", "guy", "king", "prince", "father", "son", "he", "him", "brother", "uncle", "grandfather", "hero"}

    is_female = len(words & female_words) > len(words & male_words)

    # Score each archetype
    scores = {
        "stuttering": len(words & stutter_words) * 3,
        "bass": len(words & bass_words) * 3,
        "childish": len(words & childish_words) * 3,
        "elder": len(words & elder_words) * 3,
        "sinister": len(words & sinister_words) * 3,
        "fast_comedic": len(words & comedic_words) * 2.5,
        "regal": len(words & regal_words) * 2.5,
        "whisper": len(words & whisper_words) * 2.5,
    }

    # Pick top match or default by gender
    best_key = max(scores, key=lambda k: scores[k])
    if scores[best_key] == 0:
        best_key = "elder" if is_female else "bass"

    arch = VOICE_ARCHETYPES[best_key].copy()

    # Gender adjustments for seeds
    if is_female:
        if best_key in ("bass", "sinister"):
            arch["seed"] = "Mara"
            arch["pitch"] = max(arch["pitch"], -2)
        elif best_key in ("elder", "regal"):
            arch["seed"] = "Mara"

    # Auto name suggestion if empty
    name = character_name.strip()
    if not name:
        if role:
            name = role.split()[0].capitalize()
        elif best_key == "bass":
            name = "Garrick"
        elif best_key == "childish":
            name = "Toby"
        elif best_key == "stuttering":
            name = "Barnaby"
        elif best_key == "elder":
            name = "Eldress Martha"
        elif best_key == "sinister":
            name = "Vesper"
        else:
            name = "Rowan"

    # Generate bespoke brief
    brief = (
        f"{name} is a {role or arch['vocal_pattern']}. "
        f"Personality: {personality or 'Distinct character role'}. "
        f"Appearance: {look or 'Characteristic presence'}."
    )

    return {
        "name": name,
        "role": role,
        "personality": personality,
        "look": look,
        "movie": movie,
        "vocal_pattern": arch["vocal_pattern"],
        "seed": arch["seed"],
        "pitch": arch["pitch"],
        "color": arch["color"],
        "emotion": arch["emotion"],
        "sound": arch["sound"],
        "delivery": arch["delivery"],
        "audition": arch["audition"],
        "brief": brief,
        "rationale": arch["rationale"],
    }


def ai_predict_voice(
    role: str = "",
    personality: str = "",
    look: str = "",
    movie: str = "",
    character_name: str = "",
    image_bytes: bytes | None = None,
    image_type: str | None = None,
) -> dict:
    """Predict character voice attributes using OpenAI multimodal vision/GPT if configured, or heuristic engine."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return heuristic_predict(role, personality, look, movie, character_name)

    instructions = (
        "You are an expert voice casting director and acoustic performance designer for film, television and audio drama.\n"
        "Your task: Given a character's role, personality traits, visual appearance/look, and an optional character reference image, "
        "predict their vocal performance patterns (e.g. deep resonant bass, childish/high register, nervous stuttering cadence, raspy menace) "
        "and map them into precise acoustic conditioning controls that the Chatterbox speech synthesis model expects.\n\n"
        "Acoustic Controls Schema:\n"
        "- seed: MUST be one of 'Theo' (young, quick, bright, energetic, stuttering), 'Mara' (warm, mature, elder, gentle, measured), 'Ben' (deep, gruff, baritone/bass, heavy)\n"
        "- pitch: integer from -5 to +5 semitones (-5 to -2 for deep bass/gritty, 0 for natural, +2 to +5 for childish/squeaky)\n"
        "- color: integer from -9 to +9 dB high-shelf brightness (-9 to -2 for muffled/chest bass warmth, 0 for neutral, +2 to +6 for airy/piercing)\n"
        "- emotion: MUST be one of 'neutral', 'calm', 'bored', 'gentle', 'happy', 'playful', 'angry', 'sad', 'fear', 'panic'\n"
        "- vocal_pattern: short descriptive title of the vocal pattern (e.g. 'Deep Bass Voice', 'Childish High Register', 'Stuttering & Hesitant Cadence')\n"
        "- sound: concrete acoustic description of timbre, pitch register, accent, resonance (1-2 sentences, max 300 chars)\n"
        "- delivery: speech cadence, rhythm, pauses, stuttering repetitions or breathing patterns (1-2 sentences, max 300 chars)\n"
        "- audition: a compelling audition sentence (max 220 chars) that vividly showcases this character's role, tone, and vocal pattern (include stutters like 'w-what' or pauses if applicable)\n"
        "- brief: 1-2 sentence background brief describing who is speaking and their mindset (max 500 chars)\n"
        "- rationale: 1-2 sentence explanation connecting their visual look, role, and personality to these acoustic choices\n"
    )

    user_text = (
        f"Character Name: {character_name or 'Unspecified'}\n"
        f"Movie / Production: {movie or 'General Studio'}\n"
        f"Character Role: {role or 'Unspecified'}\n"
        f"Personality & Voice Pattern: {personality or 'Unspecified'}\n"
        f"Physical Look & Age: {look or 'Unspecified'}\n"
    )

    content_parts = []
    if image_bytes and image_type:
        b64 = base64.b64encode(image_bytes).decode()
        mime = f"image/{image_type}"
        content_parts.append({
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{b64}"},
        })
        user_text += "\nAnalyze the character's facial expression, perceived age, physical build, and costume from the attached artwork."

    content_parts.append({"type": "text", "text": user_text})

    schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "vocal_pattern": {"type": "string"},
            "seed": {"type": "string", "enum": list(CAST.keys())},
            "pitch": {"type": "integer", "minimum": -5, "maximum": 5},
            "color": {"type": "integer", "minimum": -9, "maximum": 9},
            "emotion": {"type": "string", "enum": list(PRESETS)},
            "sound": {"type": "string"},
            "delivery": {"type": "string"},
            "audition": {"type": "string"},
            "brief": {"type": "string"},
            "rationale": {"type": "string"},
        },
        "required": [
            "name",
            "vocal_pattern",
            "seed",
            "pitch",
            "color",
            "emotion",
            "sound",
            "delivery",
            "audition",
            "brief",
            "rationale",
        ],
        "additionalProperties": False,
    }

    payload = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": content_parts},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "voice_prediction",
                "strict": True,
                "schema": schema,
            },
        },
        "temperature": 0.3,
    }

    try:
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            json.dumps(payload).encode(),
            {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=45) as resp:
            data = json.load(resp)
            content = data["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            # Ensure safety defaults
            if parsed.get("seed") not in CAST:
                parsed["seed"] = "Ben" if "bass" in parsed.get("vocal_pattern", "").lower() else "Theo"
            if parsed.get("emotion") not in PRESETS:
                parsed["emotion"] = "calm"
            parsed["pitch"] = max(-5, min(5, int(parsed.get("pitch", 0))))
            parsed["color"] = max(-9, min(9, int(parsed.get("color", 0))))
            parsed["role"] = role
            parsed["personality"] = personality
            parsed["look"] = look
            parsed["movie"] = movie
            return parsed
    except Exception:
        # Fallback to heuristic predictor gracefully
        return heuristic_predict(role, personality, look, movie, character_name)
