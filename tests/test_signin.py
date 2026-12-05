"""Signing in to Garmin from the planner page (and `garmin-planner login`): signin.py and its endpoints.
A fake stands in for python-garminconnect's Garmin class; nothing here talks to Garmin."""

import json
import logging
import urllib.error

import pytest
from garminconnect import GarminConnectAuthenticationError, GarminConnectTooManyRequestsError
from test_webapp import req

from garmin_planner.config import Settings
from garmin_planner.garmin_client import RateLimited
from garmin_planner.signin import FAILURE_WINDOW_S, MAX_FAILURES, PENDING_TTL_S, SignIn, SignInError
from garmin_planner.tokens import TokenStore

PASSWORD = "s3cret-Pa55word"


class FakeClient:
    def dumps(self):
        return json.dumps({"session": "abc"})


class FakeGarmin:
    """Like garminconnect.Garmin: login() -> (None, None) or ("needs_mfa", state); resume_login(state, code)."""
    def __init__(self, email, password, *, mfa=False, code="123456", fail=None):
        self.email, self.ok = email, password == PASSWORD
        self.mfa, self.code, self.fail = mfa, code, fail
        self.client = FakeClient()

    def login(self):
        if self.fail:
            raise self.fail
        if not self.ok:
            raise GarminConnectAuthenticationError("401 Unauthorized")
        return ("needs_mfa", {"state": 1}) if self.mfa else (None, None)

    def resume_login(self, state, code):
        if code != self.code:
            raise GarminConnectAuthenticationError("bad code")
        return None, None

    def get_full_name(self):
        return "Test Runner"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def settings(tmp_path):
    return Settings(home=tmp_path, plans_dir=tmp_path / "plans", horizon_days=7, token_backend="file")


def make(settings, clock=None, **kw):
    return SignIn(settings, lambda e, p: FakeGarmin(e, p, **kw), clock or Clock())


def test_sign_in_without_mfa_stores_only_the_session(settings):
    out = make(settings).start("me@example.com", PASSWORD)
    assert out == {"signed_in": True, "name": "Test Runner"}
    stored = TokenStore(settings).load()
    assert stored == json.dumps({"session": "abc"}) and PASSWORD not in stored


def test_sign_in_with_mfa_takes_two_steps_and_the_pending_id_is_single_use(settings):
    s = make(settings, mfa=True)
    first = s.start("me@example.com", PASSWORD)
    assert first["mfa"] and first["pending"] and TokenStore(settings).load() is None
    with pytest.raises(SignInError, match="didn't accept that code"):
        s.finish(first["pending"], "000000")
    assert s.finish(first["pending"], " 123 456 ")["signed_in"]  # spaces in a pasted code are fine
    assert TokenStore(settings).load()
    with pytest.raises(SignInError, match="expired"):
        s.finish(first["pending"], "123456")


def test_a_pending_mfa_sign_in_expires(settings):
    clock = Clock()
    s = make(settings, clock, mfa=True)
    pending = s.start("me@example.com", PASSWORD)["pending"]
    clock.t += PENDING_TTL_S + 1
    with pytest.raises(SignInError, match="expired"):
        s.finish(pending, "123456")


def test_wrong_password_then_too_many_attempts_then_the_window_passes(settings):
    clock = Clock()
    s = make(settings, clock)
    for _ in range(MAX_FAILURES):
        with pytest.raises(SignInError, match="didn't accept that email and password"):
            s.start("me@example.com", "wrong")
    with pytest.raises(SignInError, match="Too many sign-in attempts"):
        s.start("me@example.com", PASSWORD)  # refused before Garmin is even asked
    clock.t += FAILURE_WINDOW_S + 1
    assert s.start("me@example.com", PASSWORD)["signed_in"]


def test_rate_limit_and_empty_fields(settings):
    s = make(settings, fail=GarminConnectTooManyRequestsError("429"))
    with pytest.raises(RateLimited, match="Wait at least an hour"):
        s.start("me@example.com", PASSWORD)
    with pytest.raises(SignInError, match="Enter your Garmin email and password"):
        make(settings).start(" ", PASSWORD)


def test_sign_out_forgets_the_session(settings):
    s = make(settings)
    s.start("me@example.com", PASSWORD)
    s.sign_out()
    assert TokenStore(settings).load() is None


# ---------------------------------------------------------------------------- through the planner page


def test_endpoints_sign_in_with_mfa_and_out_without_logging_the_password(app, caplog):
    app.signin = make(app.settings, mfa=True)
    caplog.set_level(logging.DEBUG)
    assert req(app, "/api/status")["signed_in"] is False
    with pytest.raises(urllib.error.HTTPError) as e:
        req(app, "/api/signin", {"email": "me@example.com", "password": "wrong"})
    assert e.value.code == 400 and "didn't accept" in json.loads(e.value.read())["error"]
    first = req(app, "/api/signin", {"email": "me@example.com", "password": PASSWORD})
    assert first["mfa"] is True
    assert req(app, "/api/signin_mfa", {"pending": first["pending"], "code": "123456"})["name"] == "Test Runner"
    assert req(app, "/api/status")["signed_in"] is True
    assert req(app, "/api/signout", {}) == {"signed_in": False}
    assert req(app, "/api/status")["signed_in"] is False
    assert not [r for r in caplog.records if PASSWORD in r.getMessage()]


def test_sign_in_needs_the_pages_own_origin(app):
    app.signin = make(app.settings)
    with pytest.raises(urllib.error.HTTPError) as e:
        req(app, "/api/signin", {"email": "me@example.com", "password": PASSWORD}, headers={"Origin": "https://evil.example"})
    assert e.value.code == 403 and req(app, "/api/status")["signed_in"] is False


@pytest.fixture
def app(tmp_path):
    from fakes import FakeGarmin as FakeClientGarmin

    from conftest import BASE_PLAN
    from garmin_planner.webapp import PlannerApp

    plans = tmp_path / "plans"
    plans.mkdir()
    (plans / "test.yaml").write_text(BASE_PLAN, encoding="utf-8")
    a = PlannerApp(Settings(home=tmp_path, plans_dir=plans, horizon_days=7, token_backend="file"), lambda: FakeClientGarmin())
    a.ensure_running(port=0)
    yield a
    a.shutdown()
