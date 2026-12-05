"""The once-a-day check for a newer extension release (updates.py), and how it reaches the user."""

import json

import pytest

from garmin_planner import updates
from garmin_planner.config import Settings


@pytest.fixture
def s(tmp_path, monkeypatch):
    monkeypatch.setenv("GARMIN_PLANNER_UPDATE_CHECK", "true")
    monkeypatch.setattr(updates, "current_version", lambda: "0.2.0")
    return Settings(home=tmp_path, plans_dir=tmp_path, horizon_days=7, token_backend="file")


def rel(v):
    return lambda: {"latest": v, "page": "https://github.com/RobVer/training-planner/releases/tag/v" + v,
                    "download": f"https://example.invalid/training-planner-{v}.mcpb"}


def test_newer_release_is_reported_older_or_same_is_not(s):
    info = updates.check(s, now=1000, fetch=rel("0.3.0"))
    assert info["latest"] == "0.3.0" and info["current"] == "0.2.0" and info["download"].endswith("0.3.0.mcpb")
    assert "Training Planner 0.3.0 (installed: 0.2.0)" in updates.notice(info)
    assert updates.check(s, now=1000 + 2 * updates.CHECK_EVERY_S, fetch=rel("0.2.0")) is None
    assert updates.check(s, now=1000 + 4 * updates.CHECK_EVERY_S, fetch=rel("0.1.9")) is None
    assert updates.check(s, now=1000 + 6 * updates.CHECK_EVERY_S, fetch=rel("0.10.0"))  # numeric, not text order


def test_asks_github_at_most_once_a_day(s):
    calls = []

    def fetch():
        calls.append(1)
        return rel("0.3.0")()
    updates.check(s, now=1000, fetch=fetch)
    updates.check(s, now=1000 + 3600, fetch=fetch)
    assert len(calls) == 1 and json.loads((s.home / "update.json").read_text())["release"]["latest"] == "0.3.0"
    updates.check(s, now=1000 + updates.CHECK_EVERY_S + 1, fetch=fetch)
    assert len(calls) == 2


def test_failures_and_the_off_switch_mean_no_notice(s, monkeypatch):
    def offline():
        raise OSError("no network")
    assert updates.check(s, now=1000, fetch=offline) is None
    monkeypatch.setenv("GARMIN_PLANNER_UPDATE_CHECK", "false")
    assert updates.check(s, now=10**9, fetch=rel("9.0.0")) is None


def test_installed_version_is_the_package_version():
    import tomllib
    from pathlib import Path

    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert updates.current_version() == project["project"]["version"]


def test_claude_hears_about_an_update_once(tmp_path, monkeypatch):
    from garmin_planner import server

    monkeypatch.setattr(server, "_update_told", False)
    monkeypatch.setattr(server, "settings", lambda: Settings(home=tmp_path, plans_dir=tmp_path, horizon_days=7, token_backend="file"))
    monkeypatch.setattr(updates, "check", lambda settings: {"current": "0.2.0", "latest": "0.3.0", "page": "https://x", "download": None})
    first, second = server._update_note(), server._update_note()
    assert "Update available: Training Planner 0.3.0" in first and first.startswith("\n\n") and second == ""


def test_background_processes_get_a_hidden_console_not_a_new_window(tmp_path, monkeypatch):
    import os
    import subprocess

    from garmin_planner import launcher

    seen = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: seen.append(kw) or object())
    launcher._detached(Settings(home=tmp_path, plans_dir=tmp_path, horizon_days=7, token_backend="file"), ["x"])
    if os.name == "nt":
        flags = seen[0]["creationflags"]
        assert flags & subprocess.CREATE_NO_WINDOW and not flags & subprocess.DETACHED_PROCESS
    else:
        assert seen[0]["start_new_session"]


def test_planner_stops_itself_when_claude_and_the_tabs_are_gone(monkeypatch):
    import time

    from garmin_planner.webapp import run

    class App:
        httpd = object()
        last_request = time.monotonic() - 3600
        stopped = False

        def open_tabs(self):
            return []

        def shutdown(self):
            self.stopped, self.httpd = True, None
    monkeypatch.setattr(run, "WATCH_INTERVAL_S", 0.01)
    monkeypatch.setattr(run, "STARTUP_GRACE_S", 0)
    app = App()
    run._watch(app)
    assert app.stopped


def test_update_notice_explains_the_install_blocker():
    text = updates.notice({"current": "0.2.0", "latest": "0.2.1", "page": "https://x"})
    assert "Stop the planner" in text and "EPERM" in text
