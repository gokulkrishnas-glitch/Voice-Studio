import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from backend.app import run_one
from backend.correction import locate, review
from backend.provider import ProviderFailure
from backend.store import Store


class CorrectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.line = self.store.state()["lines"][0]
        self.take = self.store.state()["takes"][0]["id"]
        self.ai = Mock()
        self.ai.plan.return_value = "gentle"
        self.ai.transcribe.return_value = self.line["text"]
        self.ai.align.return_value = []
        self.ai.listen.return_value = "The final word sounds rushed."
        self.ai.suggest.return_value = [
            {
                "phrase": "up here",
                "observation": "Rushed ending",
                "suggestion": "Ease into the last word.",
            }
        ]

    def test_direct_render_review_and_human_selection(self):
        store, line = self.store, self.line
        store.direct(line["id"], 1, "Make the ending gentler.", "Theo", "neutral")
        store.enqueue(line["id"], 2, "test-job", True)
        provider = Mock()
        provider.generate.return_value = (store.media(self.take).read_bytes(), 1.9)
        run_one(store, provider, self.ai)
        recipe = provider.generate.call_args.args[0]
        self.assertEqual((recipe["emotion"], recipe["text"]), ("gentle", line["text"]))
        self.assertEqual(
            self.ai.plan.call_args.args[0]["direction_note"], "Make the ending gentler."
        )
        state = store.state()
        take = state["takes"][-1]
        self.assertEqual(state["reviews"][0]["status"], "complete")
        self.assertEqual(state["reviews"][0]["take"], take["id"])
        self.assertIsNone(state["lines"][0]["approved"])
        store.approve(line["id"], 2, take["id"], None)
        self.assertEqual(store.state()["lines"][0]["approved"], take["id"])
        review(store, take["id"], self.ai)
        self.ai.listen.assert_called_once()

    def test_partial_review_retries_only_missing_stage(self):
        self.ai.listen.side_effect = [
            ProviderFailure("Quota reached"),
            "Clear delivery.",
        ]
        review(self.store, self.take, self.ai)
        result = self.store.state()["reviews"][0]
        self.assertEqual(
            (result["status"], result["transcript"]), ("failed", self.line["text"])
        )
        review(self.store, self.take, self.ai)
        self.ai.transcribe.assert_called_once()
        self.assertEqual(self.store.state()["reviews"][0]["status"], "complete")

    def test_planner_failure_does_not_dispatch(self):
        self.ai.plan.side_effect = ProviderFailure("Model unavailable")
        self.store.enqueue(self.line["id"], 1, "job", True)
        provider = Mock()
        run_one(self.store, provider, self.ai)
        provider.generate.assert_not_called()
        self.assertEqual(self.store.state()["jobs"][0]["state"], "failed")


    def test_findings_are_pinpointed_on_the_take_timeline(self):
        self.ai.align.return_value = [
            {"word": "Help!", "start": 0.10, "end": 0.42},
            {"word": "The", "start": 0.50, "end": 0.61},
            {"word": "wolf's", "start": 0.61, "end": 0.95},
            {"word": "up", "start": 1.02, "end": 1.20},
            {"word": "here.", "start": 1.20, "end": 1.55},
        ]
        self.ai.suggest.return_value = [
            {"phrase": "up here", "observation": "Rushed", "suggestion": "Ease in."},
            {"phrase": "", "observation": "Low energy", "suggestion": "Lift it."},
            {"phrase": "over the hill", "observation": "Dropped", "suggestion": "Say it."},
        ]
        review(self.store, self.take, self.ai)
        result = self.store.state()["reviews"][0]
        import json
        found = json.loads(result["findings"])
        self.assertEqual(result["status"], "complete")
        self.assertAlmostEqual(found[0]["start"], 0.96, places=2)
        self.assertAlmostEqual(found[0]["end"], 1.61, places=2)
        self.assertIsNone(found[1]["start"])  # whole-line finding
        self.assertIsNone(found[2]["start"])  # phrase not heard in the audio
        self.assertEqual(len(json.loads(result["words"])), 5)

    def test_director_markers_reach_the_review(self):
        with self.store.connection(True) as db:
            db.execute(
                'INSERT INTO markers(take,start,"end",phrase,note) VALUES(?,?,?,?,?)',
                (self.take, 0.2, 0.8, "wolf", "Sharper"),
            )
        review(self.store, self.take, self.ai)
        ctx = self.ai.suggest.call_args.args[0]
        self.assertEqual(ctx["director_markers"][0]["note"], "Sharper")

    def test_alignment_failure_keeps_review_usable(self):
        self.ai.align.side_effect = ProviderFailure("whisper-1 unavailable")
        review(self.store, self.take, self.ai)
        result = self.store.state()["reviews"][0]
        self.assertEqual(result["status"], "complete")
        import json
        self.assertIsNone(json.loads(result["findings"])[0]["start"])

    def test_locate_handles_punctuation_case_and_clamps(self):
        words = [
            {"word": "Don't", "start": 0.0, "end": 0.3},
            {"word": "GO", "start": 0.3, "end": 0.6},
            {"word": "there", "start": 0.6, "end": 1.0},
        ]
        self.assertEqual(locate("don’t go", words), {"start": 0.0, "end": 0.66})
        self.assertEqual(locate("there", words, duration=1.02), {"start": 0.54, "end": 1.02})
        self.assertIsNone(locate("somewhere else", words))
        self.assertIsNone(locate("there", []))


class MarkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_marker_routes_in_an_existing_workspace(self):
        from backend.app import build_app, Marker
        from backend.store import Problem

        with tempfile.TemporaryDirectory() as directory:
            app = build_app(directory, live=False)
            async with app.router.lifespan_context(app):
                user, _ = app.state.auth.register(
                    "Test Director", "director@example.com", "a strong test password"
                )
                request = SimpleNamespace(state=SimpleNamespace(user=user))
                routes = {
                    r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")
                }
                state = routes["/api/studio"]
                take = state(request)["takes"][0]["id"]
                mark = routes["/api/takes/{take}/markers"]
                mark(
                    request,
                    take,
                    Marker(start=0.15, end=0.6, phrase="ever", note="Hold the pause"),
                )
                with self.assertRaises(Problem):
                    mark(request, take, Marker(start=1, end=0.6, phrase="", note="Too early"))
            async with app.router.lifespan_context(app):
                request = SimpleNamespace(state=SimpleNamespace(user=user))
                markers = state(request)["markers"]
                self.assertEqual(
                    [(m["take"], m["start"], m["end"], m["note"]) for m in markers],
                    [(take, 0.15, 0.6, "Hold the pause")],
                )
                self.assertEqual(state(request)["composite_lead_in"], 0.35)
                unmark = routes["/api/takes/{take}/markers/{marker}"]
                with self.assertRaises(Problem):
                    unmark(request, "another-take", markers[0]["id"])
                unmark(request, take, markers[0]["id"])
                self.assertEqual(state(request)["markers"], [])
