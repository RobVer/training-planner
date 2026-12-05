"""Signing in to Garmin Connect: email + password, then an MFA code if Garmin asks for one.

Used by the planner page (Settings > Garmin > Connect Garmin) and by ``garmin-planner login``.
The password is passed straight to Garmin and dropped; only Garmin's session tokens are kept, in the
TokenStore (the system keychain, or a file). Between the two steps of an MFA sign-in, the half-open
Garmin login waits in memory for at most PENDING_TTL_S, under a random one-time id.

Garmin locks accounts that keep failing to sign in, so after MAX_FAILURES failed attempts within
FAILURE_WINDOW_S this refuses to try again until the window has passed.
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
from typing import Any, Callable

from .config import Settings
from .garmin_client import GarminError, RateLimited
from .tokens import TokenStore

log = logging.getLogger(__name__)

PENDING_TTL_S = 10 * 60
MAX_FAILURES = 5
FAILURE_WINDOW_S = 15 * 60


class SignInError(GarminError):
    """Sign-in refused (wrong password or code, too many attempts). The message is safe to show."""


def _real_garmin(email: str, password: str):
    from garminconnect import Garmin

    return Garmin(email, password, return_on_mfa=True)


class SignIn:
    def __init__(self, settings: Settings, garmin_factory: Callable[[str, str], Any] = _real_garmin,
                 clock: Callable[[], float] = time.monotonic):
        self.tokens = TokenStore(settings)
        self.settings = settings
        self._factory = garmin_factory
        self._clock = clock
        self._pending: dict[str, tuple[float, Any, Any]] = {}  # id -> (started, Garmin, its MFA state)
        self._failures: list[float] = []
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ the two steps
    def start(self, email: str, password: str) -> dict[str, Any]:
        """Email and password. Returns {"signed_in": True, "name"} or {"mfa": True, "pending": id}."""
        email = (email or "").strip()
        if not email or not password:
            raise SignInError("Enter your Garmin email and password.")
        self._check_attempts()
        api = self._factory(email, password)
        password = ""  # noqa: F841 - drop our reference; Garmin's object needs it only for this login
        try:
            status, state = api.login()
        except Exception as e:  # noqa: BLE001 - classified below
            raise self._failed(e, "Garmin didn't accept that email and password.") from None
        if status == "needs_mfa":
            pending = secrets.token_urlsafe(16)
            with self._lock:
                self._drop_stale()
                self._pending[pending] = (self._clock(), api, state)
            return {"mfa": True, "pending": pending}
        return self._done(api, email)

    def finish(self, pending: str, code: str) -> dict[str, Any]:
        """The MFA code Garmin sent. Returns {"signed_in": True, "name"}."""
        code = "".join((code or "").split())
        with self._lock:
            self._drop_stale()
            entry = self._pending.get(str(pending))
        if entry is None:
            raise SignInError("This sign-in has expired. Start again with your email and password.")
        if not code:
            raise SignInError("Enter the code Garmin sent you.")
        self._check_attempts()
        _, api, state = entry
        try:
            api.resume_login(state, code)
        except Exception as e:  # noqa: BLE001
            raise self._failed(e, "Garmin didn't accept that code. Check it and try again, or ask Garmin for a new one.") from None
        with self._lock:
            self._pending.pop(str(pending), None)
        return self._done(api, "")

    def sign_out(self) -> None:
        self.tokens.clear()
        with self._lock:
            self._pending.clear()

    # ------------------------------------------------------------------ helpers
    def _done(self, api, email: str) -> dict[str, Any]:
        self.tokens.save(api.client.dumps())
        with self._lock:
            self._failures.clear()
        try:
            name = api.get_full_name() or email
        except Exception:  # noqa: BLE001 - the name is a nicety
            name = email
        log.info("Signed in to Garmin Connect")
        return {"signed_in": True, "name": name or ""}

    def _drop_stale(self) -> None:
        now = self._clock()
        for k in [k for k, (t, _, _) in self._pending.items() if now - t > PENDING_TTL_S]:
            del self._pending[k]

    def _check_attempts(self) -> None:
        with self._lock:
            now = self._clock()
            self._failures = [t for t in self._failures if now - t < FAILURE_WINDOW_S]
            if len(self._failures) >= MAX_FAILURES:
                wait = int((FAILURE_WINDOW_S - (now - self._failures[0])) // 60) + 1
                raise SignInError(f"Too many sign-in attempts. Garmin locks accounts that keep failing, so wait "
                                  f"{wait} minute{'s' if wait != 1 else ''} before trying again.")

    def _failed(self, e: Exception, refused: str) -> GarminError:
        from garminconnect import GarminConnectAuthenticationError, GarminConnectTooManyRequestsError

        if isinstance(e, GarminConnectTooManyRequestsError):
            return RateLimited("Garmin is limiting sign-ins right now (HTTP 429). Wait at least an hour before trying "
                               "again; repeated attempts can lock the account for longer.")
        with self._lock:
            self._failures.append(self._clock())
        if isinstance(e, GarminConnectAuthenticationError):
            return SignInError(refused)
        log.warning("Garmin sign-in failed: %s", type(e).__name__)
        return SignInError(f"Couldn't reach Garmin to sign in ({type(e).__name__}). Check your internet connection and try again.")
