"""Tests for multi-emotion direction, soundscapes ambience, and foley master mixing."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from backend.app import build_app
from backend.emotion_director import compile_chatterbox_direction, predict_emotion_arc
from backend.soundscapes import (
    FOLEY_PRESETS,
    SOUNDSCAPE_PRESETS,
    mix_master_scene,
    synthesize_foley,
    synthesize_soundscape,
)
from backend.store import Problem, Store


class SoundDirectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        state = self.store.state()
        self.line = state["lines"][0]
        self.scene = state["scenes"][0]
        self.take = state["takes"][0]["id"]

    def test_predict_emotion_arc_parses_dramatic_shifts(self):
        text = "Run, the wolf is here! Wait... did you hear that? Shh, it is safe now."
        spans = predict_emotion_arc(text)
        self.assertGreaterEqual(len(spans), 3)
        self.assertEqual(spans[0]["emotion"], "panic")
        self.assertIn(spans[-1]["emotion"], ("calm", "gentle"))

        compiled = compile_chatterbox_direction(text, spans, "Speak clearly.")
        self.assertTrue(compiled["has_mixed_emotions"])
        self.assertIn("[emotion: panic]", compiled["tagged_text"])
        self.assertIn("DYNAMIC EMOTION ARC", compiled["direction_note"])

    def test_direct_line_with_emotion_arc_and_foley(self):
        arc = [
            {"id": "s1", "phrase": "First part", "emotion": "calm"},
            {"id": "s2", "phrase": "Second part", "emotion": "panic"},
        ]
        foley = [
            {"id": "f1", "sfx": "gun_cock", "label": "Gun Cock", "position": "start", "offset": 0.0, "volume": 0.8},
            {"id": "f2", "sfx": "gunshot", "label": "Gunshot", "position": "middle", "offset": 1.2, "volume": 0.9},
        ]
        ambience = {"type": "beach", "volume": 0.35}

        self.store.direct(
            self.line["id"],
            1,
            "Urgent delivery",
            "Theo",
            "panic",
            emotion_arc=arc,
            foley=foley,
            ambience=ambience,
        )

        state = self.store.state()
        updated_line = [l for l in state["lines"] if l["id"] == self.line["id"]][0]
        self.assertEqual(updated_line["revision"], 2)
        saved_arc = json.loads(updated_line["emotion_arc"])
        self.assertEqual(len(saved_arc), 2)
        self.assertEqual(saved_arc[1]["emotion"], "panic")

        saved_foley = json.loads(updated_line["foley"])
        self.assertEqual(len(saved_foley), 2)
        self.assertEqual(saved_foley[0]["sfx"], "gun_cock")

        saved_amb = json.loads(updated_line["ambience"])
        self.assertEqual(saved_amb["type"], "beach")

    def test_save_scene_ambience(self):
        amb_data = {"type": "beach", "volume": 0.30, "name": "Coastal Beach Waves"}
        self.store.save_scene_ambience(self.scene["id"], amb_data)

        state = self.store.state()
        updated_scene = [s for s in state["scenes"] if s["id"] == self.scene["id"]][0]
        saved = json.loads(updated_scene["ambience"])
        self.assertEqual(saved["type"], "beach")
        self.assertAlmostEqual(saved["volume"], 0.30)

    def test_soundscape_presets_and_procedural_generation(self):
        state = self.store.state()
        self.assertIn("soundscapes", state)
        self.assertIn("foley", state)
        self.assertGreaterEqual(len(state["soundscapes"]), len(SOUNDSCAPE_PRESETS))
        self.assertGreaterEqual(len(state["foley"]), len(FOLEY_PRESETS))

        beach_wav = synthesize_soundscape("beach", 1.0)
        self.assertTrue(beach_wav.startswith(b"RIFF"))

        gunshot_wav = synthesize_foley("gunshot")
        self.assertTrue(gunshot_wav.startswith(b"RIFF"))
        self.assertIn("train_journey", SOUNDSCAPE_PRESETS)
        self.assertIn("train_horn", FOLEY_PRESETS)

    def test_reusable_sound_library_and_project_scope(self):
        project = self.store.create_project("Railway Mystery", "series")
        scene = self.store.import_scene("Night Express", project=project)
        wav = synthesize_foley("train_horn")
        sound = self.store.save_custom_sound(
            wav, "Platform announcement", "Transport", "ambience", "wav",
            "Muffled station announcement with rail noise.", project,
        )

        state = self.store.state()
        asset = next(item for item in state["sounds"] if item["id"] == sound["id"])
        self.assertEqual((asset["kind"], asset["project"]), ("ambience", project))
        self.assertTrue(self.store.custom_sound_path(sound["id"]).is_file())

        self.store.save_scene_ambience(scene, {"type": sound["id"], "volume": 0.3})
        with self.assertRaises(Problem):
            self.store.save_scene_ambience(
                self.scene["id"], {"type": sound["id"], "volume": 0.3}
            )

        self.store.archive_custom_sound(sound["id"], True)
        self.assertFalse(any(item["id"] == sound["id"] for item in self.store.state()["sounds"]))
        # Archiving removes future selection but preserves existing scene playback.
        self.assertTrue(self.store.custom_sound_path(sound["id"]).is_file())

    def test_uploaded_audio_is_validated(self):
        with self.assertRaises(Problem):
            self.store.save_custom_sound(b"not audio", "Broken", "Custom")

    def test_render_master_composite_with_ambience_and_foley(self):
        # Configure line with foley cues and scene with ambience
        self.store.save_scene_ambience(self.scene["id"], {"type": "beach", "volume": 0.25})
        foley = [{"id": "f1", "sfx": "gunshot", "position": "middle", "offset": 0.5, "volume": 0.85}]
        self.store.direct(self.line["id"], 1, "Tense scene", "Theo", "panic", foley=foley)

        # Render master composite
        comp_filename, duration = self.store.render_master_composite(self.line["id"], self.take)
        self.assertTrue(comp_filename.startswith("composite_"))
        self.assertGreater(duration, 0.5)

        comp_path = self.store.composite_media(self.take)
        self.assertTrue(comp_path.is_file())
        self.assertTrue(comp_path.read_bytes().startswith(b"RIFF"))

    def test_import_scene_with_characters_and_empty_script(self):
        new_scene = self.store.import_scene(
            title="Cliffside Confrontation",
            script="",
            movie="The Boy Who Cried Wolf",
            setting="Stormy ocean cliffside",
            characters=["Theo", "Mara"],
            ambience={"type": "beach", "volume": 0.3},
        )
        self.assertTrue(new_scene.startswith("S"))
        state = self.store.state()
        created = [s for s in state["scenes"] if s["id"] == new_scene][0]
        self.assertEqual(created["title"], "Cliffside Confrontation")
        self.assertEqual(created["setting"], "Stormy ocean cliffside")
        self.assertIn("Theo", created["characters"])
        self.assertIn("Mara", created["characters"])
        # Scene has no lines initially
        lines = [l for l in state["lines"] if l["scene"] == new_scene]
        self.assertEqual(len(lines), 0)

    def test_add_dialogue_line_and_music_cue(self):
        # Add a dialogue line
        d_line_id = self.store.add_line(
            scene_id=self.scene["id"],
            speaker="Theo",
            text="I will not let you destroy this village!",
            voice="Theo",
            emotion="confident",
            line_type="dialogue",
        )
        self.assertTrue(d_line_id.startswith(self.scene["id"]))

        # Add a musical score cue
        m_line_id = self.store.add_line(
            scene_id=self.scene["id"],
            speaker="Musical Score",
            text="Cinematic Strings Swell",
            voice="score",
            emotion="dramatic",
            line_type="music",
            music_track="strings_swell",
            seconds=4.0,
        )
        self.assertTrue(m_line_id.startswith(self.scene["id"]))

        state = self.store.state()
        d_line = [l for l in state["lines"] if l["id"] == d_line_id][0]
        self.assertEqual(d_line["line_type"], "dialogue")
        self.assertEqual(d_line["speaker"], "Theo")

        m_line = [l for l in state["lines"] if l["id"] == m_line_id][0]
        self.assertEqual(m_line["line_type"], "music")
        self.assertEqual(m_line["music_track"], "strings_swell")
        # Music line has auto-generated and approved take
        self.assertIsNotNone(m_line["approved"])

    def test_reorder_and_move_lines(self):
        # Add two lines to scene
        l1 = self.store.add_line(self.scene["id"], speaker="Mara", text="Line 1", voice="Mara")
        l2 = self.store.add_line(self.scene["id"], speaker="Theo", text="Line 2", voice="Theo")

        # Move l2 up
        self.store.move_line(l2, "up")
        state = self.store.state()
        scene_lines = [l for l in state["lines"] if l["scene"] == self.scene["id"]]
        idx_l2 = next(i for i, l in enumerate(scene_lines) if l["id"] == l2)
        idx_l1 = next(i for i, l in enumerate(scene_lines) if l["id"] == l1)
        self.assertLess(idx_l2, idx_l1)

        # Move l2 down
        self.store.move_line(l2, "down")
        state = self.store.state()
        scene_lines = [l for l in state["lines"] if l["scene"] == self.scene["id"]]
        idx_l2 = next(i for i, l in enumerate(scene_lines) if l["id"] == l2)
        idx_l1 = next(i for i, l in enumerate(scene_lines) if l["id"] == l1)
        self.assertGreater(idx_l2, idx_l1)

    def test_delete_line(self):
        l1 = self.store.add_line(self.scene["id"], speaker="Mara", text="Line to delete", voice="Mara")
        state = self.store.state()
        self.assertTrue(any(l["id"] == l1 for l in state["lines"]))

        self.store.delete_line(l1)
        state = self.store.state()
        self.assertFalse(any(l["id"] == l1 for l in state["lines"]))

    def test_render_entire_scene_master(self):
        # Approve existing line take so scene has recorded content
        self.store.approve(self.line["id"], 1, self.take, None)

        # Add a musical score beat
        self.store.add_line(
            self.scene["id"],
            speaker="Musical Score",
            text="Cinematic Strings Swell",
            voice="score",
            line_type="music",
            music_track="strings_swell",
            seconds=4.0,
        )

        filename, duration = self.store.render_scene_master(self.scene["id"])
        self.assertTrue(filename.startswith(f"scene_{self.scene['id']}_master"))
        self.assertGreater(duration, 3.0)

        master_path = self.store.scene_master_media(self.scene["id"])
        self.assertTrue(master_path.is_file())
        self.assertTrue(master_path.read_bytes().startswith(b"RIFF"))


if __name__ == "__main__":
    unittest.main()
