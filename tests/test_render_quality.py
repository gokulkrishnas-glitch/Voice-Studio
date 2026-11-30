"""Dialogue renders follow the user's direction, and cost no more than needed."""

import base64
import json
import os
import tempfile
import time
import unittest
from unittest import mock

import numpy as np

from backend import app as app_module
from backend import voice_profiler as vp
from backend.correction import OpenAIReview, clip_seconds
from backend.mixdown import SR, encode_wav
from backend.provider import ProviderFailure
from backend.store import FIXTURE, Store

MP3 = (FIXTURE / "audio/S01_SH02_L01.mp3").read_bytes()


class RecipeTests(unittest.TestCase):
    def test_emotion_arc_survives_a_director_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            line = store.state()["lines"][0]
            arc = [{"phrase": line["text"][:10], "emotion": "calm"}, {"phrase": line["text"][10:], "emotion": "angry"}]
            store.direct(line["id"], line["revision"], "Build to a shout.", line["voice"], "calm", emotion_arc=arc)
            store.enqueue(line["id"], line["revision"] + 1, "k1", True)
            recipe = json.loads(store.next_job()["recipe"])
        self.assertEqual(recipe["note"], "Build to a shout.")
        self.assertIn("Build to a shout.", recipe["direction_note"])
        self.assertIn("ANGRY", recipe["direction_note"])  # arc kept alongside the note
        self.assertEqual(recipe["emotion_arc"], arc)


class BreakerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.line = self.store.state()["lines"][0]
        env = mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test", "VOICE_RENDERER": "auto", "VOICE_BACKUP": "1"})
        env.start()
        self.addCleanup(env.stop)
        patch = mock.patch.object(vp, "perform_line", lambda *a: MP3)
        patch.start()
        self.addCleanup(patch.stop)
        self.provider = mock.Mock()
        self.provider.generate.side_effect = ProviderFailure("Voice Director is unavailable: quota used.")
        self.ai = mock.Mock()
        self.ai.plan.return_value = "calm"
        self.ai.transcribe.return_value = "x"
        self.ai.align.return_value = []
        self.ai.listen.return_value = "ok"
        self.ai.suggest.return_value = []
        self.addCleanup(app_module._chatterbox_paused.clear)

    def render(self, key):
        line = self.store.state()["lines"][0]
        self.store.direct(line["id"], line["revision"], f"note {key}", line["voice"], line["emotion"])
        line = self.store.state()["lines"][0]
        self.store.enqueue(line["id"], line["revision"], key, True)
        app_module.run_one(self.store, self.provider, self.ai)
        return self.store.state()["takes"][-1]

    def test_definite_failure_pauses_chatterbox_and_planning(self):
        first = self.render("a")
        self.assertEqual(first["engine"], "openai")
        self.assertEqual((self.provider.generate.call_count, self.ai.plan.call_count), (1, 1))
        second = self.render("b")
        self.assertEqual(second["engine"], "openai")
        # While paused: no Chatterbox request and no planning call.
        self.assertEqual((self.provider.generate.call_count, self.ai.plan.call_count), (1, 1))
        app_module._chatterbox_paused[id(self.provider)] = (time.time() - 1, "expired")
        self.render("c")
        self.assertEqual(self.provider.generate.call_count, 2)  # retried after the pause


class RendererTests(unittest.TestCase):
    def test_retries_once_when_the_take_drifts_and_keeps_the_closer_one(self):
        replies = iter([("Tea quite cold now", b"take-1"), ("Take my coat now", b"take-2")])
        calls = []

        def fake_once(text, voice, direction, emotion):
            calls.append(1)
            said, audio = next(replies)
            return audio, said

        with mock.patch.object(vp, "_perform_once", fake_once):
            self.assertEqual(vp.perform_line("Take my coat now", "cedar", "", "calm"), b"take-2")
        self.assertEqual(len(calls), 2)
        with mock.patch.object(vp, "_perform_once", lambda *a: (b"ok", "Take my coat now")):
            self.assertEqual(vp.perform_line("Take my coat now", "cedar", "", "calm"), b"ok")
        rambles = lambda *a: (b"bad", "I collapse. If you need help, please go get help.")  # noqa: E731
        with mock.patch.object(vp, "_perform_once", rambles):
            with self.assertRaises(vp.VoiceAIError):
                vp.perform_line("I said stay back!", "onyx", "", "angry")

    def test_prompt_is_compact_and_carries_the_direction(self):
        captured = {}

        def fake(path, payload, timeout=90):
            captured.update(payload)
            return {"choices": [{"message": {"audio": {"data": base64.b64encode(MP3).decode(),
                                                       "transcript": "I-I didn't."}}}]}

        with mock.patch.object(vp, "_openai", fake):
            vp.perform_line("I-I didn't.", "verse", "Director: whisper", "fear")
        system = captured["messages"][0]["content"]
        self.assertIn("I-I", system)  # disfluencies are performed, not cleaned up
        self.assertIn("Director: whisper", system)
        self.assertLess(len(system), 700)


