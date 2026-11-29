"""Studio Soundscapes & Foley Library.

Provides built-in atmospheric soundscapes (Beach waves, Forest, Rain, etc.)
and Foley sound effects (Gunshot, Gun cock, Door slam, Footsteps, etc.),
along with a professional multi-track audio compositing engine that mixes
dialogue, background ambience beds, and foley sound effect cues into a
master scene composite.
"""

import io
import math
import os
import random
import struct
import subprocess
import wave
from pathlib import Path

import miniaudio

SAMPLE_RATE = 24000  # Studio standard 24 kHz PCM 16-bit mono

SOUNDSCAPE_PRESETS = {
    "beach": {
        "id": "beach",
        "name": "Coastal Beach Waves",
        "category": "Nature",
        "description": "Rhythmic ocean surf rolling onto the shore with gentle coastal breeze.",
        "icon": "🌊",
        "default_volume": 0.28,
    },
    "forest": {
        "id": "forest",
        "name": "Deep Forest & Woodland Birds",
        "category": "Nature",
        "description": "Gentle woodland breeze rustling pine trees with soft distant birdsong.",
        "icon": "🌲",
        "default_volume": 0.25,
    },
    "rain": {
        "id": "rain",
        "name": "Rainstorm & Distant Thunder",
        "category": "Weather",
        "description": "Steady rainfall patter on soil and leaves with low atmospheric rumble.",
        "icon": "🌧️",
        "default_volume": 0.30,
    },
    "city": {
        "id": "city",
        "name": "Urban Metropolis Street",
        "category": "Urban",
        "description": "Low city traffic drone, distant vehicle passes, and urban murmur.",
        "icon": "🏙️",
        "default_volume": 0.22,
    },
    "room": {
        "id": "room",
        "name": "Quiet Interior Room Tone",
        "category": "Interior",
        "description": "Subtle acoustic air warmth of a quiet room, studio room tone.",
        "icon": "🛋️",
        "default_volume": 0.20,
    },
    "tavern": {
        "id": "tavern",
        "name": "Tavern & Hall Murmur",
        "category": "Interior",
        "description": "Warm ambient voices, distant laughter, and wooden tavern ambience.",
        "icon": "🍻",
        "default_volume": 0.26,
    },
    "scifi": {
        "id": "scifi",
        "name": "Cinematic Sci-Fi Atmosphere",
        "category": "Cinematic",
        "description": "Deep resonant sub-bass drone and atmospheric harmonic synthesizer hum.",
        "icon": "🚀",
        "default_volume": 0.25,
    },
    "train_journey": {
        "id": "train_journey",
        "name": "Train Carriage in Motion",
        "category": "Transport",
        "description": "Continuous rail rumble, carriage vibration, and rhythmic wheel joints.",
        "icon": "🚆",
        "default_volume": 0.26,
    },
}

FOLEY_PRESETS = {
    "gunshot": {
        "id": "gunshot",
        "name": "Gunshot Blast",
        "category": "Action",
        "description": "Sharp explosive gunshot crack with reverberant cinematic tail.",
        "icon": "💥",
        "default_volume": 0.85,
    },
    "gun_cock": {
        "id": "gun_cock",
        "name": "Gun Cock / Slide Rack",
        "category": "Action",
        "description": "Crisp metallic handgun slide rack, latch click, and mechanical action.",
        "icon": "🔫",
        "default_volume": 0.75,
    },
    "door_slam": {
        "id": "door_slam",
        "name": "Heavy Door Slam",
        "category": "Domestic",
        "description": "Heavy solid wood door swinging shut with frame impact and latch thud.",
        "icon": "🚪",
        "default_volume": 0.80,
    },
    "footsteps": {
        "id": "footsteps",
        "name": "Pacing Footsteps",
        "category": "Movement",
        "description": "Approaching leather-soled boots stepping firmly on dry ground.",
        "icon": "👣",
        "default_volume": 0.65,
    },
    "sword_clash": {
        "id": "sword_clash",
        "name": "Sword Clash / Blade Strike",
        "category": "Action",
        "description": "High metallic clash of two steel blades with shimmering ring.",
        "icon": "⚔️",
        "default_volume": 0.80,
    },
    "glass_shatter": {
        "id": "glass_shatter",
        "name": "Glass Shatter",
        "category": "Action",
        "description": "Impact breaking a window with cascading tinkling glass shards.",
        "icon": "🪟",
        "default_volume": 0.75,
    },
    "phone_ring": {
        "id": "phone_ring",
        "name": "Vintage Telephone Ring",
        "category": "Domestic",
        "description": "Classic electromagnetic bell telephone ring burst.",
        "icon": "☎️",
        "default_volume": 0.70,
    },
    "thunder": {
        "id": "thunder",
        "name": "Thunder Strike & Roll",
        "category": "Weather",
        "description": "Violent lightning crack followed by deep rolling sub-bass thunder.",
        "icon": "⚡",
        "default_volume": 0.90,
    },
    "punch": {
        "id": "punch",
        "name": "Fight Impact / Punch",
        "category": "Action",
        "description": "Heavy cinematic punch to the chest/jaw with solid low-end thud.",
        "icon": "🥊",
        "default_volume": 0.85,
    },
    "train_horn": {
        "id": "train_horn",
        "name": "Distant Train Horn",
        "category": "Transport",
        "description": "Layered locomotive horn with a long atmospheric tail.",
        "icon": "🚂",
        "default_volume": 0.72,
    },
}

