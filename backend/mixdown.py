"""Mixdown engine: lines -> scene master -> multi-scene programme -> WAV/MP3.

Pure audio code with no database access. ``Store`` builds *plans* (which take,
which beds, which cues) and this module turns them into samples.

Timeline rules (all seconds, 24 kHz mono float32):

* A scene starts with ``lead_in`` of ambience, then each line in sequence
  order separated by ``line_gap``, then ``lead_out``.
* Foley cues are positioned relative to their line exactly as in the
  per-line composite: ``start``/``middle`` = line start + offset,
  ``end`` = line end + offset.
* Ambience is one continuous bed per scene. A line with its own ambience
  override swaps the bed from that line's start until the next line, with
  short crossfades. Dialogue ducks the bed by about 4.4 dB.
* Scenes in a programme are joined with ``scene_gap`` seconds of silence,
  with short fades at each scene edge so cuts never click.
"""

from __future__ import annotations

import hashlib
import io
import json
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

import miniaudio
import numpy as np

from .soundscapes import SAMPLE_RATE, decode_audio_to_pcm

SR = SAMPLE_RATE
DUCK = 0.60
RAMP = 0.06
BED_FADE = 0.15
SCENE_FADE = 0.25
LIMIT = 0.95
NORMALIZE_PEAK = 0.891  # -1 dBFS
MP3_BITRATES = (128, 192, 256, 320)
MP3_RATE = 48000


class MixError(Exception):
    pass


@dataclass(frozen=True)
class MixOptions:
    ambience: bool = True
    foley: bool = True
    music: bool = True
    line_gap: float = 0.45
    scene_gap: float = 2.0
    lead_in: float = 0.5
    lead_out: float = 0.8
    normalize: bool = True

    def clean(self) -> "MixOptions":
        def bound(v, lo, hi):
            return float(min(hi, max(lo, float(v))))

        return MixOptions(
            ambience=bool(self.ambience),
            foley=bool(self.foley),
            music=bool(self.music),
            line_gap=bound(self.line_gap, 0.0, 5.0),
            scene_gap=bound(self.scene_gap, 0.0, 15.0),
            lead_in=bound(self.lead_in, 0.0, 5.0),
            lead_out=bound(self.lead_out, 0.0, 5.0),
            normalize=bool(self.normalize),
        )


class Decoder:
    """Decode files to float32 mono at SR, cached per (path, mtime, size)."""

    def __init__(self):
        self._cache: dict[tuple, np.ndarray] = {}

    def load(self, path: str | Path) -> np.ndarray:
        p = Path(path)
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
        if key not in self._cache:
            self._cache[key] = _decode(p)
        return self._cache[key]


def _decode(path: Path) -> np.ndarray:
    try:
        decoded = miniaudio.decode_file(
            str(path),
            output_format=miniaudio.SampleFormat.SIGNED16,
            nchannels=1,
            sample_rate=SR,
        )
        return np.frombuffer(decoded.samples, dtype=np.int16).astype(np.float32) / 32768.0
    except Exception:
        pass
    if path.suffix.lower() == ".wav":
        try:
            return _read_wav(path.read_bytes())
        except Exception:
            pass
    # Last resort: the legacy decoder (uses afconvert on macOS for M4A).
    try:
        samples, rate = decode_audio_to_pcm(path, SR)
    except Exception as exc:
        raise MixError(f"Cannot decode {path.name}.") from exc
    return _resample(np.asarray(samples, dtype=np.float32), rate)


