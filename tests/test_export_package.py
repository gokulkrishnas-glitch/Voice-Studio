"""Movie package export and character voice export."""

import csv
import io
import json
import tempfile
import unittest
import zipfile

import miniaudio

from backend.characters import VoiceProfile, save_version
from backend.mixdown import SR
from backend.store import Problem, Store
from tests.test_mixdown import call


class MoviePackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        state = self.store.state()
        self.project = state["projects"][0]["id"]
        self.scenes = [s["id"] for s in state["scenes"]]

    def test_package_holds_movie_scenes_lines_and_cue_sheet(self):
        record = self.store.create_export(self.project, self.scenes, "mp3", 128, package=True)
        self.assertTrue(record["package_url"])
        path, name = self.store.export_package(record["id"])
        self.assertTrue(name.endswith(".zip"))
        z = zipfile.ZipFile(path)
        names = z.namelist()
        top = names[0].split("/")[0]
        full = [n for n in names if n.endswith("_full_movie.mp3")]
        scenes = sorted(n for n in names if "/scenes/" in n)
        lines = [n for n in names if "/dialogue/" in n]
        self.assertEqual(len(full), 1)
        self.assertEqual(len(scenes), len(record["sections"]))
        self.assertTrue(scenes[0].startswith(f"{top}/scenes/01_"))
        dialogue_cues = [c for c in record["cues"] if c["kind"] == "dialogue"]
        self.assertEqual(len(lines), len(dialogue_cues))
        # Scene files are cut from the full movie: durations add up to the sections.
        for sec, scene_file in zip(record["sections"], scenes):
            seconds = miniaudio.decode(z.read(scene_file), nchannels=1, sample_rate=SR).num_frames / SR
            self.assertAlmostEqual(seconds, sec["end"] - sec["start"], delta=0.15)
        rows = list(csv.reader(io.StringIO(z.read(f"{top}/cue_sheet.csv").decode())))
        self.assertEqual(len(rows) - 1, len(record["cues"]))
        self.assertIn("full_movie", z.read(f"{top}/README.txt").decode())

    def test_package_request_after_plain_export_builds_one(self):
        plain = self.store.create_export(self.project, self.scenes[:1], "wav")
        self.assertEqual(plain["package_url"], "")
        with self.assertRaises(Problem):
            self.store.export_package(plain["id"])
        packaged = self.store.create_export(self.project, self.scenes[:1], "wav", package=True)
        self.assertNotEqual(packaged["id"], plain["id"])
        self.assertTrue(packaged["package_url"])
        again = self.store.create_export(self.project, self.scenes[:1], "wav", package=True)
        self.assertEqual(again["id"], packaged["id"])  # reused, not re-rendered


class VoicesPackageTests(unittest.IsolatedAsyncioTestCase):
    async def test_voices_zip_and_named_downloads(self):
        from backend.app import build_app

        with tempfile.TemporaryDirectory() as directory:
            app = build_app(directory, live=False)
            async with app.router.lifespan_context(app):
                user, _ = app.state.auth.register("Voice Owner", "voices@example.com", "voice owner password")
                store = Store(app.state.auth.workspace(user))
                wolf = save_version(store, VoiceProfile(
                    name="Old Shepherd", movie="The Boy Who Cried Wolf", audition="Watch the flock.",
                    basis="Ben", vocal_pattern="Gravel baritone"))
                save_version(store, VoiceProfile(name="Old Shepherd", movie="The Boy Who Cried Wolf",
                                                 audition="Watch them close.", basis="keep",
                                                 parent=wolf["id"], based_on=wolf["id"]), None, wolf["character"])
                save_version(store, VoiceProfile(name="Narrator", audition="Once upon a time.", basis="Mara"))
                token, _, _, _ = app.state.auth.create_session(user["id"], False)

                status, headers, body = await call(app, "GET", "/api/characters/export",
                                                   query={"collection": "The Boy Who Cried Wolf"}, cookie=token)
                self.assertEqual(status, 200)
                self.assertIn(b"attachment", headers[b"content-disposition"])
                names = zipfile.ZipFile(io.BytesIO(body)).namelist()
                self.assertEqual(len([n for n in names if n.endswith("reference_voice.mp3")]), 1)  # casting version only
                profile = json.loads(zipfile.ZipFile(io.BytesIO(body)).read(
                    next(n for n in names if n.endswith("profile.json"))))
                # Collections export the casting version, which only changes when the user chooses it.
                self.assertEqual((profile["name"], profile["version"]), ("Old Shepherd", 1))

                status, _, body = await call(app, "GET", "/api/characters/export", query={"collection": "*"}, cookie=token)
                self.assertEqual(len([n for n in zipfile.ZipFile(io.BytesIO(body)).namelist() if "reference_voice" in n]), 2)

                status, _, body = await call(app, "GET", "/api/characters/export",
                                             query={"character": wolf["character"]}, cookie=token)
                folders = {n.split("/")[1] for n in zipfile.ZipFile(io.BytesIO(body)).namelist() if n.count("/") > 1}
                self.assertEqual(sorted(folders), ["01_Old_Shepherd_v1", "02_Old_Shepherd_v2"])  # every version

                status, headers, _ = await call(app, "GET", f"/api/cast/{wolf['id']}/audio",
                                                query={"download": "Old Shepherd v1"}, cookie=token)
                self.assertIn(b'filename="Old_Shepherd_v1.mp3"', headers[b"content-disposition"])
                status, _, _ = await call(app, "GET", "/api/characters/export", query={"collection": "Nope"}, cookie=token)
                self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
