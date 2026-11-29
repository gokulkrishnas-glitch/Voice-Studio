import json
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend.app import run_one_sound
from backend.sound_direction import compile_prompt, deterministic_prompt
from backend.sound_provider import MUSIC_MODEL, SFX_MODEL, SoundDirector
from backend.store import Problem, Store
from tests.test_collaboration import request


FIXTURE_AUDIO = next((Path(__file__).parents[1] / "fixtures/wolf/audio").glob("*.mp3"))


class Reply:
    def __init__(self, audio):
        self.audio = audio
        self.headers = {
            "request-id": "request-123",
            "character-cost": "320",
            "song-id": "song-123",
        }

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self, limit):
        return self.audio


class Opener:
    def __init__(self, audio):
        self.audio = audio
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        return Reply(self.audio)


def recipe(kind="foley"):
    return {
        "request_key": "e6ff241e-8dbc-447b-9100-5cd26ef652d5",
        "name": "Night train pass",
        "kind": kind,
        "category": "Transport",
        "project": "",
        "brief": "A heavy passenger train rushes past at night",
        "source": "steel passenger train",
        "action": "approaches, crosses, then recedes",
        "environment": "open rural platform after rain",
        "perspective": "close trackside stereo microphone",
        "texture": "detailed rail clatter and clean deep rumble",
        "timing": "fast pass with a natural tail",
        "mood": "uneasy anticipation",
        "style": "photoreal cinematic field recording",
        "avoid": "horns, voices, clipping",
        "duration": 8.0 if kind != "music" else 20.0,
        "loop": kind == "ambience",
        "prompt_influence": 0.6,
        "instruments": "low strings and felt piano",
        "tempo": "72 BPM",
        "structure": "sparse opening, gradual lift, clean ending",
        "instrumental": True,
    }


class SoundGenerationTests(unittest.TestCase):
    def test_prompt_compiler_is_bounded_and_uses_one_small_sol_call(self):
        fallback = deterministic_prompt(recipe())
        self.assertIn("Microphone perspective", fallback)
        self.assertIn("Avoid", fallback)
        self.assertLessEqual(len(fallback), 450)

        ai = Mock()
        ai.sol.return_value = {"prompt": "Detailed cinematic train pass, no horn."}
        prompt_text, compiler = compile_prompt(recipe(), ai)
        self.assertEqual(compiler, "gpt-6.2-sol")
        self.assertEqual(prompt_text, "Detailed cinematic train pass, no horn.")
        self.assertEqual(ai.sol.call_count, 1)
        self.assertEqual(ai.sol.call_args.kwargs["max_output_tokens"], 180)

        ai.sol.side_effect = RuntimeError("offline")
        prompt_text, compiler = compile_prompt(recipe(), ai)
        self.assertEqual((prompt_text, compiler), (fallback, "structured-fallback"))

    def test_provider_uses_current_sfx_and_music_models(self):
        audio = FIXTURE_AUDIO.read_bytes()
        opener = Opener(audio)
        with patch.dict(os.environ, {"ELEVENLABS_API_KEY": "secret-test-key"}):
            provider = SoundDirector(opener=opener)
            _, duration, metadata = provider.generate(recipe(), "Train pass")
            self.assertGreater(duration, 0)
            request, timeout = opener.requests[-1]
            payload = json.loads(request.data)
            self.assertEqual(payload["model_id"], SFX_MODEL)
            self.assertEqual(payload["duration_seconds"], 8.0)
            self.assertEqual(payload["prompt_influence"], 0.6)
            self.assertIn("/v1/sound-generation", request.full_url)
            self.assertEqual(timeout, 180)
            self.assertEqual(metadata["character_cost"], "320")

            _, _, metadata = provider.generate(recipe("music"), "Original score")
            request, timeout = opener.requests[-1]
            payload = json.loads(request.data)
            self.assertEqual(payload["model_id"], MUSIC_MODEL)
            self.assertEqual(payload["music_length_ms"], 20000)
            self.assertTrue(payload["force_instrumental"])
            self.assertIn("/v1/music", request.full_url)
            self.assertEqual(timeout, 660)
            self.assertEqual(metadata["song_id"], "song-123")

    def test_job_publishes_real_audio_with_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            job_id = store.enqueue_sound(recipe())
            provider = Mock()
            provider.generate.return_value = (
                FIXTURE_AUDIO.read_bytes(),
                1.0,
                {
                    "provider": "elevenlabs",
                    "model": SFX_MODEL,
                    "format": "mp3",
                    "request_id": "request-123",
                },
            )
            self.assertTrue(run_one_sound(store, provider))
            state = store.state()
            job = next(row for row in state["sound_jobs"] if row["id"] == job_id)
            self.assertEqual(job["state"], "complete")
            asset = next(row for row in state["sounds"] if row["id"] == job["sound"])
            self.assertEqual(asset["source"], "generated")
            self.assertEqual(asset["model"], SFX_MODEL)
            self.assertIn("train", asset["prompt"].lower())
            self.assertTrue(store.custom_sound_path(asset["id"]).is_file())

    def test_recording_provenance_is_not_labelled_as_upload(self):
        from backend.soundscapes import synthesize_foley

        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            saved = store.save_custom_sound(
                synthesize_foley("door_slam"), "Door take", "Foley",
                source="recording",
            )
            asset = next(row for row in store.state()["sounds"] if row["id"] == saved["id"])
            self.assertEqual(asset["source"], "recording")

    def test_request_keys_are_idempotent_and_active_queue_is_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            first = store.enqueue_sound(recipe())
            self.assertEqual(store.enqueue_sound(recipe()), first)
            self.assertEqual(len(store.state()["sound_jobs"]), 1)
            for number in (2, 3):
                item = recipe()
                item["request_key"] = f"e6ff241e-8dbc-447b-9100-5cd26ef652d{number}"
                store.enqueue_sound(item)
            fourth = recipe()
            fourth["request_key"] = "e6ff241e-8dbc-447b-9100-5cd26ef652d4"
            with self.assertRaises(Problem) as error:
                store.enqueue_sound(fourth)
            self.assertEqual(error.exception.status, 429)


class SoundGenerationApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_request_runs_to_a_real_stored_asset(self):
        from backend.app import build_app

        provider = Mock()
        provider.generate.return_value = (
            FIXTURE_AUDIO.read_bytes(), 1.0,
            {"provider": "elevenlabs", "model": SFX_MODEL, "format": "mp3"},
        )
        with tempfile.TemporaryDirectory() as directory:
            app = build_app(directory, live=False, sound_provider=provider)
            async with app.router.lifespan_context(app):
                user, _ = app.state.auth.register(
                    "Sound Owner", "sound@example.com", "a production sound password"
                )
                token, csrf, _, _ = app.state.auth.create_session(user["id"], False)
                status, queued = await request(
                    app, "POST", "/api/sound-generations", cookie=token, csrf=csrf,
                    body=recipe(),
                )
                self.assertEqual(status, 202)
                self.assertEqual(queued["state"], "queued")
                for _ in range(30):
                    await asyncio.sleep(0.05)
                    status, state = await request(app, "GET", "/api/studio", cookie=token)
                    job = next(row for row in state["sound_jobs"] if row["id"] == queued["id"])
                    if job["state"] == "complete":
                        break
                self.assertEqual(job["state"], "complete")
                self.assertTrue(any(sound["id"] == job["sound"] for sound in state["sounds"]))


if __name__ == "__main__":
    unittest.main()
