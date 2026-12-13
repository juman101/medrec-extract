"""Users and roles. Passwords are stored as salted PBKDF2-SHA256 hashes in a JSON file.

Roles:
  adjuster  - sees the adjuster summary for each case; cannot see or change extraction details
  reviewer  - nurse or physician reviewer; sees the source PDF, corrects and signs off
  admin     - uploads cases, manages nothing else here (user admin is the `medrec adduser` CLI)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

ROLES = ("adjuster", "reviewer", "admin")
ITERATIONS = 600_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt_b64, digest_b64 = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except (ValueError, TypeError):
        return False


class Users:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or os.environ.get("MEDREC_USERS_FILE", "data/users.json"))

    def _load(self) -> dict:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def add(self, username: str, password: str, role: str) -> None:
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        if len(password) < 12:
            raise ValueError("password must be at least 12 characters")
        users = self._load()
        users[username] = {"role": role, "password": hash_password(password)}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(users, indent=2))
        os.chmod(self.path, 0o600)

    def authenticate(self, username: str, password: str) -> str | None:
        """Role if the password is right, else None."""
        user = self._load().get(username)
        if user and check_password(password, user["password"]):
            return user["role"]
        # Spend the same time on unknown users so timing doesn't reveal who exists.
        check_password(password, hash_password("x" * 12))
        return None
