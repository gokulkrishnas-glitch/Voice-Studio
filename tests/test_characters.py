import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock

from backend.app import run_one
from backend.characters import VoiceProfile, save_version, select_version, set_archived
from backend.store import FIXTURE, Problem, Store


class CharacterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / "director")
        self.other = Store(Path(temp.name) / "other")
        self.profile = VoiceProfile(
            name="Nila", brief="Warm patient teacher", audition="Listen closely."
        )

    def test_casting_versions_keep_existing_lines_and_queued_auditions_stable(self):
        first = save_version(self.store, self.profile)
        voice = first["id"]
        self.assertEqual(self.store.reference(voice).name, "mara_reference.mp3")
        scene = self.store.import_scene("Lesson", "Listen closely.", voice, "School")
        line = next(l for l in self.store.state()["lines"] if l["scene"] == scene)
        self.assertEqual(line["speaker"], "Nila")
        self.store.enqueue(line["id"], 1, "original-job", True)
        second = save_version(
            self.store,
            self.profile.model_copy(
                update={
                    "parent": voice,
                    "movie": "Moon",
                    "basis": "Ben",
                    "correction": "More grit",
                }
            ),
            character=first["character"],
        )
        select_version(self.store, first["character"], second["id"])
        with self.assertRaises(Problem):
            self.store.import_scene("Other", "Hello", second["id"], "School")
        self.store.import_scene("Moon scene", "Hello", second["id"], "moon")
        set_archived(self.store, first["character"], True)
        with self.assertRaises(Problem):
            self.store.import_scene("Moon 2", "Hello", second["id"], "moon")
        self.store.direct(line["id"], 1, "Quiet", voice, "calm")
        self.assertEqual(
            json.loads(self.store.next_job()["recipe"])["character_id"], voice
        )
        set_archived(self.store, first["character"], False)
        self.store.import_scene("Moon 2", "Hello", second["id"], "moon")
        self.assertEqual(
            Store(self.store.root).reference(voice), self.store.reference(voice)
        )
        with self.assertRaises(Problem):
            self.other.reference(voice)
        self.assertEqual(self.other.state()["versions"], [])

    def test_authorized_wav_reaches_synthesis_and_take_review(self):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as clip:
            clip.setparams((1, 2, 24000, 0, "NONE", "NONE"))
            clip.writeframes(bytes(48000))
        sample = buffer.getvalue()
        draft = self.profile.model_copy(update={"basis": "upload"})
        with self.assertRaises(Problem):
            save_version(self.store, draft, sample)
        draft.authorized = True
        with self.assertRaises(Problem):
            save_version(self.store, draft, b"unreadable")
        with self.assertRaises(Problem):
            save_version(self.store, draft, sample[:-200])
        voice = save_version(self.store, draft, sample)["id"]
        with self.assertRaises(Problem):
            self.store.enqueue(voice, 1, "no-spend", False)
        self.store.enqueue(voice, 1, "audition-job", True)
        provider, ai = Mock(), Mock()
        provider.generate.return_value = (
            (FIXTURE / "audio/theo_reference.mp3").read_bytes(),
            5.0,
        )
        ai.plan.return_value, ai.transcribe.return_value = "gentle", draft.audition
        ai.listen.return_value, ai.suggest.return_value = "Matches the reference.", []
        run_one(self.store, provider, ai)
        recipe, reference = provider.generate.call_args.args
        self.assertEqual(
            (recipe["text"], reference.read_bytes()), (draft.audition, sample)
        )
        self.assertEqual(ai.listen.call_args.args[1], sample)
        self.assertIn(draft.brief, ai.plan.call_args.args[0]["direction_note"])
        self.assertEqual(len(self.store.state()["lines"]), 13)
        self.assertEqual(self.store.state()["reviews"][0]["status"], "complete")

    def test_refining_historical_reference_and_concurrent_edits(self):
        first = save_version(self.store, self.profile)
        second = save_version(
            self.store,
            self.profile.model_copy(update={"parent": first["id"], "basis": "Ben"}),
            character=first["character"],
        )
        fork = self.profile.model_copy(
            update={"parent": second["id"], "based_on": first["id"], "basis": "keep"}
        )
        third = save_version(self.store, fork, character=first["character"])
        self.assertEqual(
            self.store.reference(third["id"]), self.store.reference(first["id"])
        )
        with self.assertRaises(Problem):
            save_version(self.store, fork, character=first["character"])

    def test_voice_prediction_heuristics_for_different_roles(self):
        from backend.voice_profiler import heuristic_predict

        # Test 1: Bass Voice Actor / Role
        bass = heuristic_predict(
            role="Hardboiled Detective",
            personality="Deep bass voice, gruff, imposing, stern",
            look="Tall burly 50-year-old with a broad chest and heavy jaw",
        )
        self.assertEqual(bass["seed"], "Ben")
        self.assertLessEqual(bass["pitch"], -2)
        self.assertIn("Bass", bass["vocal_pattern"])
        self.assertTrue(len(bass["audition"]) > 10)

        # Test 2: Childish High-Pitched Role
        childish = heuristic_predict(
            role="Playful Little Boy",
            personality="Childish, hyperactive, high-pitched, excited squeaky voice",
            look="8-year-old small boy with messy hair",
        )
        self.assertEqual(childish["seed"], "Theo")
        self.assertGreaterEqual(childish["pitch"], 2)
        self.assertIn("Childish", childish["vocal_pattern"])
        self.assertEqual(childish["emotion"], "playful")

        # Test 3: Stuttering & Anxious Role
        stutter = heuristic_predict(
            role="Panicked Technician",
            personality="Stuttering, terrified, hesitant, highly anxious",
            look="Twitchy nervous youth trembling in a lab coat",
        )
        self.assertEqual(stutter["seed"], "Theo")
        self.assertIn("Stuttering", stutter["vocal_pattern"])
        self.assertIn("fear", stutter["emotion"])
        self.assertIn("W-wait", stutter["audition"])
        self.assertIn("repetition", stutter["delivery"].lower())

    def test_save_character_with_predicted_role_and_image(self):
        profile = VoiceProfile(
            name="Garrick",
            movie="Cyberpunk Noir",
            role="Underground Syndicate Enforcer",
            personality="Deep bass voice, slow and chillingly calm",
            look="Heavy cybernetic muscular frame with scarred jaw",
            vocal_pattern="Deep Bass & Heavy Chest Resonance",
            seed="Ben",
            pitch=-3,
            color=-3,
            emotion="calm",
            audition="Step into the light. You have five seconds to explain yourself.",
            brief="An enforcer who lets his low resonant voice do the intimidation.",
            sound="Deep resonant bass with chest warmth and rough low undertones",
            delivery="Slow, heavy cadence with prolonged pauses",
            basis="design",
            authorized=True,
        )
        # 1-second synthetic WAV for design reference
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as clip:
            clip.setparams((1, 2, 24000, 0, "NONE", "NONE"))
            clip.writeframes(bytes(48000))
        audio = buffer.getvalue()

        # Save image in store
        img_data = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
        img_name = self.store.save_image(img_data, "png")
        profile.image = img_name

        result = save_version(self.store, profile, audio=audio)
        self.assertTrue(result["id"])

        # Verify saved version profile contains the role and image fields
        versions = self.store.state()["versions"]
        saved = next(v for v in versions if v["id"] == result["id"])
        self.assertEqual(saved["role"], "Underground Syndicate Enforcer")
        self.assertEqual(saved["vocal_pattern"], "Deep Bass & Heavy Chest Resonance")
        self.assertEqual(saved["image"], img_name)
        self.assertEqual(saved["pitch"], -3)
        self.assertEqual(saved["color"], -3)
        self.assertEqual(saved["seed"], "Ben")
