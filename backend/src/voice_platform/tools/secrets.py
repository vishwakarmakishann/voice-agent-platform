"""Encryption of tool secrets at rest (Fernet: AES-128-CBC with an HMAC-SHA256 signature).

SECRET_ENCRYPTION_KEY holds one or more comma-separated Fernet keys. The first encrypts; all of
them decrypt, so a key can be rotated by putting the new key first and keeping the old one until
every secret has been saved again.
"""

from __future__ import annotations

import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from pydantic import SecretStr

from voice_platform.tools.spec import ToolSecret


class SecretsUnavailable(Exception):
    """Secrets cannot be stored or read. The message is safe to show."""


class SecretBox:
    def __init__(self, keys: SecretStr | None) -> None:
        raw = [k.strip() for k in keys.get_secret_value().split(",") if k.strip()] if keys else []
        try:
            self._fernet = MultiFernet([Fernet(k) for k in raw]) if raw else None
        except ValueError as exc:
            raise ValueError(
                "SECRET_ENCRYPTION_KEY must be Fernet keys (see .env.example)"
            ) from exc

    @property
    def available(self) -> bool:
        return self._fernet is not None

    def encrypt(self, secret: ToolSecret) -> str:
        if self._fernet is None:
            raise SecretsUnavailable("Secrets cannot be stored: SECRET_ENCRYPTION_KEY is not set")
        plain = json.dumps(secret.model_dump(exclude_none=True)).encode()
        return self._fernet.encrypt(plain).decode()

    def decrypt(self, ciphertext: str) -> ToolSecret:
        if self._fernet is None:
            raise SecretsUnavailable("Secrets cannot be read: SECRET_ENCRYPTION_KEY is not set")
        try:
            plain = self._fernet.decrypt(ciphertext.encode())
        except InvalidToken as exc:
            raise SecretsUnavailable(
                "A stored secret cannot be decrypted with the configured key"
            ) from exc
        return ToolSecret.model_validate_json(plain)


def generate_key() -> str:
    return Fernet.generate_key().decode()
