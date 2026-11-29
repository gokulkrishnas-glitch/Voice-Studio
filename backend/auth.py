"""Local account, session, and recovery-code storage."""

import base64
import hashlib
import hmac
import os
import secrets
import sqlite3
import time
import unicodedata
import uuid
from contextlib import contextmanager
from pathlib import Path

from .db import open_database
from .store import Problem

SESSION_COOKIE = "voice_studio_session"
SESSION_HOURS = 12
REMEMBER_DAYS = 30
MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60
EMAIL_CODE_SECONDS = 15 * 60
MAX_CODE_ATTEMPTS = 5


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def normalize_email(email: str) -> str:
    return unicodedata.normalize("NFKC", email).strip().casefold()


def validate_email(email: str) -> str:
    normalized = normalize_email(email)
    local, separator, domain = normalized.rpartition("@")
    if (
        not separator
        or not local
        or "." not in domain
        or len(normalized) > 254
        or any(character.isspace() for character in normalized)
    ):
        raise Problem(422, "Enter a valid email address.")
    return normalized


def validate_password(password: str) -> None:
    if len(password) < 12 or len(password) > 256:
        raise Problem(422, "Use a password between 12 and 256 characters.")
    if password.casefold() in {
        "passwordpassword",
        "123456789012",
        "qwertyuiopasdf",
        "letmeinletmein",
    }:
        raise Problem(422, "Choose a less common password.")


