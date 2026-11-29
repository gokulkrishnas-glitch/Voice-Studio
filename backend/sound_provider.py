"""Production adapter for non-speech audio generation.

Chatterbox is deliberately not used here: it is a speech/voice-cloning model.
Sound effects and music have different controls, limits, and billing semantics,
so they live behind this small provider boundary.
"""

from __future__ import annotations

import io
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from mutagen import File as MutagenFile


SFX_MODEL = "eleven_text_to_sound_v3"
MUSIC_MODEL = "music_v2_5"
MAX_AUDIO_BYTES = 180 * 1024 * 1024


class SoundProviderFailure(Exception):
    def __init__(self, message: str, uncertain: bool = False):
        super().__init__(message)
        self.uncertain = uncertain


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def sound_generation_available() -> bool:
    return bool(os.getenv("ELEVENLABS_API_KEY", "").strip())


def audio_duration(data: bytes) -> float:
    try:
        clip = MutagenFile(io.BytesIO(data))
        duration = float(clip.info.length) if clip and clip.info else 0
    except (ValueError, OSError, EOFError, AttributeError):
        duration = 0
    if duration <= 0:
        raise SoundProviderFailure(
            "The sound provider returned unreadable audio. Check provider history before retrying.",
            True,
        )
    return duration


class SoundDirector:
    """ElevenLabs SFX v3 and Music v2.5, accessed only from the server."""

    def __init__(self, opener=None):
        self.base = os.getenv("ELEVENLABS_API_URL", "https://api.elevenlabs.io").rstrip("/")
        parsed = urllib.parse.urlsplit(self.base)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("ELEVENLABS_API_URL must be an HTTPS service address.")
        self.opener = opener or urllib.request.build_opener(NoRedirect())

    def _call(self, path: str, payload: dict, timeout: int) -> tuple[bytes, dict]:
        key = os.getenv("ELEVENLABS_API_KEY", "").strip()
        if not key:
            raise SoundProviderFailure("Set ELEVENLABS_API_KEY on the studio server.")
        request = urllib.request.Request(
            self.base + path,
            json.dumps(payload, separators=(",", ":")).encode(),
            {
                "xi-api-key": key,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
        )
        try:
            with self.opener.open(request, timeout=timeout) as response:
                audio = response.read(MAX_AUDIO_BYTES + 1)
                if len(audio) > MAX_AUDIO_BYTES:
                    raise SoundProviderFailure(
                        "The generated audio exceeds the studio's 180 MiB safety limit.", True
                    )
                return audio, {
                    "request_id": response.headers.get("request-id", ""),
                    "song_id": response.headers.get("song-id", ""),
                    "character_cost": response.headers.get("character-cost", ""),
                }
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                value = json.loads(exc.read(8192)).get("detail")
                if isinstance(value, dict):
                    detail = str(value.get("message") or value.get("status") or "")
                elif isinstance(value, str):
                    detail = value
            except (ValueError, AttributeError, OSError):
                pass
            message = {
                400: "The provider rejected this creative brief.",
                401: "The sound-generation API key was rejected.",
                402: "The sound provider account has insufficient credits.",
                403: "This API key cannot use the requested sound model.",
                422: "The sound provider rejected the generation settings.",
                429: "The sound provider is at its rate or concurrency limit.",
            }.get(exc.code, f"The sound provider returned HTTP {exc.code}.")
            if detail:
                message = f"{message} {detail[:300]}"
            raise SoundProviderFailure(message, exc.code >= 500) from None
        except (OSError, TimeoutError):
            raise SoundProviderFailure(
                "The sound-provider connection ended before the result was confirmed. Check provider history before retrying.",
                True,
            ) from None

    def generate(self, recipe: dict, prompt: str) -> tuple[bytes, float, dict]:
        kind = recipe["kind"]
        if kind == "music":
            seconds = max(3.0, min(float(recipe.get("duration") or 30), 300.0))
            payload = {
                "prompt": prompt[:4100],
                "music_length_ms": round(seconds * 1000),
                "model_id": MUSIC_MODEL,
                "force_instrumental": bool(recipe.get("instrumental", True)),
            }
            audio, headers = self._call(
                "/v1/music?output_format=mp3_48000_192", payload, 660
            )
            model = MUSIC_MODEL
        else:
            duration = recipe.get("duration")
            payload = {
                "text": prompt[:450],
                "loop": bool(recipe.get("loop")),
                "prompt_influence": max(
                    0.0, min(float(recipe.get("prompt_influence", 0.45)), 1.0)
                ),
                "model_id": SFX_MODEL,
            }
            if duration:
                payload["duration_seconds"] = max(0.5, min(float(duration), 30.0))
            audio, headers = self._call(
                "/v1/sound-generation?output_format=mp3_44100_192", payload, 180
            )
            model = SFX_MODEL
        return audio, audio_duration(audio), {
            **headers,
            "provider": "elevenlabs",
            "model": model,
            "format": "mp3",
        }
