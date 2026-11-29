import io
import json
import tempfile
import unittest
import urllib.error
import uuid
from email import policy
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.app import Import, ProjectCreate, build_app, run_one
from backend.provider import VoiceDirector
from backend.store import FIXTURE, Problem, Store


class Transport:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.requests = []

    def open(self, req, timeout):
        self.requests.append(req)
        if self.error:
            raise self.error
        return io.BytesIO(self.response)


class StudioTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.store = Store(self.directory)
        self.line = self.store.state()["lines"][0]
        self.lid = self.line["id"]
        self.sample = self.lid + "-sample"

    def test_sample_and_restart(self):
        state = self.store.state()
        self.assertEqual(
            (len(state["scenes"]), len(state["lines"]), len(state["takes"])),
            (3, 13, 13),
        )
        self.store.approve(self.lid, 1, self.sample, None)
        self.assertEqual(
            Store(self.directory).state()["lines"][0]["approved"], self.sample
        )

    def test_import_atomic_and_custom_speaker(self):
        scene = self.store.import_scene(
            "Lesson", "Instructor: Gravity pulls.\nLook up.", "Mara"
        )
        lines = [l for l in self.store.state()["lines"] if l["scene"] == scene]
        self.assertEqual(
            [(l["speaker"], l["voice"]) for l in lines],
            [("Instructor", "Mara"), ("Mara", "Mara")],
        )
        count = len(self.store.state()["scenes"])
        with self.assertRaises(Problem):
            self.store.import_scene("Bad", "Theo: Valid.\nMara:", "Theo")
        self.assertEqual(len(self.store.state()["scenes"]), count)

    def test_concurrent_approval_and_direction(self):
        self.store.approve(self.lid, 1, self.sample, None)
        with self.assertRaises(Problem):
            self.store.approve(self.lid, 1, None, None)
        self.store.direct(self.lid, 1, "More curious.", "Theo", "playful")
        with self.assertRaises(Problem):
            self.store.direct(self.lid, 1, "Overwritten", "Theo", "angry")
        with self.assertRaises(Problem):
            self.store.approve(self.lid, 2, self.sample, None)
        row = self.store.state()["lines"][0]
        self.assertEqual((row["revision"], row["approved"]), (2, None))
        self.assertTrue(self.store.media(self.sample).exists())

    def test_approval_ownership(self):
        take = self.store.state()["takes"][1]["id"]
        with self.assertRaises(Problem):
            self.store.approve(self.lid, 1, take, None)

    def test_disabled(self):
        with self.assertRaises(Problem):
            self.store.enqueue(self.lid, 1, str(uuid.uuid4()), False)
        self.assertFalse(self.store.state()["jobs"])

    @patch.dict(
        "os.environ", {"VOICE_MODAL_KEY": "wk-test", "VOICE_MODAL_SECRET": "ws-test"}
    )
    def test_request_id_and_real_multipart_bytes(self):
        key = str(uuid.uuid4())
        self.store.enqueue(self.lid, 1, key, True)
        self.store.enqueue(self.lid, 1, key, True)
        with self.assertRaises(Problem):
            self.store.enqueue(self.lid, 1, str(uuid.uuid4()), True)
        self.store.direct(self.lid, 1, "A completely new direction", "Mara", "sad")
        sound = self.store.media(self.sample).read_bytes()
        net = Transport(sound)
        self.assertTrue(run_one(self.store, VoiceDirector(net)))
        self.assertFalse(run_one(self.store, VoiceDirector(net)))
        req = net.requests[0]
        self.assertTrue(req.full_url.endswith("/generate"))
        self.assertEqual(req.get_header("Modal-key"), "wk-test")
        self.assertEqual(req.get_header("Modal-secret"), "ws-test")
        mim = BytesParser(policy=policy.default).parsebytes(
            ("Content-Type: " + req.get_header("Content-type") + "\r\n\r\n").encode()
            + req.data
        )
        fields = {
            part.get_param("name", header="content-disposition"): part.get_payload(
                decode=True
            )
            for part in mim.iter_parts()
        }
        self.assertEqual(
            fields["reference_audio"], (FIXTURE / "audio/theo_reference.mp3").read_bytes()
        )
        self.assertEqual(fields["emotion"], b"bored")
        self.assertEqual(fields["text"], self.line["text"].encode())
        self.assertNotIn(b"A completely new direction", req.data)
        state = self.store.state()
        self.assertEqual(state["jobs"][0]["state"], "complete")
        generated = state["takes"][-1]
        self.assertEqual((generated["revision"], generated["voice"]), (1, "Theo"))
        self.assertEqual(self.store.media(generated["id"]).read_bytes(), sound)
        with self.assertRaises(Problem):
            self.store.approve(self.lid, 2, generated["id"], None)

    @patch.dict(
        "os.environ", {"VOICE_MODAL_KEY": "wk-test", "VOICE_MODAL_SECRET": "ws-test"}
    )
    def test_provider_failure_stops(self):
        for code, expected in [
            (503, "failed"),
            (422, "failed"),
            (401, "failed"),
            (502, "uncertain"),
        ]:
            key = str(uuid.uuid4())
            self.store.enqueue(self.lid, 1, key, True)
            net = Transport(
                error=urllib.error.HTTPError(
                    "https://test.invalid", code, "error", {}, None
                )
            )
            run_one(self.store, VoiceDirector(net))
            self.assertEqual(self.store.state()["jobs"][-1]["state"], expected)
            self.assertFalse(run_one(self.store, VoiceDirector(net)))
            self.assertEqual(len(net.requests), 1)

    @patch.dict(
        "os.environ", {"VOICE_MODAL_KEY": "wk-test", "VOICE_MODAL_SECRET": "ws-test"}
    )
    def test_unreadable_output_is_not_published(self):
        self.store.enqueue(self.lid, 1, str(uuid.uuid4()), True)
        run_one(self.store, VoiceDirector(Transport(b"not audio")))
        self.assertEqual(len(self.store.state()["takes"]), 13)
        self.assertEqual(self.store.state()["jobs"][0]["state"], "uncertain")

    @patch.dict(
        "os.environ", {"VOICE_MODAL_KEY": "wk-test", "VOICE_MODAL_SECRET": "ws-test"}
    )
    def test_health_filters_response(self):
        net = Transport(json.dumps({"status": "ok", "unexpected": "private"}).encode())
        result = VoiceDirector(net).health()
        self.assertNotIn("unexpected", result)
        self.assertIsNone(net.requests[0].data)

    def test_create_project_and_link_scenes(self):
        # Initial seeded project exists
        state = self.store.state()
        self.assertEqual(len(state["projects"]), 1)
        self.assertEqual(state["projects"][0]["title"], "The Boy Who Cried Wolf")

        # Create new project
        pid = self.store.create_project("Red Riding Hood", "film", "A fairy tale adaptation")
        self.assertTrue(pid)

        # Duplicate title raises Problem(409)
        with self.assertRaises(Problem):
            self.store.create_project("Red Riding Hood", "film")

        # Invalid kind raises Problem(422)
        with self.assertRaises(Problem):
            self.store.create_project("Valid Name", "invalid_kind")

        # Import scene into the new project by project ID
        sid = self.store.import_scene(
            "Woods", "Wolf: What do you have there?\nGirl: Sweets for grandma.", "Mara", project=pid
        )
        self.assertTrue(sid)

        # Verify scene is linked to project
        new_state = self.store.state()
        self.assertEqual(len(new_state["projects"]), 2)
        scene = next(s for s in new_state["scenes"] if s["id"] == sid)
        self.assertEqual(scene["project"], pid)
        self.assertEqual(scene["movie"], "Red Riding Hood")


class ProjectApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_project_endpoints(self):
        with tempfile.TemporaryDirectory() as directory:
            app = build_app(directory, live=False)
            async with app.router.lifespan_context(app):
                user, _ = app.state.auth.register(
                    "Director", "dir@example.com", "strongpassword123"
                )
                request = SimpleNamespace(state=SimpleNamespace(user=user))
                routes = {
                    (r.path, tuple(r.methods) if hasattr(r, "methods") else ()): r.endpoint
                    for r in app.routes
                    if hasattr(r, "endpoint")
                }

                # Find endpoints by path and method
                get_projects = next(
                    ep for (p, m), ep in routes.items() if p == "/api/projects" and "GET" in m
                )
                post_projects = next(
                    ep for (p, m), ep in routes.items() if p == "/api/projects" and "POST" in m
                )
                post_scenes = next(
                    ep for (p, m), ep in routes.items() if p == "/api/scenes" and "POST" in m
                )
                get_studio = next(
                    ep for (p, m), ep in routes.items() if p == "/api/studio" and "GET" in m
                )

                # List initial projects
                projects = get_projects(request)
                self.assertEqual(len(projects), 1)
                self.assertEqual(projects[0]["title"], "The Boy Who Cried Wolf")

                # Create project
                created = post_projects(
                    request,
                    ProjectCreate(
                        title="Space Odyssey", kind="series", description="Sci-fi drama"
                    ),
                )
                self.assertEqual(created["title"], "Space Odyssey")
                self.assertEqual(created["kind"], "series")
                self.assertTrue(created["id"])

                # Create scene under new project
                res = post_scenes(
                    request,
                    Import(
                        title="Launch",
                        script="Pilot: All systems go.",
                        voice="Mara",
                        movie="Space Odyssey",
                        project=created["id"],
                    ),
                )
                self.assertTrue(res["id"])

                # Check studio state contains project and scene with project link
                state = get_studio(request)
                self.assertEqual(len(state["projects"]), 2)
                sc = next(s for s in state["scenes"] if s["id"] == res["id"])
                self.assertEqual(sc["project"], created["id"])
                self.assertEqual(sc["movie"], "Space Odyssey")


class ProviderErrorTests(unittest.TestCase):
    def _fail(self, code, body):
        import io as _io
        import urllib.error
        from unittest import mock as _mock
        from backend.provider import ProviderFailure, VoiceDirector

        class Opener:
            def open(self, req, timeout):
                raise urllib.error.HTTPError(req.full_url, code, "x", {}, _io.BytesIO(body))

        with _mock.patch.dict("os.environ", {"VOICE_MODAL_KEY": "wk-test", "VOICE_MODAL_SECRET": "ws-test"}):
            with self.assertRaises(ProviderFailure) as caught:
                VoiceDirector(Opener()).generate(
                    {"text": "Hi", "character_id": "Theo", "shot_id": "S1", "line_id": "L1", "emotion": "calm"},
                    FIXTURE / "audio/theo_reference.mp3")
        return caught.exception

    def test_provider_details_are_shown(self):
        quota = self._fail(503, b'{"detail":"The approved generation batch has been used."}')
        self.assertIn("approved generation batch has been used", str(quota))
        self.assertFalse(quota.uncertain)  # nothing was generated; safe to retry later
        form = self._fail(422, b'{"detail":[{"field":"text","message":"Field required"}]}')
        self.assertIn("text: Field required", str(form))
