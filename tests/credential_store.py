from __future__ import annotations

import base64
import json
import os
import sqlite3
import stat
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


@dataclass(frozen=True)
class CredentialProfile:
    name: str
    username: str
    password: str
    enable_secret: str


class CredentialStore:
    """Encrypted-at-rest credential profiles; no plaintext columns are persisted."""

    def __init__(self, path: Path, fernet_key: str | bytes):
        try:
            self._fernet = Fernet(fernet_key)
        except (ValueError, TypeError) as exc:
            raise ValueError("NETWORK_MAP_FERNET_KEY must be a valid Fernet key") from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._init_db()
        if os.name != "nt":
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)

    @classmethod
    def from_environment(cls, path: Path) -> "CredentialStore":
        key = os.environ.get("NETWORK_MAP_FERNET_KEY")
        if not key:
            raise RuntimeError("NETWORK_MAP_FERNET_KEY is required for credential operations")
        return cls(path, key)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def _init_db(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS credential_profiles (
                name TEXT PRIMARY KEY,
                encrypted_payload BLOB NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")

    def save(self, profile: CredentialProfile) -> None:
        if profile.name not in {"primary", "secondary"}:
            raise ValueError("profile name must be primary or secondary")
        if not profile.username or not profile.password:
            raise ValueError("username and password are required")
        plaintext = json.dumps({"username": profile.username, "password": profile.password, "enable_secret": profile.enable_secret}).encode()
        encrypted = self._fernet.encrypt(plaintext)
        with closing(self._connect()) as conn, conn:
            conn.execute("""INSERT INTO credential_profiles(name, encrypted_payload)
                VALUES(?, ?) ON CONFLICT(name) DO UPDATE SET encrypted_payload=excluded.encrypted_payload,
                updated_at=CURRENT_TIMESTAMP""", (profile.name, encrypted))

    def get(self, name: str) -> CredentialProfile | None:
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT encrypted_payload FROM credential_profiles WHERE name=?", (name,)).fetchone()
        if row is None:
            return None
        try:
            data = json.loads(self._fernet.decrypt(row[0]).decode())
        except (InvalidToken, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("credential record cannot be decrypted") from exc
        return CredentialProfile(name, data["username"], data["password"], data.get("enable_secret", ""))

    def configured_profiles(self) -> list[str]:
        with closing(self._connect()) as conn, conn:
            return [row[0] for row in conn.execute("SELECT name FROM credential_profiles ORDER BY name")]

    def raw_payload(self, name: str) -> bytes | None:
        """Testing/diagnostic helper; never expose through the web API."""
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT encrypted_payload FROM credential_profiles WHERE name=?", (name,)).fetchone()
        return None if row is None else bytes(row[0])
