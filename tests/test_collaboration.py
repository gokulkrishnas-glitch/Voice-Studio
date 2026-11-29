import json
import tempfile
import unittest
from urllib.parse import urlencode

from backend.app import build_app
from backend.auth import SESSION_COOKIE
from backend.store import Store


async def request(app, method, path, *, query=None, cookie="", csrf="", body=None):
    payload = json.dumps(body).encode() if body is not None else b""
    headers = [(b"host", b"127.0.0.1")]
    if cookie:
        headers.append((b"cookie", f"{SESSION_COOKIE}={cookie}".encode()))
    if csrf:
        headers.append((b"x-csrf-token", csrf.encode()))
    if body is not None:
        headers.append((b"content-type", b"application/json"))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path,
        "raw_path": path.encode(), "query_string": urlencode(query or {}).encode(),
        "headers": headers, "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 80), "root_path": "",
    }
    sent = False
    messages = []

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": payload, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    start = next(message for message in messages if message["type"] == "http.response.start")
    response_body = b"".join(
        message.get("body", b"") for message in messages
        if message["type"] == "http.response.body"
    )
    return start["status"], json.loads(response_body or b"{}")


class CollaborationApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_state_scope_and_roles(self):
        with tempfile.TemporaryDirectory() as directory:
            app = build_app(directory, live=False)
            async with app.router.lifespan_context(app):
                owner, _ = app.state.auth.register(
                    "Owner Person", "owner@example.com", "owner project password"
                )
                member, _ = app.state.auth.register(
                    "Viewer Person", "viewer@example.com", "viewer project password"
                )
                owner_store = Store(app.state.auth.workspace(owner))
                shared_project = owner_store.state()["projects"][0]["id"]
                private_project = owner_store.create_project("Owner Private", "film")
                private_scene = owner_store.import_scene("Secret scene", project=private_project)
                invite = app.state.auth.invite_project(
                    owner, shared_project, member["email"], "viewer"
                )
                token, csrf, _, _ = app.state.auth.create_session(member["id"], False)
                context = invite["id"]

                status, state = await request(
                    app, "GET", "/api/studio", query={"context": context}, cookie=token
                )
                self.assertEqual(status, 200)
                self.assertEqual(state["collaboration"]["role"], "viewer")
                self.assertTrue(state["collaboration"]["shared"])
                self.assertNotIn(private_scene, [scene["id"] for scene in state["scenes"]])

                status, error = await request(
                    app, "POST", "/api/scenes", query={"context": context},
                    cookie=token, csrf=csrf,
                    body={"title": "Viewer change", "project": shared_project},
                )
                self.assertEqual(status, 403)
                self.assertIn("read-only", error["detail"])

                status, _ = await request(
                    app, "GET", f"/api/scenes/{private_scene}/master-audio",
                    query={"context": context}, cookie=token,
                )
                self.assertEqual(status, 403)

                app.state.auth.update_project_access(
                    owner["id"], shared_project, context, role="editor"
                )
                status, created = await request(
                    app, "POST", "/api/scenes", query={"context": context},
                    cookie=token, csrf=csrf,
                    body={"title": "Collaborative scene", "project": shared_project},
                )
                self.assertEqual(status, 201)
                self.assertTrue(created["id"])
                self.assertIn(
                    "Collaborative scene",
                    [scene["title"] for scene in owner_store.state()["scenes"]],
                )
                status, error = await request(
                    app, "POST", "/api/sound-generations", query={"context": context},
                    cookie=token, csrf=csrf,
                    body={
                        "request_key": "f4f39c1f-2b40-4468-8d48-1feb5e0d4d94",
                        "name": "Shared effect", "kind": "foley", "category": "Custom",
                        "project": shared_project, "brief": "A door closes in a quiet room",
                    },
                )
                self.assertEqual(status, 403)
                self.assertIn("reusable libraries", error["detail"])


if __name__ == "__main__":
    unittest.main()