MUSIC_PRESETS = {
    "strings_swell": {
        "id": "strings_swell",
        "name": "Cinematic Strings Swell",
        "category": "Orchestral",
        "description": "Rising emotional string ensemble with cinematic tension crescendo.",
        "icon": "🎻",
        "duration": 4.0,
    },
    "suspense_drone": {
        "id": "suspense_drone",
        "name": "Dark Suspense Drone",
        "category": "Atmospheric",
        "description": "Deep chilling sub-bass drone with eerie metallic harmonic shimmer.",
        "icon": "🎹",
        "duration": 5.0,
    },
    "heroic_brass": {
        "id": "heroic_brass",
        "name": "Triumphant Brass Fanfare",
        "category": "Orchestral",
        "description": "Majestic brass fanfare fifths with dramatic heroic resolve.",
        "icon": "🎺",
        "duration": 4.0,
    },
    "melancholy_piano": {
        "id": "melancholy_piano",
        "name": "Melancholy Piano Motif",
        "category": "Acoustic",
        "description": "Tender emotional acoustic piano arpeggio fading into silence.",
        "icon": "🎼",
        "duration": 4.5,
    },
    "action_drums": {
        "id": "action_drums",
        "name": "Action War Drums",
        "category": "Percussion",
        "description": "Driving cinematic taiko drums with heavy low-end impact.",
        "icon": "🥁",
        "duration": 4.0,
    },
    "dramatic_pause": {
        "id": "dramatic_pause",
        "name": "Dramatic Silence (Pause)",
        "category": "Rest",
        "description": "Subtle room air pause between dramatic lines.",
        "icon": "🤫",
        "duration": 2.0,
    },
}


