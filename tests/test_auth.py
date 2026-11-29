import sqlite3
import tempfile
import unittest

from backend.auth import AuthStore
from backend.store import Problem, Store


class AuthTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = temporary.name
        self.auth = AuthStore(self.root)

    def test_register_login_and_server_side_session(self):
        user, recovery = self.auth.register(
            "Maya Chen", " Maya@Example.COM ", "correct horse studio"
        )
        self.assertTrue(recovery.startswith("VDS-"))
        with sqlite3.connect(self.auth.path) as db:
            row = db.execute(
                "SELECT email_norm,password_hash FROM users WHERE id=?", (user["id"],)
            ).fetchone()
        self.assertEqual(row[0], "maya@example.com")
        self.assertNotEqual(row[1], "correct horse studio")
        token, csrf, _, signed_in = self.auth.login(
            "maya@example.com", "correct horse studio", False
        )
        session = self.auth.authenticate(token)
        self.assertEqual(session["user"], signed_in)
        self.assertEqual(session["csrf"], csrf)
        self.auth.logout(token)
        self.assertIsNone(self.auth.authenticate(token))

    def test_duplicate_and_lockout(self):
        self.auth.register("Maya Chen", "maya@example.com", "correct horse studio")
        with self.assertRaises(Problem) as duplicate:
            self.auth.register("Other Maya", "MAYA@example.com", "another valid secret")
        self.assertEqual(duplicate.exception.status, 409)
        for _ in range(5):
            with self.assertRaises(Problem):
                self.auth.login("maya@example.com", "wrong", False)
        with self.assertRaises(Problem) as locked:
            self.auth.login("maya@example.com", "correct horse studio", False)
        self.assertEqual(locked.exception.status, 429)

    def test_recovery_rotates_code_and_revokes_sessions(self):
        user, recovery = self.auth.register(
            "Maya Chen", "maya@example.com", "correct horse studio"
        )
        old_token, _, _, _ = self.auth.create_session(user["id"], True)
        new_token, _, _, _, new_recovery = self.auth.recover(
            "maya@example.com", recovery, "a completely new password"
        )
        self.assertIsNone(self.auth.authenticate(old_token))
        self.assertIsNotNone(self.auth.authenticate(new_token))
        self.assertNotEqual(recovery, new_recovery)
        with self.assertRaises(Problem):
            self.auth.recover(
                "maya@example.com", recovery, "yet another good password"
            )

    def test_email_reset_code_is_one_time_and_expires_after_redemption(self):
        user, _ = self.auth.register(
            "Maya Chen", "maya@example.com", "correct horse studio"
        )
        old_token, _, _, _ = self.auth.create_session(user["id"], False)
        sent_to, code = self.auth.request_password_reset("maya@example.com")
        self.assertEqual(sent_to["id"], user["id"])
        token, _, _, _, _ = self.auth.recover_with_email_code(
            "maya@example.com", code, "another excellent password"
        )
        self.assertIsNone(self.auth.authenticate(old_token))
        self.assertIsNotNone(self.auth.authenticate(token))
        with self.assertRaises(Problem):
            self.auth.recover_with_email_code(
                "maya@example.com", code, "a third excellent password"
            )

    def test_unknown_reset_request_does_not_disclose_accounts(self):
        user, code = self.auth.request_password_reset("nobody@example.com")
        self.assertIsNone(user)
        self.assertIsNone(code)

    def test_accounts_have_isolated_studio_and_media_directories(self):
        first, _ = self.auth.register(
            "First Director", "first@example.com", "first studio password"
        )
        second, _ = self.auth.register(
            "Second Director", "second@example.com", "second studio password"
        )
        first_store = Store(self.auth.workspace(first))
        second_store = Store(self.auth.workspace(second))
        first_store.import_scene("Private scene", "Maya: Keep this private.", "Mara")
        self.assertEqual(len(first_store.state()["scenes"]), 4)
        self.assertEqual(len(second_store.state()["scenes"]), 3)
        self.assertNotEqual(first_store.path, second_store.path)

    def test_first_account_claims_existing_workspace(self):
        legacy = Store(self.root)
        legacy.import_scene("Existing work", "Theo: Preserve me.", "Theo")
        user, _ = self.auth.register(
            "Legacy Director", "legacy@example.com", "legacy studio password"
        )
        claimed = Store(self.auth.workspace(user))
        self.assertEqual(claimed.path.resolve(), legacy.path.resolve())
        self.assertIn("Existing work", [scene["title"] for scene in claimed.state()["scenes"]])

    def test_registered_collaborator_roles_and_revocation(self):
        owner, _ = self.auth.register(
            "Project Owner", "owner@example.com", "owner studio password"
        )
        member, _ = self.auth.register(
            "Project Editor", "editor@example.com", "editor studio password"
        )
        project = Store(self.auth.workspace(owner)).state()["projects"][0]["id"]
        invitation = self.auth.invite_project(
            owner, project, member["email"], "editor"
        )
        self.assertEqual(invitation["status"], "active")
        access = self.auth.collaboration_access(member, invitation["id"])
        self.assertEqual(
            (access["owner"]["id"], access["project"], access["role"]),
            (owner["id"], project, "editor"),
        )
        self.auth.update_project_access(
            owner["id"], project, invitation["id"], role="viewer"
        )
        self.assertEqual(
            self.auth.collaboration_access(member, invitation["id"])["role"], "viewer"
        )
        self.auth.update_project_access(
            owner["id"], project, invitation["id"], remove=True
        )
        with self.assertRaises(Problem):
            self.auth.collaboration_access(member, invitation["id"])

    def test_pending_invitation_attaches_on_registration(self):
        owner, _ = self.auth.register(
            "Project Owner", "owner@example.com", "owner studio password"
        )
        project = Store(self.auth.workspace(owner)).state()["projects"][0]["id"]
        invitation = self.auth.invite_project(
            owner, project, "future@example.com", "viewer"
        )
        self.assertEqual(invitation["status"], "pending")
        member, _ = self.auth.register(
            "Future Viewer", "future@example.com", "future studio password"
        )
        memberships = self.auth.memberships(member["id"])
        self.assertEqual(len(memberships), 1)
        self.assertEqual(
            (memberships[0]["project_id"], memberships[0]["role"]),
            (project, "viewer"),
        )

    def test_project_state_excludes_other_projects(self):
        owner, _ = self.auth.register(
            "Project Owner", "owner@example.com", "owner studio password"
        )
        store = Store(self.auth.workspace(owner))
        first = store.state()["projects"][0]["id"]
        second = store.create_project("Private Production", "film")
        private_scene = store.import_scene("Private scene", project=second)
        shared = store.project_state(first)
        self.assertEqual([project["id"] for project in shared["projects"]], [first])
        self.assertNotIn(private_scene, [scene["id"] for scene in shared["scenes"]])


if __name__ == "__main__":
    unittest.main()
