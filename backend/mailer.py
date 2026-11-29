"""Branded transactional email for account events, using standard-library SMTP."""

import html
import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage


class MailDeliveryError(RuntimeError):
    """Raised when configured mail cannot be delivered."""


def configured(value: str | None) -> bool:
    return value is not None and value.strip().casefold() in {"1", "true", "yes", "on"}


def first_name(name: str) -> str:
    return html.escape((name or "there").strip().split()[0] or "there")


def shell(
    title: str, greeting: str, copy: str, cta: str | None = None, brand: str = "Voice Studio"
) -> str:
    safe_brand = html.escape(brand)
    action = (
        f'<a href="{html.escape(cta, quote=True)}" style="display:inline-block;'
        "padding:13px 20px;background:#234c3e;color:#ffffff;text-decoration:none;"
        'border-radius:7px;font-weight:700">Open Voice Studio</a>'
        if cta
        else ""
    )
    return f"""<!doctype html><html><body style="margin:0;background:#f5f5ef;color:#19392f;font-family:Arial,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" style="padding:36px 16px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:580px;background:#fffef9;border:1px solid #d6ddd2;border-radius:14px;overflow:hidden">
<tr><td style="padding:24px 34px;background:#193a31;color:#edf4e9;font-size:21px;font-weight:700">{safe_brand}</td></tr>
<tr><td style="padding:38px 34px"><p style="margin:0 0 10px;color:#66806f;font-size:11px;font-weight:700;letter-spacing:1.4px">VOICE DIRECTION WORKSPACE</p>
<h1 style="margin:0 0 17px;font-family:Georgia,serif;font-size:31px;line-height:1.15;font-weight:400">{html.escape(title)}</h1>
<p style="margin:0 0 17px;font-size:16px;line-height:1.55">Hi {greeting},</p>
<div style="font-size:15px;line-height:1.65;color:#4a6257">{copy}</div>{action}</td></tr>
<tr><td style="padding:18px 34px;background:#eef1e9;color:#65776b;font-size:12px;line-height:1.5">This message was sent by {safe_brand}. If you did not request it, you can safely ignore it.</td></tr>
</table></td></tr></table></body></html>"""


def welcome_template(
    name: str, studio_url: str, brand: str = "Voice Studio"
) -> tuple[str, str, str]:
    safe_name = first_name(name)
    return (
        f"Welcome to {brand}",
        f"Welcome to {brand}, {safe_name}",
        shell(
            "Your studio is ready.",
            safe_name,
            "Your private workspace is set up. Direct performances, compare takes, and approve the voice that feels right.",
            studio_url, brand,
        ),
    )


def password_reset_template(
    name: str, code: str, brand: str = "Voice Studio"
) -> tuple[str, str, str]:
    safe_name = first_name(name)
    code_markup = html.escape(code)
    return (
        f"Your {brand} password reset code",
        f"Your {brand} password reset code is {code}",
        shell(
            "Reset your password",
            safe_name,
            "Use this one-time code within 15 minutes:<br><br>"
            f'<span style="display:inline-block;padding:13px 18px;border:1px dashed #819887;border-radius:7px;background:#eef1e9;letter-spacing:4px;font-size:23px;font-weight:700;color:#173b30">{code_markup}</span>'
            "<br><br>Do not share this code with anyone.", brand=brand,
        ),
    )


def email_verification_template(
    name: str, code: str, brand: str = "Voice Studio"
) -> tuple[str, str, str]:
    safe_name = first_name(name)
    return (
        f"Verify your {brand} email",
        f"Your {brand} verification code is {code}",
        shell(
            "Verify your email",
            safe_name,
            "Use this one-time code within 15 minutes to verify your email:<br><br>"
            f'<strong style="letter-spacing:4px;font-size:23px">{html.escape(code)}</strong>', brand=brand,
        ),
    )


def project_invite_template(
    recipient_name: str, owner_name: str, project_name: str, role: str,
    studio_url: str, brand: str = "Voice Studio",
) -> tuple[str, str, str]:
    greeting = first_name(recipient_name) if recipient_name else "there"
    safe_owner = html.escape(owner_name)
    safe_project = html.escape(project_name)
    safe_role = html.escape(role)
    copy = (
        f"<strong>{safe_owner}</strong> invited you to collaborate on "
        f"<strong>{safe_project}</strong> as an <strong>{safe_role}</strong>. "
        "Sign in with this email address to open the shared project. If you do not "
        "have an account yet, register with this same address and the invitation will attach automatically."
    )
    return (
        f"You were invited to {project_name} in {brand}",
        f"{owner_name} invited you to {project_name} as {role}. Open {studio_url}",
        shell("A project is ready to share.", greeting, copy, studio_url, brand),
    )


@dataclass(frozen=True)
class Mailer:
    host: str
    port: int
    username: str
    password: str
    sender: str
    reply_to: str
    studio_url: str
    brand: str
    use_starttls: bool
    use_ssl: bool

    @classmethod
    def from_environment(cls):
        if not configured(os.getenv("MAIL_ENABLED")):
            return None
        required = ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "MAIL_FROM")
        absent = [name for name in required if not os.getenv(name)]
        if absent:
            raise MailDeliveryError("MAIL_ENABLED requires " + ", ".join(absent) + ".")
        return cls(
            host=os.environ["SMTP_HOST"],
            port=int(os.getenv("SMTP_PORT", "587")),
            username=os.environ["SMTP_USERNAME"],
            password=os.environ["SMTP_PASSWORD"],
            sender=os.environ["MAIL_FROM"],
            reply_to=os.getenv("MAIL_REPLY_TO") or os.environ["SMTP_USERNAME"],
            studio_url=os.getenv("MAIL_STUDIO_URL", "http://127.0.0.1:8765"),
            brand=os.getenv("MAIL_BRAND_NAME", "Voice Studio"),
            use_starttls=configured(os.getenv("SMTP_USE_STARTTLS", "1")),
            use_ssl=configured(os.getenv("SMTP_USE_SSL")),
        )

    def send(self, recipient: str, subject: str, text: str, markup: str) -> None:
        message = EmailMessage()
        message["To"] = recipient
        message["From"] = self.sender
        message["Reply-To"] = self.reply_to
        message["Subject"] = subject
        message.set_content(text)
        message.add_alternative(markup, subtype="html")
        context = ssl.create_default_context()
        try:
            if self.use_ssl:
                with smtplib.SMTP_SSL(self.host, self.port, context=context, timeout=15) as smtp:
                    smtp.login(self.username, self.password)
                    smtp.send_message(message)
            else:
                with smtplib.SMTP(self.host, self.port, timeout=15) as smtp:
                    smtp.ehlo()
                    if self.use_starttls:
                        smtp.starttls(context=context)
                        smtp.ehlo()
                    smtp.login(self.username, self.password)
                    smtp.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise MailDeliveryError("Email delivery failed. Check the SMTP settings.") from exc

    def send_welcome(self, user: dict) -> None:
        self.send(
            user["email"],
            *welcome_template(user["display_name"], self.studio_url, self.brand),
        )

    def send_password_reset(self, user: dict, code: str) -> None:
        self.send(
            user["email"],
            *password_reset_template(user["display_name"], code, self.brand),
        )

    def send_project_invite(self, recipient: str, recipient_name: str,
                            owner_name: str, project_name: str, role: str) -> None:
        self.send(
            recipient,
            *project_invite_template(
                recipient_name, owner_name, project_name, role,
                self.studio_url, self.brand,
            ),
        )
