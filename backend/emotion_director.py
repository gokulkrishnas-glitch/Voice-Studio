"""Multi-Emotion Dialogue Direction and Emotion Arc Modeling for Chatterbox."""

import json
import re
from typing import Any

from .provider import PRESETS

# Emotion mapping heuristics and lexicons for dialogue analysis
EMOTION_PATTERNS = {
    "panic": [
        r"\b(run|hurry|get out|we're dead|help|wolf|look out|no time|too late|they're here|watch out|fire|scream)\b",
        r"!{2,}",
    ],
    "fear": [
        r"\b(scared|afraid|shadow|whisper|did you hear|dark|terrified|hiding|creeping|danger|trapped|freeze)\b",
        r"\.\.\.",
    ],
    "angry": [
        r"\b(shut up|damn|fool|liar|hate|stop it|how dare|never|enough|ridiculous|idiot|kill|furious)\b",
    ],
    "calm": [
        r"\b(safe|okay|relax|breathe|fine|all right|peace|quiet|listen|slowly|it's over|nothing to worry|settle)\b",
    ],
    "gentle": [
        r"\b(sweetheart|dear|gently|it's okay|hush|softly|tender|careful|my child|darling|warm)\b",
    ],
    "happy": [
        r"\b(great|wonderful|yes|good news|cheers|brilliant|laugh|smile|delight|celebrate|finally)\b",
    ],
    "playful": [
        r"\b(tease|joke|kidding|trick|catch me|bet you|silly|fun|race you|try and stop)\b",
    ],
    "sad": [
        r"\b(sorry|lost|gone|crying|tears|broken|alone|grief|mourn|pity|hopeless|farewell)\b",
    ],
    "bored": [
        r"\b(boring|whatever|yawn|dull|again|so what|uninterested|monotonous|who cares)\b",
    ],
}


def analyze_phrase_emotion(phrase: str, default_emotion: str = "neutral") -> tuple[str, float]:
    """Score phrase text against emotional cues and return (best_emotion, confidence)."""
    text = phrase.lower().strip()
    scores = {p: 0.0 for p in PRESETS}

    for emotion, patterns in EMOTION_PATTERNS.items():
        for pat in patterns:
            matches = len(re.findall(pat, text))
            if matches:
                scores[emotion] += matches * 1.5

    # Check exclamation marks and all caps
    if "!" in text:
        scores["panic"] += 0.8
        scores["angry"] += 0.6
    if "..." in text:
        scores["fear"] += 0.8
        scores["calm"] += 0.5
    if "?" in text:
        scores["fear"] += 0.4
        scores["playful"] += 0.3

    best_emotion, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score >= 1.0:
        return best_emotion, min(0.95, 0.5 + best_score * 0.15)
    return default_emotion, 0.45


def predict_emotion_arc(dialogue_text: str, default_emotion: str = "neutral") -> list[dict[str, Any]]:
    """Partition dialogue into emotional spans with detected emotions for Chatterbox."""
    text = dialogue_text.strip()
    if not text:
        return []

    # Split dialogue by punctuation boundaries (!, ?, ., ;, commas followed by conjunctions)
    # preserving boundary markers
    chunks = re.split(r"(?<=[.!?])\s+|(?<=[,;])\s+(?=(?:but|and|yet|or|then|wait|shh|now)\b)", text)
    if not chunks or len(chunks) == 1 and not re.search(r"[,.!?]", text):
        # Single sentence or short line
        chunks = [text]

    spans = []
    current_char_idx = 0

    for i, chunk in enumerate(chunks):
        chunk_clean = chunk.strip()
        if not chunk_clean:
            continue

        emotion, conf = analyze_phrase_emotion(chunk_clean, default_emotion)

        # Contextual emotional contrast:
        # If previous was panic and this starts with "wait", "shh", "it's okay", shift to calm/fear
        if i > 0:
            prev_emotion = spans[-1]["emotion"]
            if prev_emotion == "panic" and re.search(r"\b(wait|shh|safe|listen|breathe|look)\b", chunk_clean.lower()):
                emotion = "calm" if re.search(r"\b(safe|okay|fine|breathe)\b", chunk_clean.lower()) else "fear"
            elif prev_emotion == "fear" and re.search(r"\b(safe|fine|over|relax)\b", chunk_clean.lower()):
                emotion = "calm"

        start_idx = text.find(chunk_clean, current_char_idx)
        if start_idx == -1:
            start_idx = current_char_idx
        end_idx = start_idx + len(chunk_clean)
        current_char_idx = end_idx

        spans.append({
            "id": f"span_{i + 1}",
            "phrase": chunk_clean,
            "emotion": emotion,
            "confidence": round(conf, 2),
            "start_char": start_idx,
            "end_char": end_idx,
        })

    return spans


def compile_chatterbox_direction(text: str, emotion_spans: list[dict[str, Any]], base_note: str = "") -> dict[str, Any]:
    """Compile multi-emotion spans into Chatterbox prompt markup and director guidance notes.

    Formats:
    1. Tagged Dialogue: [emotion: panic] Help! [/emotion] [emotion: calm] We're safe. [/emotion]
    2. Director Guidance: Detailed prosody shifts across spans for Sol and the voice synthesis worker.
    """
    if not emotion_spans:
        return {
            "tagged_text": text,
            "direction_note": base_note,
            "has_mixed_emotions": False,
            "dominant_emotion": "neutral",
        }

    # Distinct emotions in line
    emotions = [s["emotion"] for s in emotion_spans if s.get("emotion") in PRESETS]
    unique_emotions = list(dict.fromkeys(emotions))
    has_mixed = len(unique_emotions) > 1

    # Build tagged text for Chatterbox
    tagged_parts = []
    arc_descriptions = []

    for i, span in enumerate(emotion_spans, 1):
        phrase = span.get("phrase", "").strip()
        emo = span.get("emotion", "neutral")
        tagged_parts.append(f"[emotion: {emo}] {phrase} [/emotion]")
        arc_descriptions.append(f'Phase {i} ({emo.upper()}): "{phrase}"')

    tagged_text = " ".join(tagged_parts)

    # Compile descriptive transition guidance
    transition_guide = " -> ".join(s["emotion"].upper() for s in emotion_spans)
    guidance = (
        f"DYNAMIC EMOTION ARC [{transition_guide}]:\n"
        + "\n".join(arc_descriptions)
        + "\nMaintain character identity and vocal continuity while modulating prosody and breath per phase."
    )

    if base_note:
        guidance = base_note + "\n\n" + guidance

    return {
        "tagged_text": tagged_text,
        "direction_note": guidance,
        "has_mixed_emotions": has_mixed,
        "dominant_emotion": unique_emotions[0] if unique_emotions else "neutral",
        "arc_summary": transition_guide,
    }