def hash_secret(secret: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(
        secret.encode(), salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024
    )
    return _encode(salt), _encode(digest)


def verify_secret(secret: str, salt: str, expected: str) -> bool:
    try:
        _, actual = hash_secret(secret, _decode(salt))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def session_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AuthStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "users").mkdir(exist_ok=True)
        self.path = self.root / "auth.sqlite3"
        self.db = open_database(self.root, "auth.sqlite3", tenant=False)
        if self.db.dialect != "sqlite":
            return  # PostgreSQL schema comes from backend/migrations/.
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS users(
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL,
                    email_norm TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    password_salt TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    recovery_salt TEXT NOT NULL,
                    recovery_hash TEXT NOT NULL,
                    workspace TEXT NOT NULL UNIQUE,
                    failures INTEGER NOT NULL DEFAULT 0,
                    lock_until INTEGER NOT NULL DEFAULT 0,
                    created INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions(
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    csrf TEXT NOT NULL,
                    created INTEGER NOT NULL,
                    last_seen INTEGER NOT NULL,
                    expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS email_codes(
                    email_norm TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    code_salt TEXT NOT NULL,
                    code_hash TEXT NOT NULL,
                    expires INTEGER NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    requested INTEGER NOT NULL,
                    PRIMARY KEY(email_norm, purpose)
                );
                CREATE TABLE IF NOT EXISTS project_memberships(
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    project_id TEXT NOT NULL,
                    member_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK(role IN ('editor','viewer')),
                    created INTEGER NOT NULL,
                    UNIQUE(owner_id,project_id,member_id)
                );
                CREATE TABLE IF NOT EXISTS project_invitations(
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    project_id TEXT NOT NULL,
                    email TEXT NOT NULL,
                    email_norm TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('editor','viewer')),
                    created INTEGER NOT NULL,
                    expires INTEGER NOT NULL,
                    UNIQUE(owner_id,project_id,email_norm)
                );
                """
            )

    def _legacy_workspace_exists(self) -> bool:
        """Is there a pre-accounts project at the data root for the first user?"""
        if self.db.dialect == "sqlite":
            return (self.root / "studio.sqlite3").exists()
        legacy = open_database(self.root, "studio.sqlite3", tenant=True)
        with legacy.connection() as db:
            return db.execute("SELECT 1 FROM scenes LIMIT 1").fetchone() is not None

    @contextmanager
    def connection(self, write: bool = False):
        with self.db.connection(write) as db:
            yield db

    def register(self, display_name: str, email: str, password: str):
        name = " ".join(display_name.split())
        if not 2 <= len(name) <= 80:
            raise Problem(422, "Enter a name between 2 and 80 characters.")
        normalized = validate_email(email)
        allowed = signup_domains()
        if allowed and normalized.rsplit("@", 1)[-1] not in allowed:
            raise Problem(403, "Registration is limited to approved email domains.")
        validate_password(password)
        password_salt, password_hash = hash_secret(password)
        recovery_code = "VDS-" + secrets.token_urlsafe(24)
        recovery_salt, recovery_hash = hash_secret(recovery_code)
        user_id = uuid.uuid4().hex
        now = int(time.time())
        with self.connection(True) as db:
            if db.execute(
                "SELECT 1 FROM users WHERE email_norm=?", (normalized,)
            ).fetchone():
                raise Problem(409, "An account already uses this email address.")
            first_user = db.execute("SELECT count(*) FROM users").fetchone()[0] == 0
            has_legacy = self._legacy_workspace_exists()
            workspace = "." if first_user and has_legacy else f"users/{user_id}"
            db.execute(
                """INSERT INTO users(id,email,email_norm,display_name,password_salt,
                password_hash,recovery_salt,recovery_hash,workspace,created)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    user_id,
                    email.strip(),
                    normalized,
                    name,
                    password_salt,
                    password_hash,
                    recovery_salt,
                    recovery_hash,
                    workspace,
                    now,
                ),
            )
            invitations = db.execute(
                "SELECT * FROM project_invitations WHERE email_norm=? AND expires>?",
                (normalized, now),
            ).fetchall()
            for invitation in invitations:
                db.execute(
                    """INSERT INTO project_memberships(id,owner_id,project_id,member_id,role,created)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(owner_id,project_id,member_id)
                    DO UPDATE SET role=excluded.role""",
                    (
                        uuid.uuid4().hex, invitation["owner_id"], invitation["project_id"],
                        user_id, invitation["role"], now,
                    ),
                )
            db.execute("DELETE FROM project_invitations WHERE email_norm=?", (normalized,))
        return self.user(user_id), recovery_code

    def login(self, email: str, password: str, remember: bool):
        normalized = normalize_email(email)
        now = int(time.time())
        failure = None
        with self.connection(True) as db:
            row = db.execute(
                "SELECT * FROM users WHERE email_norm=?", (normalized,)
            ).fetchone()
            if row and row["lock_until"] > now:
                failure = Problem(429, "Too many sign-in attempts. Try again in 15 minutes.")
            if row and not failure:
                valid = verify_secret(
                    password, row["password_salt"], row["password_hash"]
                )
            else:
                # Keep an unknown email close to the same cost as a known account.
                verify_secret(password, _encode(bytes(16)), _encode(bytes(32)))
                valid = False
            if not valid and not failure:
                if row:
                    failures = row["failures"] + 1
                    lock_until = now + LOCK_SECONDS if failures >= MAX_FAILURES else 0
                    db.execute(
                        "UPDATE users SET failures=?,lock_until=? WHERE id=?",
                        (0 if lock_until else failures, lock_until, row["id"]),
                    )
                failure = Problem(401, "The email or password is incorrect.")
            if valid:
                db.execute(
                    "UPDATE users SET failures=0,lock_until=0 WHERE id=?", (row["id"],)
                )
        if failure:
            raise failure
        return self.create_session(row["id"], remember)

    def create_session(self, user_id: str, remember: bool):
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        now = int(time.time())
        seconds = REMEMBER_DAYS * 86400 if remember else SESSION_HOURS * 3600
        with self.connection(True) as db:
            db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            db.execute(
                "INSERT INTO sessions(token_hash,user_id,csrf,created,last_seen,expires) VALUES(?,?,?,?,?,?)",
                (session_hash(token), user_id, csrf, now, now, now + seconds),
            )
        return token, csrf, seconds, self.user(user_id)

    def authenticate(self, token: str | None):
        if not token:
            return None
        now = int(time.time())
        with self.connection(True) as db:
            row = db.execute(
                """SELECT s.csrf,s.expires,s.last_seen,u.* FROM sessions s JOIN users u
                ON u.id=s.user_id WHERE s.token_hash=?""",
                (session_hash(token),),
            ).fetchone()
            if not row or row["expires"] <= now:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (session_hash(token),))
                return None
            if now - row["last_seen"] > 300:
                db.execute(
                    "UPDATE sessions SET last_seen=? WHERE token_hash=?",
                    (now, session_hash(token)),
                )
        return {"user": self.public_user(row), "csrf": row["csrf"]}

    def logout(self, token: str | None):
        if token:
            with self.connection(True) as db:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (session_hash(token),))

    def recover(self, email: str, recovery_code: str, new_password: str):
        normalized = normalize_email(email)
        validate_password(new_password)
        now = int(time.time())
        with self.connection(True) as db:
            row = db.execute(
                "SELECT * FROM users WHERE email_norm=?", (normalized,)
            ).fetchone()
            if not row or not verify_secret(
                recovery_code.strip(), row["recovery_salt"], row["recovery_hash"]
            ):
                raise Problem(401, "The email or recovery code is incorrect.")
            password_salt, password_hash = hash_secret(new_password)
            new_code = "VDS-" + secrets.token_urlsafe(24)
            recovery_salt, recovery_hash = hash_secret(new_code)
            db.execute(
                """UPDATE users SET password_salt=?,password_hash=?,recovery_salt=?,
                recovery_hash=?,failures=0,lock_until=0 WHERE id=?""",
                (
                    password_salt,
                    password_hash,
                    recovery_salt,
                    recovery_hash,
                    row["id"],
                ),
            )
            db.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
        token, csrf, seconds, user = self.create_session(row["id"], False)
        return token, csrf, seconds, user, new_code

    def request_password_reset(self, email: str):
        """Create a short-lived email code without revealing account existence."""
        normalized = normalize_email(email)
        now = int(time.time())
        with self.connection(True) as db:
            row = db.execute(
                "SELECT * FROM users WHERE email_norm=?", (normalized,)
            ).fetchone()
            if not row:
                return None, None
            code = f"{secrets.randbelow(1_000_000):06d}"
            salt, digest = hash_secret(code)
            db.execute(
                """INSERT INTO email_codes(email_norm,purpose,code_salt,code_hash,expires,attempts,requested)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(email_norm,purpose) DO UPDATE SET
                code_salt=excluded.code_salt, code_hash=excluded.code_hash,
                expires=excluded.expires, attempts=0, requested=excluded.requested""",
                (normalized, "password_reset", salt, digest, now + EMAIL_CODE_SECONDS, 0, now),
            )
        return self.public_user(row), code

    def recover_with_email_code(self, email: str, code: str, new_password: str):
        normalized = normalize_email(email)
        validate_password(new_password)
        now = int(time.time())
        with self.connection(True) as db:
            user = db.execute(
                "SELECT * FROM users WHERE email_norm=?", (normalized,)
            ).fetchone()
            challenge = db.execute(
                "SELECT * FROM email_codes WHERE email_norm=? AND purpose=?",
                (normalized, "password_reset"),
            ).fetchone()
            valid = bool(
                user
                and challenge
                and challenge["expires"] > now
                and challenge["attempts"] < MAX_CODE_ATTEMPTS
                and verify_secret(code.strip(), challenge["code_salt"], challenge["code_hash"])
            )
            if not valid:
                if challenge:
                    attempts = challenge["attempts"] + 1
                    if attempts >= MAX_CODE_ATTEMPTS or challenge["expires"] <= now:
                        db.execute(
                            "DELETE FROM email_codes WHERE email_norm=? AND purpose=?",
                            (normalized, "password_reset"),
                        )
                    else:
                        db.execute(
                            "UPDATE email_codes SET attempts=? WHERE email_norm=? AND purpose=?",
                            (attempts, normalized, "password_reset"),
                        )
                raise Problem(401, "The reset code is invalid or has expired.")
            password_salt, password_hash = hash_secret(new_password)
            new_code = "VDS-" + secrets.token_urlsafe(24)
            recovery_salt, recovery_hash = hash_secret(new_code)
            db.execute(
                """UPDATE users SET password_salt=?,password_hash=?,recovery_salt=?,
                recovery_hash=?,failures=0,lock_until=0 WHERE id=?""",
                (password_salt, password_hash, recovery_salt, recovery_hash, user["id"]),
            )
            db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
            db.execute(
                "DELETE FROM email_codes WHERE email_norm=? AND purpose=?",
                (normalized, "password_reset"),
            )
        token, csrf, seconds, safe_user = self.create_session(user["id"], False)
        return token, csrf, seconds, safe_user, new_code

    def user(self, user_id: str):
        with self.connection() as db:
            row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            raise Problem(404, "Account not found.")
        return self.public_user(row)

    def public_user(self, row):
        return {
            "id": row["id"],
            "email": row["email"],
            "display_name": row["display_name"],
        }

    def workspace(self, user: dict) -> Path:
        workspace = user.get("workspace")
        if not workspace:
            with self.connection() as db:
                row = db.execute(
                    "SELECT workspace FROM users WHERE id=?", (user["id"],)
                ).fetchone()
            if not row:
                raise Problem(404, "Account not found.")
            workspace = row["workspace"]
        candidate = (self.root / workspace).resolve()
        root = self.root.resolve()
        if candidate != root and root not in candidate.parents:
            raise Problem(500, "Invalid account workspace.")
        return candidate

    def users(self):
        with self.connection() as db:
            return [self.public_user(row) for row in db.execute("SELECT * FROM users")]

    def collaboration_access(self, user: dict, context: str | None):
        """Resolve an opaque membership context to its owning workspace."""
        if not context:
            return {
                "owner": user, "project": None, "role": "owner",
                "context": "", "shared": False,
            }
        with self.connection() as db:
            row = db.execute(
                """SELECT m.*,u.email,u.display_name,u.workspace
                FROM project_memberships m JOIN users u ON u.id=m.owner_id
                WHERE m.id=? AND m.member_id=?""",
                (context, user["id"]),
            ).fetchone()
        if not row:
            raise Problem(403, "This project share is unavailable or has been removed.")
        owner = {
            "id": row["owner_id"], "email": row["email"],
            "display_name": row["display_name"], "workspace": row["workspace"],
        }
        return {
            "owner": owner, "project": row["project_id"], "role": row["role"],
            "context": row["id"], "shared": True,
        }

    def memberships(self, member_id: str):
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                """SELECT m.*,u.display_name AS owner_name,u.email AS owner_email
                FROM project_memberships m JOIN users u ON u.id=m.owner_id
                WHERE m.member_id=? ORDER BY m.created""",
                (member_id,),
            )]

    def invite_project(self, owner: dict, project_id: str, email: str, role: str):
        normalized = validate_email(email)
        role = role.strip().lower()
        if role not in {"editor", "viewer"}:
            raise Problem(422, "Choose editor or viewer access.")
        if normalized == normalize_email(owner["email"]):
            raise Problem(422, "The project owner already has full access.")
        now = int(time.time())
        with self.connection(True) as db:
            recipient = db.execute(
                "SELECT * FROM users WHERE email_norm=?", (normalized,)
            ).fetchone()
            if recipient:
                membership = db.execute(
                    """SELECT id FROM project_memberships
                    WHERE owner_id=? AND project_id=? AND member_id=?""",
                    (owner["id"], project_id, recipient["id"]),
                ).fetchone()
                membership_id = membership["id"] if membership else uuid.uuid4().hex
                db.execute(
                    """INSERT INTO project_memberships(id,owner_id,project_id,member_id,role,created)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(owner_id,project_id,member_id)
                    DO UPDATE SET role=excluded.role""",
                    (membership_id, owner["id"], project_id, recipient["id"], role, now),
                )
                db.execute(
                    "DELETE FROM project_invitations WHERE owner_id=? AND project_id=? AND email_norm=?",
                    (owner["id"], project_id, normalized),
                )
                return {
                    "id": membership_id, "email": recipient["email"],
                    "display_name": recipient["display_name"], "role": role,
                    "status": "active",
                }
            invitation = db.execute(
                """SELECT id FROM project_invitations
                WHERE owner_id=? AND project_id=? AND email_norm=?""",
                (owner["id"], project_id, normalized),
            ).fetchone()
            invitation_id = invitation["id"] if invitation else uuid.uuid4().hex
            db.execute(
                """INSERT INTO project_invitations(
                    id,owner_id,project_id,email,email_norm,role,created,expires
                ) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(owner_id,project_id,email_norm)
                DO UPDATE SET email=excluded.email,role=excluded.role,created=excluded.created,
                expires=excluded.expires""",
                (invitation_id, owner["id"], project_id, email.strip(), normalized,
                 role, now, now + 7 * 86400),
            )
            return {
                "id": invitation_id, "email": email.strip(), "display_name": "",
                "role": role, "status": "pending",
            }

    def project_collaborators(self, owner_id: str, project_id: str):
        now = int(time.time())
        with self.connection(True) as db:
            db.execute("DELETE FROM project_invitations WHERE expires<=?", (now,))
            active = [dict(row) for row in db.execute(
                """SELECT m.id,u.email,u.display_name,m.role,'active' AS status
                FROM project_memberships m JOIN users u ON u.id=m.member_id
                WHERE m.owner_id=? AND m.project_id=? ORDER BY m.created""",
                (owner_id, project_id),
            )]
            pending = [dict(row) for row in db.execute(
                """SELECT id,email,'' AS display_name,role,'pending' AS status
                FROM project_invitations WHERE owner_id=? AND project_id=? ORDER BY created""",
                (owner_id, project_id),
            )]
        return active + pending

    def update_project_access(self, owner_id: str, project_id: str, access_id: str,
                              role: str | None = None, remove: bool = False):
        if role is not None and role not in {"editor", "viewer"}:
            raise Problem(422, "Choose editor or viewer access.")
        with self.connection(True) as db:
            if remove:
                changed = db.execute(
                    "DELETE FROM project_memberships WHERE id=? AND owner_id=? AND project_id=?",
                    (access_id, owner_id, project_id),
                ).rowcount
                changed += db.execute(
                    "DELETE FROM project_invitations WHERE id=? AND owner_id=? AND project_id=?",
                    (access_id, owner_id, project_id),
                ).rowcount
            else:
                changed = db.execute(
                    """UPDATE project_memberships SET role=?
                    WHERE id=? AND owner_id=? AND project_id=?""",
                    (role, access_id, owner_id, project_id),
                ).rowcount
                changed += db.execute(
                    """UPDATE project_invitations SET role=?
                    WHERE id=? AND owner_id=? AND project_id=?""",
                    (role, access_id, owner_id, project_id),
                ).rowcount
            if not changed:
                raise Problem(404, "Collaborator or invitation not found.")


def signup_domains() -> set[str]:
    """Email domains allowed to register; empty means anyone (local default)."""
    raw = os.getenv("STUDIO_SIGNUP_DOMAINS", "")
    return {d.strip().lstrip("@").casefold() for d in raw.split(",") if d.strip()}


def cookie_secure() -> bool:
    return os.getenv("STUDIO_SECURE_COOKIE") == "1"
