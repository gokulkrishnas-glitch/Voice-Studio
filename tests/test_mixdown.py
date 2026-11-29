"""Scene masters, multi-scene exports, cache invalidation and export access."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode

import miniaudio
import numpy as np

from backend.app import build_app
from backend.auth import SESSION_COOKIE
from backend.mixdown import (
    SR,
    Decoder,
    MixOptions,
    encode_mp3,
    encode_wav,
    render_program,
    render_scene,
)
from backend.store import Problem, Store


def tone(path, seconds, amp=0.5, freq=220.0):
    t = np.arange(int(seconds * SR)) / SR
    Path(path).write_bytes(encode_wav((amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)))
    return str(path)


def rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


class EngineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        self.a = tone(d / "a.wav", 1.0, 0.5, 220)
        self.b = tone(d / "b.wav", 0.5, 0.5, 330)
        self.bed = tone(d / "bed.wav", 0.3, 0.4, 55)
        self.sfx = tone(d / "sfx.wav", 0.2, 0.5, 880)
        self.plan = {
            "scene": "S01", "title": "One",
            "ambience": {"path": self.bed, "volume": 0.5},
            "items": [
                {"line": "L1", "kind": "dialogue", "path": self.a, "take": "t1",
                 "foley": [{"path": self.sfx, "position": "end", "offset": 0.1, "volume": 1.0}]},
                {"line": "L2", "kind": "music", "path": self.b, "take": "t2", "foley": []},
            ],
        }

    def test_timeline_positions_and_length(self):
        opts = MixOptions(lead_in=0.5, line_gap=0.25, lead_out=0.5)
        out, cues = render_scene(self.plan, opts, Decoder())
        self.assertEqual([(c["line"], c["start"], c["end"]) for c in cues],
                         [("L1", 0.5, 1.5), ("L2", 1.75, 2.25)])
        self.assertEqual(len(out), int(2.75 * SR))

    def test_ambience_ducks_under_dialogue_only(self):
        opts = MixOptions(lead_in=0.5, line_gap=0.25, lead_out=0.5, foley=False)
        dialogue_off = dict(self.plan, items=[
            dict(self.plan["items"][0], path=tone(Path(self.a).with_name("silent.wav"), 1.0, 0.0))
        ])
        out, _ = render_scene(dialogue_off, opts, Decoder())
        lead = rms(out[: int(0.45 * SR)])
        under = rms(out[int(0.7 * SR): int(1.3 * SR)])
        self.assertAlmostEqual(under / lead, 0.60, delta=0.03)

    def test_options_remove_beds_foley_and_music(self):
        opts = MixOptions(lead_in=0.5, line_gap=0.25, lead_out=0.5,
                          ambience=False, foley=False, music=False)
        out, cues = render_scene(self.plan, opts, Decoder())
        self.assertEqual([c["line"] for c in cues], ["L1"])
        self.assertEqual(rms(out[: int(0.49 * SR)]), 0.0)  # no bed in lead-in
        self.assertEqual(rms(out[int(1.55 * SR):]), 0.0)  # no foley after the line

    def test_program_joins_scenes_with_gap_and_offsets_cues(self):
        opts = MixOptions(lead_in=0.5, line_gap=0.25, lead_out=0.5, scene_gap=2.0,
                          ambience=False, foley=False)
        second = dict(self.plan, scene="S02", title="Two")
        out, cues, sections = render_program([self.plan, second], opts)
        self.assertEqual([(s["scene"], s["start"]) for s in sections], [("S01", 0.0), ("S02", 4.75)])
        self.assertEqual(cues[2]["start"], 4.75 + 0.5)
        self.assertEqual(len(out), int((2.75 * 2 + 2.0) * SR))
        self.assertEqual(rms(out[int(2.8 * SR): int(4.7 * SR)]), 0.0)  # silent gap
        self.assertLessEqual(float(np.max(np.abs(out))), 0.8913)  # -1 dBFS normalize

    def test_mp3_encoding_decodes_back(self):
        out, _ = render_scene(self.plan, MixOptions(), Decoder())
        data = encode_mp3(out, 192)
        decoded = miniaudio.decode(data, nchannels=1, sample_rate=SR)
        self.assertAlmostEqual(decoded.num_frames / SR, len(out) / SR, delta=0.1)

    def test_every_offered_mp3_bitrate_is_honoured(self):
        rng = np.random.default_rng(1)
        noise = (0.2 * rng.standard_normal(SR * 20)).astype(np.float32)
        for kbps in (128, 192, 256, 320):
            data = encode_mp3(noise, kbps)
            info = miniaudio.mp3_get_info(data)
            self.assertEqual(info.sample_rate, 48000)
            self.assertAlmostEqual(len(data) * 8 / info.duration / 1000, kbps, delta=kbps * 0.03)


class StoreExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        state = self.store.state()
        self.project = state["projects"][0]["id"]
        self.scenes = [s["id"] for s in state["scenes"]]
        self.lines = state["lines"]

    def test_scene_master_uses_raw_takes_not_composites(self):
        plan = self.store.scene_plan(self.scenes[0])
        self.assertTrue(plan["items"])
        for item in plan["items"]:
            self.assertNotIn("composite_", Path(item["path"]).name)
            self.assertEqual(item["source"], "latest")
        self.assertEqual(plan["ambience"]["volume"], 0.25)  # one bed, from the scene

    def test_scene_master_cache_follows_edits(self):
        first, _ = self.store.render_scene_master(self.scenes[0])
        self.assertEqual(self.store.scene_master_media(self.scenes[0]).name, first)
        line = next(l for l in self.lines if l["scene"] == self.scenes[0])
        self.store.direct(line["id"], line["revision"], line["note"], line["voice"], line["emotion"],
                          foley=[{"id": "c1", "sfx": "door_slam", "label": "Door",
                                  "position": "start", "offset": 0.0, "volume": 0.8}])
        second = self.store.scene_master_media(self.scenes[0]).name
        self.assertNotEqual(first, second)
        media = {p.name for p in (self.store.root / "media").glob(f"scene_{self.scenes[0]}_master*")}
        self.assertEqual(media, {second})  # stale masters pruned
        mp3 = self.store.scene_master_media(self.scenes[0], "mp3")
        self.assertEqual(mp3.suffix, ".mp3")

    def test_line_composite_cache_follows_foley_changes(self):
        line = self.lines[0]
        take = line["id"] + "-sample"
        first = self.store.composite_media(take).name
        self.assertEqual(self.store.composite_media(take).name, first)
        self.store.direct(line["id"], line["revision"], line["note"], line["voice"], line["emotion"],
                          foley=[{"id": "c1", "sfx": "thunder", "label": "Thunder",
                                  "position": "middle", "offset": 0.2, "volume": 0.8}])
        self.assertNotEqual(self.store.composite_media(take).name, first)

    def test_multi_scene_export_record_dedupe_and_delete(self):
        record = self.store.create_export(self.project, self.scenes, "mp3", 192)
        self.assertEqual(record["scenes"], self.scenes)
        self.assertEqual([s["scene"] for s in record["sections"]], self.scenes)
        self.assertEqual(len(record["cues"]), len(self.lines))
        starts = [c["start"] for c in record["cues"]]
        self.assertEqual(starts, sorted(starts))
        self.assertGreater(record["duration"], record["sections"][-1]["start"])
        path, media, name = self.store.export_file(record["id"])
        self.assertEqual((media, name.endswith(".mp3")), ("audio/mpeg", True))
        decoded = miniaudio.decode(path.read_bytes(), nchannels=1, sample_rate=SR)
        self.assertAlmostEqual(decoded.num_frames / SR, record["duration"], delta=0.15)
        again = self.store.create_export(self.project, self.scenes, "mp3", 192)
        self.assertEqual(again["id"], record["id"])
        wav = self.store.create_export(self.project, self.scenes[:1], "wav")
        self.assertNotEqual(wav["id"], record["id"])
        self.assertEqual(len(self.store.state()["exports"]), 2)
        self.store.delete_export(record["id"])
        self.assertFalse(path.exists())
        with self.assertRaises(Problem):
            self.store.export_file(record["id"])

    def test_approved_only_skips_unapproved_lines(self):
        line = next(l for l in self.lines if l["scene"] == self.scenes[0])
        self.store.approve(line["id"], line["revision"], line["id"] + "-sample", None)
        record = self.store.create_export(self.project, self.scenes[:1], approved_only=True)
        self.assertEqual([c["line"] for c in record["cues"]], [line["id"]])
        self.assertEqual(record["cues"][0]["source"], "approved")
        self.assertTrue(all(s["reason"] == "not approved" for s in record["skipped"]))

    def test_export_rejects_foreign_or_empty_scenes(self):
        other = self.store.create_project("Other film")
        foreign = self.store.import_scene("Elsewhere", project=other)
        with self.assertRaises(Problem):
            self.store.create_export(self.project, [self.scenes[0], foreign])
        with self.assertRaises(Problem):
            self.store.create_export(other, [foreign])  # no recordings yet
        with self.assertRaises(Problem):
            self.store.create_export(self.project, [self.scenes[0], self.scenes[0]])


async def call(app, method, path, *, query=None, cookie="", csrf="", body=None, origin=""):
    payload = json.dumps(body).encode() if body is not None else b""
    headers = [(b"host", b"127.0.0.1")]
    if cookie:
        headers.append((b"cookie", f"{SESSION_COOKIE}={cookie}".encode()))
    if csrf:
        headers.append((b"x-csrf-token", csrf.encode()))
    if body is not None:
        headers.append((b"content-type", b"application/json"))
    if origin:
        headers.append((b"origin", origin.encode()))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": urlencode(query or {}).encode(), "headers": headers,
        "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 80), "root_path": "",
    }
    messages, sent = [], False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": payload, "more_body": False}
        # A real client stays connected until the response is complete;
        # replying "disconnect" here would make FileResponse stop streaming.
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return start["status"], dict(start["headers"]), body


class ExportApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_export_routes_and_collaborator_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            app = build_app(directory, live=False)
            async with app.router.lifespan_context(app):
                auth = app.state.auth
                owner, _ = auth.register("Owner Person", "owner@example.com", "owner project password")
                member, _ = auth.register("Viewer Person", "viewer@example.com", "viewer project password")
                store = Store(auth.workspace(owner))
                shared = store.state()["projects"][0]["id"]
                scenes = [s["id"] for s in store.state()["scenes"]]
                private = store.create_project("Owner Private", "film")
                token, csrf, _, _ = auth.create_session(owner["id"], False)

                status, _, body = await call(
                    app, "POST", "/api/exports", cookie=token, csrf=csrf,
                    body={"project": shared, "scenes": scenes[:2], "format": "wav",
                          "options": {"scene_gap": 1.0, "ambience": False}},
                )
                self.assertEqual(status, 201)
                record = json.loads(body)
                self.assertFalse(record["options"]["ambience"])
                status, headers, audio = await call(
                    app, "GET", record["audio_url"], query={"download": 1}, cookie=token)
                self.assertEqual(status, 200)
                self.assertTrue(audio.startswith(b"RIFF"))
                self.assertIn(b"attachment", headers[b"content-disposition"])

                status, _, _ = await call(
                    app, "POST", "/api/exports", cookie=token, csrf=csrf,
                    body={"project": shared, "scenes": scenes, "format": "flac"})
                self.assertEqual(status, 422)

                invite = auth.invite_project(owner, shared, member["email"], "viewer")
                m_token, m_csrf, _, _ = auth.create_session(member["id"], False)
                ctx = {"context": invite["id"]}
                status, _, audio = await call(app, "GET", record["audio_url"], query=ctx, cookie=m_token)
                self.assertEqual(status, 200)
                status, _, _ = await call(app, "DELETE", f"/api/exports/{record['id']}",
                                          query=ctx, cookie=m_token, csrf=m_csrf)
                self.assertEqual(status, 403)  # viewers are read-only

                private_scene = store.import_scene("Secret", project=private)
                status, _, _ = await call(
                    app, "POST", "/api/exports", query=ctx, cookie=m_token, csrf=m_csrf,
                    body={"project": private, "scenes": [private_scene]})
                self.assertEqual(status, 403)
                auth.update_project_access(owner["id"], shared, invite["id"], role="editor")
                status, _, _ = await call(
                    app, "POST", "/api/exports", query=ctx, cookie=m_token, csrf=m_csrf,
                    body={"project": private, "scenes": [private_scene]})
                self.assertEqual(status, 403)  # editors stay inside the shared project
                status, _, body = await call(app, "GET", "/api/studio", query=ctx, cookie=m_token)
                self.assertEqual([e["id"] for e in json.loads(body)["exports"]], [record["id"]])


if __name__ == "__main__":
    unittest.main()
