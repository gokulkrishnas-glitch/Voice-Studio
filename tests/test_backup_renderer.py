"""Backup renderer: gpt-audio renders when Chatterbox definitely cannot."""

import io
import json
import os
import tempfile
import unittest
from unittest import mock

from backend import voice_profiler as vp
from backend.app import run_one
from backend.provider import ProviderFailure
from backend.store import FIXTURE, Store

MP3 = (FIXTURE / "audio/S01_SH02_L01.mp3").read_bytes()


class BackupRendererTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.line = self.store.state()["lines"][0]
        env = mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test", "VOICE_RENDERER": "auto", "VOICE_BACKUP": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.calls = []

        def perform(text, voice, direction, emotion):
            self.calls.append((text, voice, direction, emotion))
            return MP3

        patch = mock.patch.object(vp, "perform_line", perform)
        patch.start()
        self.addCleanup(patch.stop)

    def render(self, provider):
        self.store.enqueue(self.line["id"], self.line["revision"], f"job-{len(self.calls)}-{id(provider)}", True)
        run_one(self.store, provider)
        state = self.store.state()
        return state["jobs"][-1], (state["takes"][-1] if state["jobs"][-1]["take"] else None)

    def test_quota_error_falls_back_and_is_labelled(self):
        provider = mock.Mock()
        provider.generate.side_effect = ProviderFailure("Voice Director is unavailable: The approved generation batch has been used.")
        job, take = self.render(provider)
        self.assertEqual(job["state"], "complete")
        self.assertEqual(take["engine"], "openai")
        self.assertIn("approved generation batch", job["message"])
        text, voice, direction, emotion = self.calls[0]
        self.assertEqual((text, voice, emotion), (self.line["text"], "verse", self.line["emotion"]))  # Theo -> verse

    def test_uncertain_dispatch_never_falls_back(self):
        provider = mock.Mock()
        provider.generate.side_effect = ProviderFailure("Connection dropped mid-render.", uncertain=True)
        job, take = self.render(provider)
        self.assertEqual(job["state"], "uncertain")
        self.assertEqual(self.calls, [])

    def test_chatterbox_success_is_preferred(self):
        provider = mock.Mock()
        provider.generate.return_value = (MP3, 1.9)
        job, take = self.render(provider)
        self.assertEqual(take["engine"], "chatterbox")
        self.assertEqual(self.calls, [])

    def test_openai_only_mode_and_disabled_backup(self):
        provider = mock.Mock()
        with mock.patch.dict(os.environ, {"VOICE_RENDERER": "openai"}):
            job, take = self.render(provider)
        provider.generate.assert_not_called()
        self.assertEqual(take["engine"], "openai")
        provider.generate.side_effect = ProviderFailure("Quota used.")
        with mock.patch.dict(os.environ, {"VOICE_BACKUP": "0"}):
            self.store.enqueue(self.line["id"], self.line["revision"], "job-disabled", True)
            run_one(self.store, provider)
        self.assertEqual(self.store.state()["jobs"][-1]["state"], "failed")

    def test_backup_failure_reports_both_causes(self):
        provider = mock.Mock()
        provider.generate.side_effect = ProviderFailure("Quota used.")
        with mock.patch.object(vp, "perform_line", side_effect=vp.VoiceAIError("HTTP 429 rate limit")):
            job, _ = self.render(provider)
        self.assertEqual(job["state"], "failed")
        self.assertIn("Quota used.", job["message"])
        self.assertIn("429", job["message"])

    def test_ai_character_keeps_its_own_voice(self):
        self.assertEqual(vp.backup_voice({"openai_voice": "cedar", "seed": "Theo"}, "abc"), "cedar")
        self.assertEqual(vp.backup_voice({"seed": "Ben"}, "abc"), "onyx")
        self.assertEqual(vp.backup_voice(None, "Mara"), "sage")


if __name__ == "__main__":
    unittest.main()