def _read_wav(data: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(data), "rb") as w:
        ch, sw, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
    elif sw == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    elif sw == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = np.where(v & 0x800000, v - 0x1000000, v).astype(np.float32) / 8388608
    elif sw == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648
    else:
        raise MixError("Unsupported WAV sample width.")
    x = x[: len(x) // ch * ch].reshape(-1, ch).mean(axis=1)
    return _resample(x, rate)


def _resample(x: np.ndarray, rate: int) -> np.ndarray:
    if rate == SR or len(x) == 0:
        return x.astype(np.float32)
    n = max(1, int(round(len(x) * SR / rate)))
    return np.interp(
        np.linspace(0, len(x) - 1, n), np.arange(len(x)), x
    ).astype(np.float32)


def _frames(seconds: float) -> int:
    return max(0, int(round(seconds * SR)))


def _add(buf: np.ndarray, at: int, clip: np.ndarray, gain: float = 1.0) -> None:
    if at >= len(buf) or len(clip) == 0:
        return
    end = min(len(buf), at + len(clip))
    buf[at:end] += clip[: end - at] * gain


def _bed_key(bed):
    return (bed["path"], round(float(bed.get("volume", 0.25)), 4)) if bed else None


def render_scene(plan: dict, opts: MixOptions, dec: Decoder):
    """Render one scene plan. Returns (samples, cues relative to scene start)."""
    items = [
        it for it in plan["items"] if opts.music or it["kind"] != "music"
    ]
    if not items:
        raise MixError("Nothing to render in this scene with the chosen options.")

    placed = []  # (item, start_frame, clip)
    t = _frames(opts.lead_in)
    for i, it in enumerate(items):
        clip = dec.load(it["path"])
        placed.append((it, t, clip))
        t += len(clip)
        if i < len(items) - 1:
            t += _frames(opts.line_gap)
    total = t + _frames(opts.lead_out)

    foley = []
    if opts.foley:
        for it, start, clip in placed:
            for cue in it.get("foley", []):
                try:
                    sfx = dec.load(cue["path"])
                except (OSError, MixError):
                    continue
                offset = _frames(max(0.0, float(cue.get("offset", 0.0))))
                pos = cue.get("position", "middle")
                at = start + len(clip) + offset if pos == "end" else start + offset
                vol = min(1.5, max(0.0, float(cue.get("volume", 0.8))))
                foley.append((at, sfx, vol))
                total = max(total, at + len(sfx) + _frames(0.5))

    out = np.zeros(total, dtype=np.float32)

    if opts.ambience:
        # Ducking envelope under dialogue, with short ramps to avoid pumping clicks.
        gain = np.ones(total, dtype=np.float32)
        ramp = _frames(RAMP)
        for it, start, clip in placed:
            if it["kind"] != "dialogue":
                continue
            s, e = start, min(total, start + len(clip))
            gain[s:e] = np.minimum(gain[s:e], DUCK)
            a = max(0, s - ramp)
            gain[a:s] = np.minimum(gain[a:s], np.linspace(1, DUCK, s - a, dtype=np.float32))
            b = min(total, e + ramp)
            gain[e:b] = np.minimum(gain[e:b], np.linspace(DUCK, 1, b - e, dtype=np.float32))

        # Bed segments: scene bed, swapped for lines with their own override.
        segments = []
        for idx, (it, start, _) in enumerate(placed):
            seg_start = 0 if idx == 0 else start
            bed = it.get("ambience") or plan.get("ambience")
            if segments and _bed_key(segments[-1][2]) == _bed_key(bed):
                continue
            if segments:
                segments[-1][1] = seg_start
            segments.append([seg_start, total, bed])
        fade = _frames(BED_FADE)
        for n, (a, b, bed) in enumerate(segments):
            if not bed or b <= a:
                continue
            try:
                loop = dec.load(bed["path"])
            except (OSError, MixError):
                continue
            if len(loop) == 0:
                continue
            idx = np.arange(a, b) % len(loop)  # phase-continuous across segments
            seg = loop[idx] * float(bed.get("volume", 0.25)) * gain[a:b]
            if n > 0:
                k = min(fade, len(seg))
                seg[:k] *= np.linspace(0, 1, k, dtype=np.float32)
            if n < len(segments) - 1:
                k = min(fade, len(seg))
                seg[len(seg) - k :] *= np.linspace(1, 0, k, dtype=np.float32)
            out[a:b] += seg

    cues = []
    for it, start, clip in placed:
        _add(out, start, clip)
        cues.append({
            "scene": plan["scene"],
            "scene_title": plan.get("title", ""),
            "line": it["line"],
            "kind": it["kind"],
            "speaker": it.get("speaker", ""),
            "text": it.get("text", ""),
            "take": it.get("take"),
            "source": it.get("source", ""),
            "start": round(start / SR, 3),
            "end": round((start + len(clip)) / SR, 3),
        })
    for at, sfx, vol in foley:
        _add(out, at, sfx, vol)
    return out, cues


def render_program(plans: list[dict], opts: MixOptions, dec: Decoder | None = None):
    """Join several scene plans. Returns (samples, cues, scene markers)."""
    dec = dec or Decoder()
    parts, cues, scenes = [], [], []
    cursor = 0
    gap = np.zeros(_frames(opts.scene_gap), dtype=np.float32)
    fade = _frames(SCENE_FADE)
    for n, plan in enumerate(plans):
        audio, scene_cues = render_scene(plan, opts, dec)
        if len(plans) > 1:
            k = min(fade, len(audio) // 2)
            audio[:k] *= np.linspace(0, 1, k, dtype=np.float32)
            audio[len(audio) - k :] *= np.linspace(1, 0, k, dtype=np.float32)
        if n:
            parts.append(gap)
            cursor += len(gap)
        offset = cursor / SR
        for cue in scene_cues:
            cue["start"] = round(cue["start"] + offset, 3)
            cue["end"] = round(cue["end"] + offset, 3)
        cues.extend(scene_cues)
        scenes.append({
            "scene": plan["scene"], "title": plan.get("title", ""),
            "start": round(offset, 3), "end": round((cursor + len(audio)) / SR, 3),
        })
        parts.append(audio)
        cursor += len(audio)
    return finish(np.concatenate(parts), opts.normalize), cues, scenes


def finish(samples: np.ndarray, normalize: bool) -> np.ndarray:
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    if peak > 0 and (normalize or peak > LIMIT):
        samples = samples * ((NORMALIZE_PEAK if normalize else LIMIT * 0.99) / peak)
    return np.clip(samples, -1.0, 1.0).astype(np.float32)


def encode_wav(samples: np.ndarray) -> bytes:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm)
    return buf.getvalue()


def encode_mp3(samples: np.ndarray, bitrate: int = 192) -> bytes:
    import lameenc

    if bitrate not in MP3_BITRATES:
        raise MixError("Choose an MP3 bitrate of 128, 192, 256 or 320 kbps.")
    enc = lameenc.Encoder()
    enc.set_bit_rate(bitrate)
    enc.set_in_sample_rate(SR)
    # 24 kHz MP3 is MPEG-2 (max 160 kbps); 48 kHz is MPEG-1, so every offered
    # bitrate is honoured and players everywhere accept it.
    enc.set_out_sample_rate(MP3_RATE)
    enc.set_channels(1)
    enc.set_quality(5)  # LAME default; ~4x faster than 2, inaudible on dialogue at 192 kbps+
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    # lameenc sizes its output buffer from each input call; with resampling,
    # large calls overflow it at high bitrates. Quarter-second chunks are safe.
    step = (SR // 4) * 2
    out = bytearray()
    for i in range(0, len(pcm), step):
        out += enc.encode(pcm[i : i + step])
    out += enc.flush()
    return bytes(out)


def fingerprint(plans: list[dict], opts: MixOptions, extra=None) -> str:
    """Content hash of everything that affects the rendered audio."""

    def stamp(path):
        try:
            st = Path(path).stat()
            return [str(path), st.st_mtime_ns, st.st_size]
        except OSError:
            return [str(path), None, None]

    def walk(v):
        if isinstance(v, dict):
            return {k: (stamp(x) if k == "path" else walk(x)) for k, x in sorted(v.items())}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v

    blob = json.dumps(
        {"plans": walk(plans), "opts": asdict(opts), "extra": extra, "v": 2},
        sort_keys=True, default=str,
    )
    return hashlib.sha256(blob.encode()).hexdigest()
