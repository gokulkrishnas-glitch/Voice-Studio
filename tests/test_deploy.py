"""Behaviour that matters behind a TLS proxy / in a container."""

import json
import os
import tempfile
import unittest
from unittest import mock

from backend.app import build_app
from tests.test_mixdown import call


class DeploymentTests(unittest.IsolatedAsyncioTestCase):
    async def test_health_is_public_and_host_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            app = build_app(directory, live=False)
            async with app.router.lifespan_context(app):
                status, _, body = await call(app, "GET", "/api/health")
                self.assertEqual((status, json.loads(body)), (200, {"status": "ok"}))

    async def test_origin_must_be_same_host_or_trusted(self):
        env = {"STUDIO_ALLOWED_HOSTS": "voice.example.org,127.0.0.1"}
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(os.environ, env):
            app = build_app(directory, live=False)
            async with app.router.lifespan_context(app):
                user, _ = app.state.auth.register("Proxy User", "proxy@example.com", "proxy test password")
                token, csrf, _, _ = app.state.auth.create_session(user["id"], False)
                project = {"title": "Via proxy", "kind": "film"}

                async def post(origin):
                    return await call(app, "POST", "/api/projects", cookie=token, csrf=csrf,
                                      body={**project, "title": origin}, origin=origin)

                # Host header is 127.0.0.1 (as a proxy may forward); browser Origin is public.
                status, _, _ = await post("https://voice.example.org")
                self.assertEqual(status, 201)
                status, _, body = await post("https://evil.example.net")
                self.assertEqual(status, 403)
                self.assertIn("Cross-origin", json.loads(body)["detail"])


class SignupDomainTests(unittest.TestCase):
    def test_registration_can_be_limited_to_org_domains(self):
        from backend.auth import AuthStore
        from backend.store import Problem

        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(
            os.environ, {"STUDIO_SIGNUP_DOMAINS": "Example.org, @team.example.org"}
        ):
            auth = AuthStore(directory)
            auth.register("Org Member", "Someone@EXAMPLE.org", "a long org password")
            auth.register("Team Member", "x@team.example.org", "a long org password")
            with self.assertRaises(Problem) as denied:
                auth.register("Outsider", "someone@gmail.com", "a long org password")
            self.assertEqual(denied.exception.status, 403)
            with self.assertRaises(Problem):
                auth.register("Lookalike", "a@evil-example.org", "a long org password")


if __name__ == "__main__":
    unittest.main()
