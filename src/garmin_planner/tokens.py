"""Garmin token storage: OS keychain (default) or a file in the config dir.

Tokens are opaque JSON from python-garminconnect (``client.dumps()``). They
are never logged or returned by any tool. Windows Credential Manager caps
the size of one secret, so the value is split over numbered entries.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from .config import Settings

log = logging.getLogger(__name__)
SERVICE = "garmin-planner"
CHUNK = 1000  # chars per keychain entry (Windows limit is 2560 bytes UTF-16)


class TokenStore:
    def __init__(self, settings: Settings):
        self.settings = settings

    # -- keyring helpers
    def _kr(self):
        import keyring

        return keyring

    def _file(self) -> bool:
        """Store in the token file: when configured so, or when this system has no usable keyring (often on Linux
        without a desktop keyring, where keyring falls back to a backend that refuses everything)."""
        if self.settings.token_backend == "file":
            return True
        try:
            from keyring.backends.fail import Keyring as Fail

            return isinstance(self._kr().get_keyring(), Fail)
        except Exception:  # noqa: BLE001 - keyring import or backend probing failed: the file works everywhere
            return True

    def load(self) -> str | None:
        if self._file():
            path = self.settings.token_file
            return path.read_text(encoding="utf-8") if path.exists() else None
        kr = self._kr()
        count = kr.get_password(SERVICE, "tokens.count")
        if not count:
            return None
        parts = [kr.get_password(SERVICE, f"tokens.{i}") for i in range(int(count))]
        if any(p is None for p in parts):
            log.warning("Token entries in keychain are incomplete; treating as logged out")
            return None
        return "".join(parts)  # type: ignore[arg-type]

    def save(self, token_json: str) -> None:
        if self._file():
            path: Path = self.settings.token_file
            path.write_text(token_json, encoding="utf-8")
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            return
        kr = self._kr()
        self._clear_keyring(kr)
        chunks = [token_json[i:i + CHUNK] for i in range(0, len(token_json), CHUNK)]
        for i, chunk in enumerate(chunks):
            kr.set_password(SERVICE, f"tokens.{i}", chunk)
        kr.set_password(SERVICE, "tokens.count", str(len(chunks)))

    def clear(self) -> None:
        if self._file():
            self.settings.token_file.unlink(missing_ok=True)
            return
        self._clear_keyring(self._kr())

    @staticmethod
    def _clear_keyring(kr) -> None:
        count = kr.get_password(SERVICE, "tokens.count")
        n = int(count) if count else 0
        for name in [f"tokens.{i}" for i in range(max(n, 1) + 5)] + ["tokens.count"]:
            try:
                kr.delete_password(SERVICE, name)
            except Exception:
                pass
