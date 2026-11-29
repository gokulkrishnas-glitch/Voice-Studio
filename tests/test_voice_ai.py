"""AI character voice design and AI-generated reference voices (OpenAI mocked)."""

import io
import json
import os
import struct
import tempfile
import unittest
import wave
from unittest import mock

from backend import voice_profiler as vp
from backend.characters import VoiceProfile, save_version
from backend.store import Problem, Store


def streamed_wav(seconds=6.0, rate=24000):
    """WAV like gpt-audio returns: placeholder 0xFFFFFFFF sizes in the header."""
    pcm = b"\x10\x00" * int(seconds * rate)
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)
    return (b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt
            + b"data" + struct.pack("<I", 0xFFFFFFFF) + pcm)


DESIGN = {
    "name": "Captain Orrin", "vocal_pattern": "Gravelly Cornish Baritone",
    "sound": "Weathered low baritone with a Cornish lilt", "delivery": "Slow, story-telling pauses",
    "emotion": "calm", "brief": "A retired captain who misses the sea.",
    "audition": "The tide waits for nobody, lad.", "reference_script": "Forty winters I sailed past that point. The sea gives, and the sea takes. Mind you remember it.",
    "openai_voice": "cedar", "seed": "Ben", "pitch": -9, "color": 3, "rationale": "Age and build suggest a low register.",
}


class DesignTests(unittest.TestCase):
    def test_uses_configured_model_with_image_and_marks_source(self):
        calls = []

        def fake(path, payload, timeout=90):
            calls.append((path, payload))
            return {"output": [{"content": [{"type": "output_text", "text": json.dumps(DESIGN)}]}]}

        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}), mock.patch.object(vp, "_openai", fake):
            result = vp.ai_predict_voice(role="Lighthouse keeper", character_name="Captain Orrin",
                                         image_bytes=b"\x89PNG", image_type="png")
        path, payload = calls[0]
        self.assertEqual(path, "responses")
        self.assertEqual(payload["model"], "gpt-6.2-sol")
        parts = payload["input"][0]["content"]
        self.assertEqual([p["type"] for p in parts], ["input_text", "input_image"])
        self.assertEqual(result["source"], "ai")
        self.assertEqual(result["openai_voice"], "cedar")
        self.assertEqual(result["pitch"], -5)  # clamped to the editor's range
        self.assertEqual(result["role"], "Lighthouse keeper")

    def test_failure_is_reported_not_disguised(self):
        def broken(path, payload, timeout=90):
            raise vp.VoiceAIError("OpenAI returned HTTP 403. no access to model")

        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}), mock.patch.object(vp, "_openai", broken):
            result = vp.ai_predict_voice(role="Nervous lab tech", personality="stuttering")
        self.assertEqual(result["source"], "estimate")
        self.assertIn("403", result["notice"])
        self.assertIn(result["openai_voice"], vp.VOICES)

    def test_no_key_says_so(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            result = vp.ai_predict_voice(role="Queen")
        self.assertEqual(result["source"], "estimate")
        self.assertIn("not configured", result["notice"])

    def test_estimate_does_not_invent_names_from_role_words(self):
        result = vp.heuristic_predict(role="old wise grandmother")
        self.assertNotEqual(result["name"], "Old")


class ReferenceTests(unittest.TestCase):
    def test_streamed_wav_header_is_repaired_and_capped(self):
        clean = vp._clean_wav(streamed_wav(40))
        with wave.open(io.BytesIO(clean)) as w:
            self.assertEqual((w.getframerate(), w.getnchannels(), w.getsampwidth()), (24000, 1, 2))
            self.assertAlmostEqual(w.getnframes() / w.getframerate(), 28.0, places=2)
        with self.assertRaises(vp.VoiceAIError):
            vp._clean_wav(streamed_wav(1))

    def test_generate_reference_requests_audio_in_character(self):
        import base64

        captured = {}

        def fake(path, payload, timeout=90):
            captured.update(path=path, payload=payload)
            return {"choices": [{"message": {"audio": {"data": base64.b64encode(streamed_wav()).decode()}}}]}

        with mock.patch.object(vp, "_openai", fake):
            wav = vp.generate_reference(DESIGN)
        self.assertEqual(captured["path"], "chat/completions")
        self.assertEqual(captured["payload"]["model"], "gpt-audio-1.5")
        self.assertEqual(captured["payload"]["audio"], {"voice": "cedar", "format": "wav"})
        self.assertIn("Cornish", captured["payload"]["messages"][0]["content"])
        self.assertIn(DESIGN["reference_script"], captured["payload"]["messages"][1]["content"])
        from backend.provider import reference_format
        self.assertEqual(reference_format(wav), "wav")  # valid Chatterbox reference
        with self.assertRaises(vp.VoiceAIError):
            vp.generate_reference({**DESIGN, "openai_voice": "nobody"})


class SaveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)

    def test_ai_voice_becomes_the_characters_own_reference(self):
        wav = vp._clean_wav(streamed_wav(8))
        profile = VoiceProfile(name="Captain Orrin", audition="The tide waits for nobody.",
                               basis="ai", openai_voice="cedar", reference_script="Forty winters at sea.")
        saved = save_version(self.store, profile, wav)
        version = next(v for v in self.store.state()["versions"] if v["id"] == saved["id"])
        self.assertEqual(version["reference_label"], "AI voice · cedar")
        self.assertTrue(version["authorized"])
        self.assertEqual(self.store.reference(saved["id"]).read_bytes(), wav)

    def test_ai_voice_needs_audio_and_a_known_voice(self):
        with self.assertRaises(Problem):
            save_version(self.store, VoiceProfile(name="X", audition="Hi.", basis="ai", openai_voice="cedar"), None)
        with self.assertRaises(Problem):
            save_version(self.store, VoiceProfile(name="X", audition="Hi.", basis="ai", openai_voice="bogus"),
                         vp._clean_wav(streamed_wav(5)))


if __name__ == "__main__":
    unittest.main()
