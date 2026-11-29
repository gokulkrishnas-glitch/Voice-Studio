"""Compile compact, production-oriented prompts for sound-generation models."""

from __future__ import annotations

import re


def _clean(value, limit=180):
    return " ".join(str(value or "").split())[:limit]


def deterministic_prompt(recipe: dict) -> str:
    """Build a useful prompt even when the optional OpenAI optimizer is absent."""
    kind = recipe["kind"]
    brief = _clean(recipe.get("brief"), 800)
    details = []
    for key, label in (
        ("source", "Source"),
        ("action", "Action"),
        ("environment", "Environment"),
        ("perspective", "Microphone perspective"),
        ("texture", "Timbre and texture"),
        ("timing", "Timing"),
        ("mood", "Emotional purpose"),
        ("style", "Production style"),
    ):
        value = _clean(recipe.get(key))
        if value:
            details.append(f"{label}: {value}")
    if kind == "music":
        for key, label in (
            ("instruments", "Instrumentation"),
            ("tempo", "Tempo"),
            ("structure", "Structure"),
        ):
            value = _clean(recipe.get(key))
            if value:
                details.append(f"{label}: {value}")
        if recipe.get("instrumental", True):
            details.append("Instrumental only; no vocals or spoken words")
    avoid = _clean(recipe.get("avoid"), 250)
    if avoid:
        details.append(f"Avoid: {avoid}")
    if kind == "ambience" and recipe.get("loop"):
        details.append("Seamless stable loop with no obvious beginning or ending")
    prompt = ". ".join(filter(None, [brief, *details])).strip(" .")
    maximum = 4100 if kind == "music" else 450
    return prompt[:maximum].rstrip(" ,;:")


def compile_prompt(recipe: dict, ai=None) -> tuple[str, str]:
    """Return (prompt, compiler). One small Sol call; deterministic on failure."""
    fallback = deterministic_prompt(recipe)
    if not fallback:
        raise ValueError("Describe the sound you want to create.")
    if ai is None:
        return fallback, "structured"
    kind = recipe["kind"]
    maximum = 4100 if kind == "music" else 450
    # Sending only creative fields keeps context and output tokens bounded. The
    # provider settings, account state, and unrelated projects never enter the prompt.
    creative = {
        key: recipe.get(key)
        for key in (
            "kind", "brief", "source", "action", "environment", "perspective",
            "texture", "timing", "mood", "style", "avoid", "instruments",
            "tempo", "structure", "instrumental", "loop", "duration",
        )
        if recipe.get(key) not in (None, "")
    }
    instructions = (
        "You are a film sound director. Convert the structured creative brief into one concrete "
        f"{kind} generation prompt of at most {maximum} characters. Describe audible events, "
        "space, perspective, timing, emotional function, texture, and production quality. Preserve "
        "the requested action and exclusions. Do not mention real artists, copyrighted works, prompt "
        "engineering, or the JSON. Do not add dialogue or vocals unless explicitly requested."
    )
    try:
        result = ai.sol(
            instructions,
            creative,
            {
                "type": "object",
                "properties": {"prompt": {"type": "string", "maxLength": maximum}},
                "required": ["prompt"],
                "additionalProperties": False,
            },
            max_output_tokens=320 if kind == "music" else 180,
        )
        prompt = _clean(result.get("prompt"), maximum)
        if not prompt:
            raise ValueError
        # Max length is also enforced locally; never trust model conformance alone.
        return re.sub(r"\s+", " ", prompt)[:maximum].rstrip(" ,;:"), "gpt-6.2-sol"
    except Exception:
        return fallback, "structured-fallback"
