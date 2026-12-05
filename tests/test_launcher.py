"""End-to-end: the planner web app as a real background program."""

import os
import socket
import time

import pytest
from conftest import BASE_PLAN

from garmin_planner import launcher
from garmin_planner.config import load_settings


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def home(tmp_path, monkeypatch):
    (tmp_path / "config.toml").write_text('token_backend = "file"\n', encoding="utf-8")
    (tmp_path / "plans").mkdir()
    (tmp_path / "plans" / "test.yaml").write_text(BASE_PLAN, encoding="utf-8")
    monkeypatch.setenv("GARMIN_PLANNER_HOME", str(tmp_path))
    monkeypatch.setenv("GARMIN_PLANNER_NO_BROWSER", "1")
    monkeypatch.setenv("GARMIN_PLANNER_PORT", str(free_port()))
    settings = load_settings()
    yield settings
    launcher.stop(settings)


def test_starts_in_background_reuses_and_stops(home):
    msg = launcher.show(home, "test.yaml", browser=False)
    assert "127.0.0.1" in msg
    st = launcher.read_state(home)
    assert st and st["pid"] != os.getpid()
    port = launcher.running_port(home)
    assert port == st["port"] == int(os.environ["GARMIN_PLANNER_PORT"])

    launcher.show(home, None, browser=False)  # second call reuses the same process
    assert launcher.read_state(home)["pid"] == st["pid"]

    assert launcher.stop(home) is True
    assert launcher.health(port) is None
    assert launcher.running_port(home) is None


def test_replacement_takes_over_the_same_port(home):
    launcher.show(home, None, browser=False)
    old = launcher.read_state(home)
    port = old["port"]
    # What the running app does after an update: start a fresh copy that waits for the port...
    launcher.spawn(home, port=port, replace=True)
    time.sleep(1.0)
    assert launcher.health(port)["pid"] == old["pid"]  # the old one still serves until it lets go
    # ...then the old one stops, and the new one takes the port over.
    launcher._request(port, "/api/shutdown", {})
    deadline = time.monotonic() + 20
    new = None
    while time.monotonic() < deadline:
        h = launcher.health(port, timeout=0.5)
        if h and h["pid"] != old["pid"]:
            new = h
            break
        time.sleep(0.25)
    assert new is not None, "replacement did not take over the port"
    assert launcher.read_state(home)["pid"] == new["pid"]


def test_unknown_plan_is_reported(home):
    with pytest.raises(RuntimeError) as e:
        launcher.show(home, "nope.yaml", browser=False)
    assert "nope.yaml" in str(e.value)