class ArcTests(unittest.TestCase):
    def test_arc_is_performed_phrase_by_phrase_in_one_voice(self):
        from backend.app import arc_spans, render_backup

        arc = [{"phrase": "Stay back.", "emotion": "calm"}, {"phrase": "I said stay back!", "emotion": "angry"},
               {"phrase": "Please, just go.", "emotion": "sad"}]
        self.assertEqual(len(arc_spans("Stay back. I said stay back! Please, just go.", arc)), 3)
        self.assertEqual(arc_spans("Stay back. Something else.", arc), [])  # arc no longer matches text
        self.assertEqual(arc_spans("Stay back.", arc[:1]), [])
        calls = []

        def fake(text, voice, direction, emotion):
            calls.append((text, voice, emotion, direction))
            return MP3

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(vp, "perform_line", fake):
            audio, seconds = render_backup(Store(tmp), {
                "text": "Stay back. I said stay back! Please, just go.", "character_id": "Ben",
                "emotion": "calm", "note": "Build to a shout.", "emotion_arc": arc})
        self.assertEqual([(t, v, e) for t, v, e, _ in calls],
                         [("Stay back.", "onyx", "calm"), ("I said stay back!", "onyx", "angry"),
                          ("Please, just go.", "onyx", "sad")])
        self.assertNotIn("Build to a shout.", calls[1][3])  # whole-line note stays out of phrases
        self.assertGreater(seconds, 3 * 1.5)  # three phrases joined

    def test_arc_falls_back_to_one_take_when_a_phrase_fails(self):
        from backend.app import render_backup

        arc = [{"phrase": "Stay back.", "emotion": "calm"}, {"phrase": "Go!", "emotion": "angry"}]
        calls = []

        def fake(text, voice, direction, emotion):
            calls.append(text)
            if text == "Go!":
                raise vp.VoiceAIError("kept changing the words")
            return MP3

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(vp, "perform_line", fake):
            render_backup(Store(tmp), {"text": "Stay back. Go!", "character_id": "Ben", "emotion": "calm",
                                       "note": "Build up.", "emotion_arc": arc})
        self.assertEqual(calls[-1], "Stay back. Go!")


class DynamicsTests(unittest.TestCase):
    def test_arc_restores_loudness_contrast_without_clipping(self):
        import miniaudio
        from backend.app import join_phrases
        from backend.mixdown import encode_mp3

        tone = lambda: encode_mp3((0.3 * np.sin(np.arange(SR) / SR * 2 * np.pi * 220)).astype(np.float32))  # noqa: E731
        out = join_phrases([tone(), tone(), tone()], ["calm", "angry", "sad"])
        x = np.frombuffer(miniaudio.decode(out, nchannels=1, sample_rate=SR).samples, dtype=np.int16) / 32768
        thirds = np.array_split(x[np.abs(x) > 0.01], 3)
        level = [20 * np.log10(np.sqrt(np.mean(t ** 2))) for t in thirds]
        self.assertGreater(level[1] - level[0], 5)   # angry clearly louder than calm (+6 dB)
        self.assertGreater(level[1] - level[2], 6)   # and than sad (+7 dB)
        self.assertLessEqual(np.max(np.abs(x)), 1.0)


class ReviewCostTests(unittest.TestCase):
    def test_reference_is_trimmed_to_twelve_seconds(self):
        long_wav = encode_wav(np.zeros(SR * 25, dtype=np.float32) + 0.1)
        import miniaudio
        clipped = clip_seconds(long_wav, 12)
        self.assertAlmostEqual(miniaudio.decode(clipped, nchannels=1, sample_rate=SR).num_frames / SR, 12, places=1)
        short = encode_wav(np.zeros(SR * 5, dtype=np.float32))
        self.assertIs(clip_seconds(short, 12), short)

    def test_unavailable_alignment_model_is_not_retried(self):
        review = OpenAIReview()
        self.addCleanup(setattr, OpenAIReview, "align_unavailable", "")
        with mock.patch.object(review, "request", side_effect=ProviderFailure("OpenAI returned HTTP 403. Check model access.")) as req:
            with self.assertRaises(ProviderFailure):
                review.align(MP3)
            with self.assertRaises(ProviderFailure):
                review.align(MP3)
        self.assertEqual(req.call_count, 1)


if __name__ == "__main__":
    unittest.main()
