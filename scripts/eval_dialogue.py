"""Measure whether rendered dialogue matches what the user asked for.

    set -a; source .env; set +a; .venv/bin/python scripts/eval_dialogue.py [--out DIR]

For a fixed set of directed lines it renders each one through the same path
the worker uses (backend.app.render_backup, or Chatterbox when available),
then reports per line:

* word accuracy  - gpt-transcribe transcript vs the script (1 - WER)
* direction      - gpt-audio-1.5 scores 1-5 how well the delivery follows
                   the requested emotion/direction (one short call)
* tokens         - OpenAI usage for the render itself

Uses real API calls (OpenAI quota). Cheap: ~8 short renders + 16 small calls.
"""

import argparse
import base64
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import voice_profiler as vp  # noqa: E402
from backend.correction import OpenAIReview  # noqa: E402

CASES = [
    {"id": "numbers", "voice": "Mara", "emotion": "neutral", "note": "",
     "text": "The train to Chennai leaves at 6:45 from platform 3, not platform 13."},
    {"id": "panic", "voice": "Theo", "emotion": "panic", "note": "",
     "text": "Help! Somebody help me, he's coming up the stairs!"},
    {"id": "whisper", "voice": "Theo", "emotion": "fear", "note": "Whisper, barely audible, urgent.",
     "text": "Keep your voice down. They can hear everything we say."},
    {"id": "stutter", "voice": "Theo", "emotion": "fear", "note": "",
     "text": "I-I didn't touch it, I swear, it j-just started beeping on its own."},
    {"id": "sad-slow", "voice": "Mara", "emotion": "sad", "note": "Slow, heavy pauses, voice breaking at the end.",
     "text": "She waited by that window every evening for twenty years."},
    {"id": "arc+note", "voice": "Ben", "emotion": "calm", "note": "Build to a shout, then collapse.",
     "text": "Stay back. I said stay back! Please, just go.",
     "arc": [{"phrase": "Stay back.", "emotion": "calm"}, {"phrase": "I said stay back!", "emotion": "angry"},
             {"phrase": "Please, just go.", "emotion": "sad"}]},
    {"id": "accent", "voice": "Ben", "emotion": "calm", "note": "",
     "profile": {"name": "Captain Orrin", "openai_voice": "cedar",
                 "sound": "Low weathered baritone with a Cornish lilt",
                 "delivery": "Unhurried, a storyteller's pauses"},
     "text": "Mind the rocks off the point, lad. They've taken better boats than yours."},
    {"id": "long", "voice": "Mara", "emotion": "gentle", "note": "",
     "text": ("If you follow the river past the old mill, you'll find a footbridge, and beyond it a path "
              "that climbs through the birches. Take it slowly; the stones are loose, and the view at the top "
              "is worth every careful step.")},
]


def words(text):
    return re.sub(r"[^a-z0-9' ]", " ", text.lower().replace("-", " ")).split()


def wer(ref, hyp):
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, hw in enumerate(h, 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (rw != hw))
            prev, d[j] = d[j], cur
    return d[len(h)] / max(1, len(r))


def judge(audio, case):
    """One compact gpt-audio call: score delivery vs requested direction."""
    asked = case["emotion"] + (f"; {case['note']}" if case["note"] else "")
    if case.get("arc"):
        asked += "; arc: " + " -> ".join(f"{s['phrase']} ({s['emotion']})" for s in case["arc"])
    if case.get("profile"):
        asked += f"; voice: {case['profile']['sound']}"
    data = vp._openai("chat/completions", {
        "model": "gpt-audio-1.5", "modalities": ["text"], "max_completion_tokens": 40,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": f"Requested delivery: {asked}. Rate how well this recording follows it. "
                                     "Reply exactly 'N/5 - reason' (max 15 words)."},
            {"type": "input_audio", "input_audio": {"data": base64.b64encode(audio).decode(), "format": "mp3"}},
        ]}],
    })
    return data["choices"][0]["message"]["content"].strip(), data.get("usage", {})


def main():
    from backend.app import render_backup
    from backend.store import Store

    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path(tempfile.mkdtemp(prefix="dialogue-eval-")))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    store = Store(args.out / "workspace")
    usage_log = []
    original = vp._openai

    def counting(path, payload, timeout=90):
        result = original(path, payload, timeout)
        if path == "chat/completions" and "audio" in payload:
            usage_log.append(result.get("usage", {}))
        return result

    vp._openai = counting
    review = OpenAIReview()
    rows = []
    for case in CASES:
        recipe = {"text": case["text"], "character_id": case["voice"], "emotion": case["emotion"],
                  "direction_note": case["note"], "emotion_arc": case.get("arc") or []}
        if case.get("profile"):
            # Render as a saved AI-voice character would be.
            with store.connection(True) as db:
                db.execute("INSERT INTO characters(id,active) VALUES('orrin','orrin-v1')")
                db.execute("INSERT INTO voice_versions(id,character,version,profile,reference) VALUES(?,?,?,?,?)",
                           ("orrin-v1", "orrin", 1, json.dumps(case["profile"]), "Ben"))
            recipe["character_id"] = "orrin-v1"
        t = time.time()
        before = len(usage_log)
        audio, seconds = render_backup(store, recipe)
        elapsed = time.time() - t
        (args.out / f"{case['id']}.mp3").write_bytes(audio)
        heard = review.transcribe(audio)
        score, _ = judge(audio, case)
        u = usage_log[before] if len(usage_log) > before else {}
        rows.append({
            "id": case["id"], "accuracy": round(1 - wer(case["text"], heard), 3), "direction": score,
            "secs": round(seconds, 1), "render_s": round(elapsed, 1),
            "in_tok": u.get("prompt_tokens"), "out_tok": u.get("completion_tokens"),
            "out_audio_tok": (u.get("completion_tokens_details") or {}).get("audio_tokens"),
            "heard": heard,
        })
        print(json.dumps(rows[-1]), flush=True)
    acc = sum(r["accuracy"] for r in rows) / len(rows)
    scores = [int(m.group(1)) for r in rows if (m := re.match(r"\s*(\d)", r["direction"]))]
    tokens = [(r["in_tok"] or 0) + (r["out_tok"] or 0) for r in rows]
    print(json.dumps({"mean_word_accuracy": round(acc, 3),
                      "mean_direction_score": round(sum(scores) / max(1, len(scores)), 2),
                      "mean_tokens_per_render": round(sum(tokens) / len(tokens)),
                      "mean_prompt_tokens": round(sum(r["in_tok"] or 0 for r in rows) / len(rows)),
                      "audio_dir": str(args.out)}))


if __name__ == "__main__":
    main()
