"""Server-side adapter to the supplied Voice Director proxy."""

import io
import wave
import json
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from mutagen import MutagenError
from mutagen.mp3 import MP3

DEFAULT_URL = "https://uzumakisabarish--voice-director.us-east.modal.run"
PRESETS = (
    "neutral",
    "calm",
    "bored",
    "gentle",
    "happy",
    "playful",
    "angry",
    "sad",
    "fear",
    "panic",
)
AUDIO_LIMIT = 20 * 1024 * 1024
REFERENCE_LIMIT = 5 * 1024 * 1024


class ProviderFailure(Exception):
    def __init__(self, message, uncertain=False):
        super().__init__(message)
        self.uncertain = uncertain


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def proxy_pair():
    key, secret = os.getenv("VOICE_MODAL_KEY"), os.getenv("VOICE_MODAL_SECRET")
    if not (key or secret):
        path = os.getenv("VOICE_CREDENTIALS_FILE")
        if path:
            try:
                content = Path(path).expanduser().read_text()
            except OSError:
                raise ProviderFailure(
                    "The server cannot read the configured proxy credential file."
                )
            k = re.search(r"\bwk-[A-Za-z0-9_-]+", content)
            s = re.search(r"\bws-[A-Za-z0-9_-]+", content)
            key, secret = (k[0] if k else ""), (s[0] if s else "")
    if not (
        key
        and secret
        and re.fullmatch(r"wk-[\w-]+", key)
        and re.fullmatch(r"ws-[\w-]+", secret)
    ):
        raise ProviderFailure("Configure the server’s Modal proxy key pair.")
    return key, secret


def mp3_duration(data):
    try:
        duration = MP3(io.BytesIO(data)).info.length
    except (MutagenError, ValueError, OSError):
        raise ProviderFailure(
            "The provider returned unreadable MP3 audio. Check the generation before retrying.",
            True,
        )
    if duration <= 0:
        raise ProviderFailure("The provider returned an empty performance.", True)
    return duration


def reference_format(data):
    if not data or len(data) > REFERENCE_LIMIT:
        raise ProviderFailure("Choose an MP3 or PCM WAV reference up to 5 MiB.")
    if data.startswith(b"RIFF"):
        try:
            with wave.open(io.BytesIO(data)) as clip:
                frames, rate = clip.getnframes(), clip.getframerate()
                duration = frames / rate
                if duration <= 30 and len(clip.readframes(frames)) != frames * clip.getsampwidth() * clip.getnchannels():
                    raise ValueError
        except (wave.Error, EOFError, ValueError, ZeroDivisionError):
            raise ProviderFailure("Choose a readable PCM WAV recording.") from None
        kind = "wav"
    else:
        try:
            duration = mp3_duration(data)
        except ProviderFailure:
            raise ProviderFailure("Choose a readable MP3 or PCM WAV recording.") from None
        kind = "mp3"
    if not 0 < duration <= 30:
        raise ProviderFailure("Choose a reference up to 30 seconds long.")
    return kind


class VoiceDirector:
    def __init__(self, opener=None):
        self.base = os.getenv("VOICE_API_URL", DEFAULT_URL).rstrip("/")
        parsed = urllib.parse.urlsplit(self.base)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("VOICE_API_URL must be an HTTPS service address.")
        self.opener = opener or urllib.request.build_opener(NoRedirect())

    def _call(self, path, data=None, content_type=None):
        key, secret = proxy_pair()
        headers = {"Modal-Key": key, "Modal-Secret": secret}
        if content_type:
            headers["Content-Type"] = content_type
        req = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with self.opener.open(req, timeout=315 if data else 12) as response:
                body = response.read((AUDIO_LIMIT if data else 65536) + 1)
                if len(body) > (AUDIO_LIMIT if data else 65536):
                    raise ProviderFailure(
                        "Provider response exceeds the supported size.", bool(data)
                    )
                return body
        except urllib.error.HTTPError as exc:
            status = exc.code
            detail = ""
            if status in (422, 503):
                # Validation and availability details are safe to show (field
                # names, quota state) and say exactly what to fix.
                try:
                    raw = json.loads(exc.read(4096)).get("detail")
                    if isinstance(raw, list):
                        detail = "; ".join(f"{d.get('field', '?')}: {d.get('message', '')}" for d in raw if isinstance(d, dict))
                    elif isinstance(raw, str):
                        detail = raw
                except (ValueError, AttributeError, OSError):
                    detail = ""
            message = {
                401: "The provider rejected the proxy credentials.",
                403: "This credential has no access to the service.",
                422: "The provider rejected the generation form. Verify its fields against the deployed client.",
                503: "Voice Director is unavailable. Check the generation allowance and service status.",
            }.get(status, f"The provider returned HTTP {status}.")
            if detail and status == 422:
                message = f"The provider rejected the request: {detail[:300]}"
            elif detail:
                message = f"Voice Director is unavailable: {detail[:300]}"
            raise ProviderFailure(
                message, bool(data) and status >= 500 and status != 503
            ) from None
        except (OSError, TimeoutError):
            raise ProviderFailure(
                "The service connection failed. Check the provider before requesting another take.",
                bool(data),
            ) from None

    def health(self):
        try:
            result = json.loads(self._call("/health"))
            if result.get("status") != "ok":
                raise ValueError
            return {
                k: result.get(k)
                for k in (
                    "status",
                    "model",
                    "model_version",
                    "max_dialogue_characters",
                    "max_reference_seconds",
                    "max_reference_bytes",
                    "audio_formats",
                    "emotion_presets",
                    "inference_concurrency",
                    "readiness",
                )
            }
        except (ValueError, TypeError, AttributeError):
            raise ProviderFailure("Unexpected health response.") from None

    def generate(self, recipe, reference):
        # Field names verified against the live service's validation errors
        # (29 Nov 2026): text, character_id, shot_id, line_id, emotion,
        # output_format (wav|mp3) and the file field reference_audio.
        fields = {
            key: recipe[key]
            for key in ("text", "character_id", "shot_id", "line_id", "emotion")
        }
        fields["output_format"] = "mp3"
        data = reference.read_bytes()
        kind = reference_format(data)
        mime = "audio/wav" if kind == "wav" else "audio/mpeg"
        boundary = "studio-" + secrets.token_hex(16)
        body = bytearray()
        for name, value in fields.items():
            body.extend(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
            )
            body.extend(value.encode() + b"\r\n")
        body.extend(
            f'--{boundary}\r\nContent-Disposition: form-data; name="reference_audio"; filename="character.{kind}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
        )
        body.extend(data)
        body.extend(f"\r\n--{boundary}--\r\n".encode())
        result = self._call(
            "/generate", bytes(body), f"multipart/form-data; boundary={boundary}"
        )
        return result, mp3_duration(result)