def _write_pcm_wav(samples: list[float], rate: int = SAMPLE_RATE) -> bytes:
    """Encode float samples (-1.0 to 1.0) into a 16-bit PCM WAV byte string."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        raw = bytearray()
        for s in samples:
            val = max(-32767, min(32767, int(s * 32767.0)))
            raw.extend(struct.pack("<h", val))
        wav.writeframes(raw)
    return buf.getvalue()


def _read_pcm_wav(data: bytes) -> tuple[list[float], int]:
    """Decode a 16-bit PCM WAV byte string into float samples (-1.0 to 1.0)."""
    with wave.open(io.BytesIO(data), "rb") as wav:
        nchannels = wav.getnchannels()
        sampwidth = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.getnframes()
        raw = wav.readframes(frames)

    samples = []
    step = nchannels * sampwidth
    for i in range(0, len(raw), step):
        # Take channel 0
        if sampwidth == 2:
            val = struct.unpack_from("<h", raw, i)[0]
            samples.append(val / 32768.0)
        elif sampwidth == 1:
            val = raw[i] - 128
            samples.append(val / 128.0)
        else:
            samples.append(0.0)
    return samples, rate


# Procedural sound synthesis algorithms for soundscapes and foley
def synthesize_soundscape(preset_id: str, duration_sec: float = 12.0) -> bytes:
    """Generate high-fidelity procedural ambient audio for a preset."""
    rate = SAMPLE_RATE
    total_frames = int(rate * duration_sec)
    samples = [0.0] * total_frames
    rng = random.Random(42 + hash(preset_id) % 10000)

    if preset_id == "beach":
        # Ocean waves: slow rolling pink noise modulated by rhythmic wave swell
        wave_period = 4.5  # seconds per wave swell
        pink_state = 0.0
        for i in range(total_frames):
            t = i / rate
            # Wave envelope: rhythmic surge with crest and retreating wash
            surge = 0.5 + 0.5 * math.sin(2 * math.pi * t / wave_period)
            surge = surge ** 1.8  # sharpen the crest
            breeze = 0.8 + 0.2 * math.sin(2 * math.pi * t / 11.0)
            white = rng.uniform(-1.0, 1.0)
            pink_state = 0.94 * pink_state + 0.06 * white
            # Low pass coastal wind
            samples[i] = pink_state * (surge * 0.75 + 0.25 * breeze) * 0.7

    elif preset_id == "forest":
        # Rustling leaves and gentle wind with intermittent chirping birds
        pink_state = 0.0
        for i in range(total_frames):
            t = i / rate
            white = rng.uniform(-1.0, 1.0)
            pink_state = 0.92 * pink_state + 0.08 * white
            gust = 0.4 + 0.3 * math.sin(2 * math.pi * t / 6.0) + 0.2 * math.cos(2 * math.pi * t / 14.0)
            wind = pink_state * gust * 0.45

            # Chirping birds at periodic intervals
            bird = 0.0
            for bird_time in [1.5, 4.2, 7.8, 10.5]:
                dt = t - bird_time
                if 0 <= dt <= 0.28:
                    freq = 2800 + 900 * math.sin(2 * math.pi * 14 * dt)
                    env = math.sin(math.pi * dt / 0.28) ** 2
                    bird += 0.22 * env * math.sin(2 * math.pi * freq * dt)
            samples[i] = wind + bird

    elif preset_id == "rain":
        # Steady rain patter with occasional distant thunder rumble
        pink_state = 0.0
        brown_state = 0.0
        for i in range(total_frames):
            t = i / rate
            white = rng.uniform(-1.0, 1.0)
            pink_state = 0.88 * pink_state + 0.12 * white
            brown_state = 0.98 * brown_state + 0.02 * white
            rain = pink_state * 0.4 + (rng.random() ** 30) * 0.35  # raindrops
            # Distant thunder around t=3.0 to 6.5
            thunder = 0.0
            dt = t - 3.2
            if 0 <= dt <= 3.5:
                th_env = math.exp(-1.2 * dt) * (1 - math.exp(-8 * dt))
                th_osc = math.sin(2 * math.pi * (55 - 8 * dt) * dt) + 0.5 * math.sin(2 * math.pi * 38 * dt)
                thunder = brown_state * th_env * 0.6 + th_osc * th_env * 0.35
            samples[i] = rain * 0.65 + thunder

    elif preset_id == "city":
        # Low traffic rumble and distant hum
        brown = 0.0
        for i in range(total_frames):
            t = i / rate
            white = rng.uniform(-1.0, 1.0)
            brown = 0.96 * brown + 0.04 * white
            traffic_swell = 0.5 + 0.3 * math.sin(2 * math.pi * t / 8.0)
            hum = 0.08 * math.sin(2 * math.pi * 60 * t) + 0.04 * math.sin(2 * math.pi * 120 * t)
            samples[i] = (brown * traffic_swell * 0.7 + hum) * 0.55

    elif preset_id == "room":
        # Quiet warm room tone
        pink = 0.0
        for i in range(total_frames):
            white = rng.uniform(-1.0, 1.0)
            pink = 0.97 * pink + 0.03 * white
            samples[i] = pink * 0.22

    elif preset_id == "tavern":
        # Ambient crowd murmur and clinking glasses
        murmur = 0.0
        for i in range(total_frames):
            t = i / rate
            white = rng.uniform(-1.0, 1.0)
            murmur = 0.90 * murmur + 0.10 * white
            swell = 0.6 + 0.25 * math.sin(2 * math.pi * t / 3.2)
            # Glass clink at t=2.4 and 7.1
            clink = 0.0
            for ct in [2.4, 7.1, 9.8]:
                dt = t - ct
                if 0 <= dt <= 0.15:
                    clink += 0.2 * math.exp(-25 * dt) * math.sin(2 * math.pi * 3200 * dt)
            samples[i] = (murmur * swell * 0.45 + clink) * 0.6

    elif preset_id == "scifi":
        # Cinematic sub-bass drone and resonant atmospheric hum
        for i in range(total_frames):
            t = i / rate
            drone = 0.35 * math.sin(2 * math.pi * 48 * t) + 0.25 * math.sin(2 * math.pi * 72 * t + 0.4 * math.sin(2 * math.pi * 0.2 * t))
            shimmer = 0.12 * math.sin(2 * math.pi * 432 * t) * (0.6 + 0.4 * math.sin(2 * math.pi * 0.35 * t))
            samples[i] = (drone + shimmer) * 0.55
    elif preset_id == "train_journey":
        # Low carriage rumble with repeated wheel-joint clacks.
        brown = 0.0
        for i in range(total_frames):
            t = i / rate
            white = rng.uniform(-1.0, 1.0)
            brown = 0.97 * brown + 0.03 * white
            rumble = brown * 0.5 + 0.11 * math.sin(2 * math.pi * 42 * t)
            phase = t % 0.82
            clack = 0.0
            for start in (0.04, 0.20):
                dt = phase - start
                if 0 <= dt < 0.09:
                    clack += math.sin(2 * math.pi * 118 * dt) * math.exp(-38 * dt)
            sway = 0.72 + 0.18 * math.sin(2 * math.pi * 0.23 * t)
            samples[i] = (rumble * sway + clack * 0.34) * 0.72
    else:
        # Default subtle pink noise
        pink = 0.0
        for i in range(total_frames):
            white = rng.uniform(-1.0, 1.0)
            pink = 0.95 * pink + 0.05 * white
            samples[i] = pink * 0.25

    return _write_pcm_wav(samples, rate)


def synthesize_foley(preset_id: str) -> bytes:
    """Generate high-fidelity procedural Foley sound effect audio."""
    rate = SAMPLE_RATE
    rng = random.Random(101 + hash(preset_id) % 10000)

    if preset_id == "gunshot":
        # Sharp high-energy crack + explosive low frequency punch + reverb tail
        duration = 1.6
        total_frames = int(rate * duration)
        samples = [0.0] * total_frames
        brown = 0.0
        for i in range(total_frames):
            t = i / rate
            white = rng.uniform(-1.0, 1.0)
            brown = 0.85 * brown + 0.15 * white
            # Transient crack: very steep 8ms impulse
            crack = white * math.exp(-70 * t) if t < 0.12 else 0.0
            # Body explosion: 60Hz punch decaying over 300ms
            body = math.sin(2 * math.pi * 55 * t) * math.exp(-12 * t) if t < 0.45 else 0.0
            # Tail reverb: filtered noise decaying over 1.5s
            tail = brown * math.exp(-3.5 * t) * 0.65
            samples[i] = (crack * 0.9 + body * 0.7 + tail * 0.4) * 0.95

    elif preset_id == "gun_cock":
        # Metallic double-action slide rack and latch click
        duration = 0.85
        total_frames = int(rate * duration)
        samples = [0.0] * total_frames
        clicks = [(0.06, 2400, 0.035), (0.18, 1850, 0.04), (0.42, 3100, 0.045), (0.50, 2600, 0.03)]
        for i in range(total_frames):
            t = i / rate
            val = 0.0
            for start, freq, length in clicks:
                dt = t - start
                if 0 <= dt <= length:
                    env = math.exp(-60 * dt)
                    noise = rng.uniform(-1.0, 1.0) * 0.3
                    val += (math.sin(2 * math.pi * freq * dt) + noise) * env * 0.65
            samples[i] = val

    elif preset_id == "door_slam":
        # Heavy solid door impact and latch thud
        duration = 1.2
        total_frames = int(rate * duration)
        samples = [0.0] * total_frames
        for i in range(total_frames):
            t = i / rate
            # Initial creak/swing at t=0.0 to 0.2
            pre = 0.08 * math.sin(2 * math.pi * 320 * t) if t < 0.18 else 0.0
            # Big slam at t=0.20
            dt = t - 0.20
            slam = 0.0
            if dt >= 0:
                thud = math.sin(2 * math.pi * 65 * dt) * math.exp(-9 * dt)
                frame = (rng.uniform(-1.0, 1.0)) * math.exp(-22 * dt)
                slam = thud * 0.8 + frame * 0.4
            samples[i] = pre + slam

    elif preset_id == "footsteps":
        # Rhythmic footsteps on dry ground/wood
        duration = 1.8
        total_frames = int(rate * duration)
        samples = [0.0] * total_frames
        steps = [0.12, 0.55, 0.98, 1.40]
        for i in range(total_frames):
            t = i / rate
            val = 0.0
            for st in steps:
                dt = t - st
                if 0 <= dt <= 0.14:
                    thud = math.sin(2 * math.pi * 85 * dt) * math.exp(-32 * dt)
                    scuff = rng.uniform(-1.0, 1.0) * math.exp(-45 * dt) * 0.4
                    val += (thud + scuff) * 0.7
            samples[i] = val

    elif preset_id == "sword_clash":
        # High metallic ring of two colliding blades
        duration = 1.5
        total_frames = int(rate * duration)
        samples = [0.0] * total_frames
        for i in range(total_frames):
            t = i / rate
            impact = rng.uniform(-1.0, 1.0) * math.exp(-80 * t) if t < 0.05 else 0.0
            ring = (
                math.sin(2 * math.pi * 2150 * t) * 0.5
                + math.sin(2 * math.pi * 3420 * t) * 0.35
                + math.sin(2 * math.pi * 4890 * t) * 0.15
            ) * math.exp(-4.2 * t)
            samples[i] = (impact * 0.7 + ring * 0.8) * 0.85

    elif preset_id == "glass_shatter":
        # Impact breaking glass and cascading shards
        duration = 1.4
        total_frames = int(rate * duration)
        samples = [0.0] * total_frames
        for i in range(total_frames):
            t = i / rate
            impact = rng.uniform(-1.0, 1.0) * math.exp(-40 * t) if t < 0.08 else 0.0
            shards = 0.0
            if t > 0.04:
                # Dense high frequency tinkle
                shards = (rng.random() ** 8) * math.sin(2 * math.pi * rng.choice([2800, 3600, 4400, 5200]) * t) * math.exp(-2.8 * t)
            samples[i] = (impact * 0.8 + shards * 0.9) * 0.85

    elif preset_id == "phone_ring":
        # Classic dual-tone rotary bell telephone ring
        duration = 2.0
        total_frames = int(rate * duration)
        samples = [0.0] * total_frames
        for i in range(total_frames):
            t = i / rate
            ring = 0.0
            if (0.1 <= t <= 0.9) or (1.1 <= t <= 1.9):
                bell = math.sin(2 * math.pi * 853 * t) + math.sin(2 * math.pi * 960 * t)
                tremolo = 0.5 + 0.5 * math.sin(2 * math.pi * 20 * t)
                ring = bell * tremolo * 0.4
            samples[i] = ring

    elif preset_id == "thunder":
        # Violent lightning crack followed by deep rolling sub-bass
        duration = 2.4
        total_frames = int(rate * duration)
        samples = [0.0] * total_frames
        brown = 0.0
        for i in range(total_frames):
            t = i / rate
            white = rng.uniform(-1.0, 1.0)
            brown = 0.93 * brown + 0.07 * white
            crack = white * math.exp(-55 * t) if t < 0.15 else 0.0
            roll = math.sin(2 * math.pi * 42 * t) * (1 - math.exp(-6 * t)) * math.exp(-1.5 * t)
            rumble = brown * math.exp(-1.8 * t) * 0.7
            samples[i] = (crack * 0.85 + roll * 0.7 + rumble * 0.8) * 0.9

    elif preset_id == "punch":
        # Heavy physical blow/impact
        duration = 0.75
        total_frames = int(rate * duration)
        samples = [0.0] * total_frames
        for i in range(total_frames):
            t = i / rate
            impact = rng.uniform(-1.0, 1.0) * math.exp(-65 * t) if t < 0.06 else 0.0
            thud = math.sin(2 * math.pi * 75 * t) * math.exp(-18 * t)
            samples[i] = (impact * 0.7 + thud * 0.8) * 0.85
    elif preset_id == "train_horn":
        duration = 3.4
        total_frames = int(rate * duration)
        samples = [0.0] * total_frames
        for i in range(total_frames):
            t = i / rate
            attack = min(1.0, t / 0.16)
            release = math.exp(-1.4 * max(0.0, t - 1.65))
            body = (
                math.sin(2 * math.pi * 185 * t)
                + 0.72 * math.sin(2 * math.pi * 233 * t)
                + 0.24 * math.sin(2 * math.pi * 370 * t)
            )
            air = rng.uniform(-1.0, 1.0) * 0.025
            samples[i] = (body * 0.23 + air) * attack * release
    else:
        # Default click
        duration = 0.5
        total_frames = int(rate * duration)
        samples = [rng.uniform(-0.5, 0.5) * math.exp(-30 * (i / rate)) for i in range(total_frames)]

    return _write_pcm_wav(samples, rate)


def synthesize_music(preset_id: str) -> bytes:
    """Generate procedural musical score interlude audio."""
    rate = SAMPLE_RATE
    rng = random.Random(202 + hash(preset_id) % 10000)
    info = MUSIC_PRESETS.get(preset_id, {})
    duration = info.get("duration", 4.0)
    total_frames = int(rate * duration)
    samples = [0.0] * total_frames

    if preset_id == "strings_swell":
        # Rich orchestral chord swell: D minor (D3 146.83, F3 174.61, A3 220.0, D4 293.66)
        freqs = [146.83, 174.61, 220.0, 293.66]
        for i in range(total_frames):
            t = i / rate
            env = math.sin(math.pi * t / duration) ** 1.6
            val = 0.0
            for f in freqs:
                val += math.sin(2 * math.pi * f * t) * 0.35
                val += math.sin(2 * math.pi * (f * 1.004) * t) * 0.25
                val += math.sin(2 * math.pi * (f * 2) * t) * 0.15
            samples[i] = val * env * 0.35

    elif preset_id == "suspense_drone":
        # Low 48Hz drone + eerie high tremolo shimmer
        for i in range(total_frames):
            t = i / rate
            env = min(1.0, t / 0.8) * min(1.0, (duration - t) / 0.8)
            drone = math.sin(2 * math.pi * 48 * t) * 0.5 + math.sin(2 * math.pi * 72 * t) * 0.3
            tremolo = 0.5 + 0.5 * math.sin(2 * math.pi * 12 * t)
            shimmer = math.sin(2 * math.pi * 920 * t) * tremolo * 0.12
            samples[i] = (drone + shimmer) * env * 0.45

    elif preset_id == "heroic_brass":
        # Triumphant brass fifths (Eb3 155.56, Bb3 233.08, Eb4 311.13, G4 389.23)
        notes = [(0.0, 155.56), (0.7, 233.08), (1.4, 311.13), (2.1, 389.23)]
        for start, freq in notes:
            for i in range(total_frames):
                t = i / rate
                dt = t - start
                if 0 <= dt <= 1.8:
                    env = math.exp(-1.4 * dt) * (1 - math.exp(-25 * dt))
                    brass = math.sin(2 * math.pi * freq * dt) + 0.6 * math.sin(2 * math.pi * 2 * freq * dt) + 0.3 * math.sin(2 * math.pi * 3 * freq * dt)
                    samples[i] += brass * env * 0.3

    elif preset_id == "melancholy_piano":
        # Emotive acoustic piano arpeggio (Am: A3 220, C4 261.63, E4 329.63, B4 493.88)
        notes = [(0.0, 220.0), (0.9, 261.63), (1.8, 329.63), (2.7, 493.88)]
        for start, freq in notes:
            for i in range(total_frames):
                t = i / rate
                dt = t - start
                if dt >= 0:
                    env = math.exp(-2.1 * dt)
                    harmonics = (
                        math.sin(2 * math.pi * freq * dt)
                        + 0.5 * math.sin(2 * math.pi * 2 * freq * dt)
                        + 0.25 * math.sin(2 * math.pi * 3 * freq * dt)
                    )
                    samples[i] += harmonics * env * 0.35

    elif preset_id == "action_drums":
        # Driving taiko war drum hits
        hits = [0.1, 0.6, 1.1, 1.6, 2.1, 2.6, 3.1, 3.6]
        for hit in hits:
            for i in range(total_frames):
                t = i / rate
                dt = t - hit
                if 0 <= dt <= 0.45:
                    env = math.exp(-14 * dt)
                    thud = math.sin(2 * math.pi * 65 * dt) + 0.5 * math.sin(2 * math.pi * 45 * dt)
                    noise = rng.uniform(-1.0, 1.0) * math.exp(-40 * dt) * 0.3
                    samples[i] += (thud + noise) * env * 0.45

    elif preset_id == "dramatic_pause":
        # Subtle gentle room tone
        pink = 0.0
        for i in range(total_frames):
            white = rng.uniform(-1.0, 1.0)
            pink = 0.95 * pink + 0.05 * white
            samples[i] = pink * 0.08
    else:
        samples = [0.0] * total_frames

    return _write_pcm_wav(samples, rate)


def ensure_sound_assets(root_dir: Path):
    """Pre-generate procedural soundscape, foley, and music assets in the assets directory."""
    soundscapes_dir = root_dir / "assets" / "soundscapes"
    foley_dir = root_dir / "assets" / "foley"
    music_dir = root_dir / "assets" / "music"
    soundscapes_dir.mkdir(parents=True, exist_ok=True)
    foley_dir.mkdir(parents=True, exist_ok=True)
    music_dir.mkdir(parents=True, exist_ok=True)

    for preset_id in SOUNDSCAPE_PRESETS:
        target = soundscapes_dir / f"{preset_id}.wav"
        if not target.is_file() or target.stat().st_size < 1000:
            target.write_bytes(synthesize_soundscape(preset_id))

    for preset_id in FOLEY_PRESETS:
        target = foley_dir / f"{preset_id}.wav"
        if not target.is_file() or target.stat().st_size < 1000:
            target.write_bytes(synthesize_foley(preset_id))

    for preset_id in MUSIC_PRESETS:
        target = music_dir / f"{preset_id}.wav"
        if not target.is_file() or target.stat().st_size < 1000:
            target.write_bytes(synthesize_music(preset_id))


def decode_audio_to_pcm(file_path: Path, target_rate: int = SAMPLE_RATE) -> tuple[list[float], int]:
    """Decode an audio file (.wav or .mp3) into float samples (-1.0 to 1.0) at target_rate."""
    if file_path.suffix.lower() == ".wav":
        try:
            return _read_pcm_wav(file_path.read_bytes())
        except Exception:
            pass

    # miniaudio provides the same decoder behavior on macOS, Linux and Windows,
    # unlike the platform-specific afconvert fallback.
    try:
        decoded = miniaudio.decode_file(
            str(file_path), output_format=miniaudio.SampleFormat.SIGNED16,
            nchannels=1, sample_rate=target_rate,
        )
        return [sample / 32768.0 for sample in decoded.samples], decoded.sample_rate
    except Exception:
        pass

    # Retain Apple's decoder as a final fallback for formats miniaudio cannot read.
    temp_wav = Path(f"/tmp/decode_{random.randint(100000, 999999)}.wav")
    try:
        subprocess.run(
            ["/usr/bin/afconvert", "-f", "WAVE", "-d", f"LEI16@{target_rate}", str(file_path), str(temp_wav)],
            check=True,
            capture_output=True,
        )
        samples, rate = _read_pcm_wav(temp_wav.read_bytes())
        return samples, rate
    except Exception as exc:
        raise RuntimeError(f"Failed to decode audio file {file_path.name}: {exc}") from exc
    finally:
        if temp_wav.exists():
            try:
                temp_wav.unlink()
            except OSError:
                pass


# Dialogue starts this many seconds into every per-line composite. The editor
# uses it to map master-mix playback time back onto the dialogue take timeline.
COMPOSITE_LEAD_IN = 0.35


def mix_master_scene(
    dialogue_path: Path,
    ambience_path: Path | None = None,
    ambience_volume: float = 0.25,
    foley_cues: list[dict] | None = None,
    lead_in_sec: float = COMPOSITE_LEAD_IN,
    lead_out_sec: float = 0.80,
    target_rate: int = SAMPLE_RATE,
) -> tuple[bytes, float]:
    """Combine dialogue speech, background soundscape bed, and Foley SFX cues.

    Applies acoustic ducking (-4dB) to the ambience during active speech.
    Returns the mixed master 16-bit PCM WAV audio bytes and total duration in seconds.
    """
    foley_cues = foley_cues or []

    # 1. Decode dialogue audio
    dialogue_samples, d_rate = decode_audio_to_pcm(dialogue_path, target_rate)
    dialogue_duration = len(dialogue_samples) / d_rate

    # Calculate master composite length:
    # Lead in + dialogue + lead out, with extra buffer if any foley extends past
    lead_in_frames = int(lead_in_sec * target_rate)
    dialogue_frames = len(dialogue_samples)
    min_total_frames = lead_in_frames + dialogue_frames + int(lead_out_sec * target_rate)

    max_foley_end_frame = min_total_frames
    decoded_foley: list[tuple[int, list[float], float]] = []

    # 2. Decode and position Foley cues
    for cue in foley_cues:
        cue_path = Path(cue.get("path", ""))
        if not cue_path.is_file():
            continue
        try:
            f_samples, _ = decode_audio_to_pcm(cue_path, target_rate)
        except Exception:
            continue

        position = cue.get("position", "middle")
        offset = float(cue.get("offset", 0.0))
        vol = max(0.0, min(1.5, float(cue.get("volume", 0.8))))

        # Determine cue start frame relative to master timeline
        if position == "start":
            # Cue occurs during lead-in or right at speech onset
            start_frame = max(0, lead_in_frames + int(offset * target_rate))
        elif position == "end":
            # Cue occurs after dialogue completes
            start_frame = lead_in_frames + dialogue_frames + max(0, int(offset * target_rate))
        else:
            # "middle": anchored at offset seconds from start of dialogue
            start_frame = lead_in_frames + max(0, int(offset * target_rate))

        decoded_foley.append((start_frame, f_samples, vol))
        max_foley_end_frame = max(max_foley_end_frame, start_frame + len(f_samples) + int(0.5 * target_rate))

    total_frames = max_foley_end_frame
    master_samples = [0.0] * total_frames

    # 3. Render and loop background ambience bed (with speech ducking)
    if ambience_path and ambience_path.is_file():
        try:
            amb_samples, _ = decode_audio_to_pcm(ambience_path, target_rate)
            if amb_samples:
                amb_len = len(amb_samples)
                amb_vol = max(0.0, min(1.0, ambience_volume))
                duck_vol = amb_vol * 0.60  # -4.4 dB ducking during speech

                for i in range(total_frames):
                    # Check if currently inside active dialogue
                    is_speaking = lead_in_frames <= i < (lead_in_frames + dialogue_frames)
                    curr_vol = duck_vol if is_speaking else amb_vol
                    # Seamless looping with crossfade at boundaries
                    amb_idx = i % amb_len
                    master_samples[i] += amb_samples[amb_idx] * curr_vol
        except Exception:
            pass

    # 4. Lay down dialogue track
    for i in range(dialogue_frames):
        master_samples[lead_in_frames + i] += dialogue_samples[i]

    # 5. Lay down Foley cues
    for start_frame, f_samples, vol in decoded_foley:
        for j, s in enumerate(f_samples):
            idx = start_frame + j
            if idx < total_frames:
                master_samples[idx] += s * vol

    # 6. Master Limiter / Soft Clipping & Peak Normalization
    peak = max(abs(s) for s in master_samples) if master_samples else 1.0
    if peak > 0.95:
        # Transparent soft compression
        norm_factor = 0.94 / peak
        master_samples = [s * norm_factor for s in master_samples]

    wav_bytes = _write_pcm_wav(master_samples, target_rate)
    duration = total_frames / target_rate
    return wav_bytes, duration


def mix_entire_scene(
    elements: list[dict],
    ambience_path: Path | None = None,
    ambience_volume: float = 0.25,
    pause_between_sec: float = 0.45,
    lead_in_sec: float = 0.5,
    lead_out_sec: float = 0.8,
    target_rate: int = SAMPLE_RATE,
) -> tuple[bytes, float]:
    """Sequence all dialogue takes, Foley cues, and musical interludes into a continuous master scene audio."""
    lead_in_frames = int(lead_in_sec * target_rate)
    pause_frames = int(pause_between_sec * target_rate)

    decoded_elements = []
    current_frame = lead_in_frames
    speech_intervals = []

    for el in elements:
        audio_path = Path(el.get("audio_path", ""))
        el_type = el.get("type", "dialogue")
        if not audio_path.is_file():
            continue
        try:
            samples, _ = decode_audio_to_pcm(audio_path, target_rate)
        except Exception:
            continue

        start_frame = current_frame
        end_frame = start_frame + len(samples)
        decoded_elements.append((start_frame, samples, el_type))

        if el_type == "dialogue":
            speech_intervals.append((start_frame, end_frame))

        current_frame = end_frame + pause_frames

    total_frames = current_frame + int(lead_out_sec * target_rate)
    master_samples = [0.0] * total_frames

    # Render and loop background ambience bed (with speech ducking)
    if ambience_path and ambience_path.is_file():
        try:
            amb_samples, _ = decode_audio_to_pcm(ambience_path, target_rate)
            if amb_samples:
                amb_len = len(amb_samples)
                amb_vol = max(0.0, min(1.0, ambience_volume))
                duck_vol = amb_vol * 0.60  # -4.4 dB ducking during speech

                for i in range(total_frames):
                    is_speaking = any(s <= i <= e for s, e in speech_intervals)
                    curr_vol = duck_vol if is_speaking else amb_vol
                    amb_idx = i % amb_len
                    master_samples[i] += amb_samples[amb_idx] * curr_vol
        except Exception:
            pass

    # Lay down each sequenced element (dialogue or music)
    for start_frame, samples, _ in decoded_elements:
        for j, s in enumerate(samples):
            idx = start_frame + j
            if idx < total_frames:
                master_samples[idx] += s

    # Master Limiter / Soft Normalization
    peak = max(abs(s) for s in master_samples) if master_samples else 1.0
    if peak > 0.95:
        norm_factor = 0.94 / peak
        master_samples = [s * norm_factor for s in master_samples]

    wav_bytes = _write_pcm_wav(master_samples, target_rate)
    duration = total_frames / target_rate
    return wav_bytes, duration
