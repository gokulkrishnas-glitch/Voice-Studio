import unittest

from backend.mailer import (
    email_verification_template,
    password_reset_template,
    project_invite_template,
    welcome_template,
)


class MailTemplateTests(unittest.TestCase):
    def test_templates_include_dynamic_name_and_escape_markup(self):
        subject, text, markup = welcome_template("Maya <Director>", "https://studio.example")
        self.assertIn("Voice Studio", subject)
        self.assertIn("Maya", text)
        self.assertIn("Maya", markup)
        self.assertNotIn("<Director>", markup)
        self.assertIn("https://studio.example", markup)

    def test_security_templates_include_one_time_code(self):
        for template in (password_reset_template, email_verification_template):
            _, text, markup = template("Maya Chen", "483920")
            self.assertIn("483920", text)
            self.assertIn("483920", markup)

    def test_project_invite_names_project_owner_and_role(self):
        subject, text, markup = project_invite_template(
            "Ravi", "Maya", "Railway Mystery", "editor", "https://studio.example"
        )
        for value in ("Railway Mystery", "Maya", "editor"):
            self.assertIn(value, text + markup)
        self.assertIn("Railway Mystery", subject)


if __name__ == "__main__":
    unittest.main()
