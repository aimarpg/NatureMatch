"""Visitor accounts in SQLite: sign-up, log-in tokens and links from NFC visits to accounts.

Decision of 10 December 2026 (docs/accounts.md): accounts move from the browser/phone to the
API so that voluntary NFC check-ins can be counted per distinct person. The app links the
random session of each visit to the logged-in account. Only aggregate counts are public;
nobody but the account holder can list their own visits. Deleting an account deletes its
links, so its visits become anonymous again.

Passwords are hashed with PBKDF2-HMAC-SHA256 and a random salt per account. Log-in returns a
random bearer token; only its SHA-256 is stored. Use HTTPS (Tailscale Serve) beyond the
isolated test network, because the password travels in the request body.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
MAX_NAME = 60
MIN_PASSWORD = 8
MAX_PASSWORD = 256
TOKEN_DAYS = 30
SESSION_HEX = re.compile(r"^[0-9a-f]{16}$")      # 8 random bytes made by the app per visit

# Same messages as the web (auth.js) and the app (AccountRules).
NAME_REQUIRED = "Enter your name."
NAME_TOO_LONG = "Use 60 characters or fewer."
BAD_EMAIL = "Enter a valid email address."
SHORT_PASSWORD = "Use at least 8 characters."
LONG_PASSWORD = "Use 256 characters or fewer."
EMAIL_TAKEN = "There is already an account with this email. Log in instead."
WRONG_LOGIN = "Email or password is incorrect."

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    iterations INTEGER NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS visit_links (
    session TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    linked TEXT NOT NULL
);
"""


class FieldErrors(Exception):
    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(errors.values()))
        self.errors = errors


class EmailTaken(Exception):
    pass


class WrongLogin(Exception):
    pass


class SessionTaken(Exception):
    """The visit session is already linked to another account."""


@dataclass(frozen=True)
class User:
    id: str
    email: str
    name: str


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate(name: str | None, email: str, password: str) -> dict[str, str]:
    errors: dict[str, str] = {}
    if name is not None:
        if not name.strip():
            errors["name"] = NAME_REQUIRED
        elif len(name.strip()) > MAX_NAME:
            errors["name"] = NAME_TOO_LONG
    if not EMAIL.match(normalize_email(email)):
        errors["email"] = BAD_EMAIL
    if len(password) < MIN_PASSWORD:
        errors["password"] = SHORT_PASSWORD
    elif len(password) > MAX_PASSWORD:
        errors["password"] = LONG_PASSWORD
    return errors


def hash_password(password: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations).hex()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AccountStore:
    """Thread-safe SQLite store. path=None keeps everything in memory (tests, local runs)."""

    def __init__(self, path: str | Path | None = None, *, iterations: int = 600_000):
        self.iterations = iterations
        if path is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(":memory:" if path is None else str(path),
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.executescript(SCHEMA)
        # Spend the same time on unknown emails as on wrong passwords.
        self._dummy_salt = secrets.token_bytes(16)

    def close(self) -> None:
        self._db.close()

    def check(self) -> None:
        with self._lock:
            self._db.execute("SELECT 1").fetchone()

    # ---------- accounts ----------

    def register(self, name: str, email: str, password: str) -> tuple[User, str]:
        errors = validate(name, email, password)
        if errors:
            raise FieldErrors(errors)
        email = normalize_email(email)
        salt = secrets.token_bytes(16)
        digest = hash_password(password, salt, self.iterations)
        user = User(id=secrets.token_hex(16), email=email, name=name.strip())
        try:
            with self._lock, self._db:
                self._db.execute(
                    "INSERT INTO users (id, email, name, salt, password_hash, iterations, created)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (user.id, email, user.name, salt.hex(), digest, self.iterations, _now()),
                )
        except sqlite3.IntegrityError as exc:
            raise EmailTaken(EMAIL_TAKEN) from exc
        return user, self._new_token(user.id)

    def login(self, email: str, password: str) -> tuple[User, str]:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM users WHERE email = ?", (normalize_email(email),)
            ).fetchone()
        if row is None:
            hash_password(password, self._dummy_salt, self.iterations)
            raise WrongLogin(WRONG_LOGIN)
        digest = hash_password(password, bytes.fromhex(row["salt"]), row["iterations"])
        if not hmac.compare_digest(digest, row["password_hash"]):
            raise WrongLogin(WRONG_LOGIN)
        return User(row["id"], row["email"], row["name"]), self._new_token(row["id"])

    def _new_token(self, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        expires = (datetime.now(UTC) + timedelta(days=TOKEN_DAYS)).isoformat()
        with self._lock, self._db:
            self._db.execute("DELETE FROM tokens WHERE expires < ?", (_now(),))
            self._db.execute("INSERT INTO tokens (token_hash, user_id, expires) VALUES (?, ?, ?)",
                             (token_hash(token), user_id, expires))
        return token

    def user_for_token(self, token: str) -> User | None:
        with self._lock:
            row = self._db.execute(
                "SELECT users.id, users.email, users.name FROM tokens"
                " JOIN users ON users.id = tokens.user_id"
                " WHERE tokens.token_hash = ? AND tokens.expires > ?",
                (token_hash(token), _now()),
            ).fetchone()
        return None if row is None else User(row["id"], row["email"], row["name"])

    def logout(self, token: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM tokens WHERE token_hash = ?", (token_hash(token),))

    def delete(self, user_id: str) -> None:
        """Deletes the account, its tokens and its visit links (the visits stay anonymous)."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM users WHERE id = ?", (user_id,))

    # ---------- NFC visit links ----------

    def link_visit(self, user_id: str, session: str) -> bool:
        """Links a visit session to the account. Returns False if it was already linked to
        this account; raises SessionTaken if another account has it."""
        if not SESSION_HEX.match(session):
            raise FieldErrors({"session": "Use the 16-character session of the visit."})
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT user_id FROM visit_links WHERE session = ?", (session,)
            ).fetchone()
            if row is not None:
                if row["user_id"] != user_id:
                    raise SessionTaken("This visit is linked to another account.")
                return False
            self._db.execute("INSERT INTO visit_links (session, user_id, linked) VALUES (?, ?, ?)",
                             (session, user_id, _now()))
        return True

    def owners(self, sessions: set[str]) -> dict[str, str]:
        """session -> user id, for the sessions that are linked to an account."""
        if not sessions:
            return {}
        found: dict[str, str] = {}
        items = sorted(sessions)
        with self._lock:
            for i in range(0, len(items), 500):
                chunk = items[i:i + 500]
                marks = ",".join("?" * len(chunk))
                rows = self._db.execute(
                    f"SELECT session, user_id FROM visit_links WHERE session IN ({marks})", chunk
                ).fetchall()
                found.update((r["session"], r["user_id"]) for r in rows)
        return found

    def sessions_of(self, user_id: str) -> set[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT session FROM visit_links WHERE user_id = ?", (user_id,)
            ).fetchall()
        return {r["session"] for r in rows}


def _now() -> str:
    return datetime.now(UTC).isoformat()
