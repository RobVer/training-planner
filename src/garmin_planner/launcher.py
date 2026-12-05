"""Find or start the planner web app as its own background program, and talk to it.

The MCP server (Claude Code / Claude Desktop) and the CLI use this; neither runs
the web app itself, so the app can restart into new code on its own without
restarting Claude.

State file: <config dir>/webapp.json  {"port", "pid", "version"}.
Port: $GARMIN_PLANNER_PORT or 8765 (next free port if that one is taken).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import Settings

log = logging.getLogger(__name__)
DEFAULT_PORT = 8765
START_TIMEOUT_S = 20.0


def preferred_port() -> int:
    try:
        return int(os.environ.get("GARMIN_PLANNER_PORT") or DEFAULT_PORT)
    except ValueError:
        return DEFAULT_PORT


# ---------------------------------------------------------------------------- state file


def _state_path(settings: Settings) -> Path:
    return settings.home / "webapp.json"


def read_state(settings: Settings) -> dict | None:
    try:
        return json.loads(_state_path(settings).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_state(settings: Settings, *, port: int, pid: int, version: str) -> None:
    _state_path(settings).write_text(json.dumps({"port": port, "pid": pid, "version": version}), encoding="utf-8")


def clear_state(settings: Settings, *, pid: int) -> None:
    st = read_state(settings)
    if st and st.get("pid") == pid:
        try:
            _state_path(settings).unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------- HTTP helpers


def _request(port: int, path: str, body: dict | None = None, timeout: float = 5.0) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                 headers={"Content-Type": "application/json"} if data is not None else {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def health(port: int, timeout: float = 1.5) -> dict | None:
    try:
        h = _request(port, "/api/health", timeout=timeout)
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return h if h.get("app") == "garmin-planner" else None


def running_port(settings: Settings) -> int | None:
    st = read_state(settings)
    if st and health(int(st["port"])):
        return int(st["port"])
    return None


# ---------------------------------------------------------------------------- process control


def spawn(settings: Settings, *, port: int | None = None, replace: bool = False) -> None:
    """Start the web app in the background so that it outlives whoever asked for it.

    Goes through a short-lived middle process that starts the app and exits at once. That way the app is
    not a child of the MCP server: when Claude stops its servers by killing a process tree, the planner
    keeps running (tested: a direct child does get killed)."""
    args = [sys.executable, "-m", "garmin_planner.launcher", "--port", str(port or preferred_port())]
    if replace:
        args.append("--replace")
    proc = _detached(settings, args)
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        log.warning("Planner launcher helper did not exit in time")


def _spawn_app(settings: Settings, *, port: int, replace: bool) -> None:
    args = [sys.executable, "-m", "garmin_planner.webapp", "--port", str(port)]
    if replace:
        args.append("--replace")
    _detached(settings, args)


# Windows: a hidden console, not DETACHED_PROCESS. A process without any console makes Windows open a NEW, visible
# console for each console program it starts, and a venv's python.exe is a small launcher that starts the real
# python.exe: that showed up as empty terminal windows. A hidden console is inherited, so nothing ever shows.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _detached(settings: Settings, args: list[str]) -> subprocess.Popen:
    """A background process with no console window and no inherited pipes."""
    env = dict(os.environ, GARMIN_PLANNER_HOME=str(settings.home))
    kwargs: dict = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        env=env, cwd=str(settings.home), close_fds=True)
    if os.name == "nt":
        base = NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        try:  # escape the parent's job object if allowed, so closing Claude does not kill the app mid-use
            return subprocess.Popen(args, creationflags=base | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kwargs)
        except OSError:
            return subprocess.Popen(args, creationflags=base, **kwargs)
    return subprocess.Popen(args, start_new_session=True, **kwargs)


def keep_alive(settings: Settings, every_s: float = 60.0) -> None:
    """For the MCP server: tell a running planner every minute that Claude is still open (a daemon thread). The
    planner stops itself a few minutes after the last sign of life and the last open tab (webapp.run), so it
    doesn't hold the extension's files after Claude Desktop quits (Windows can't replace files in use)."""
    import threading

    def run() -> None:
        while True:
            time.sleep(every_s)
            try:
                st = read_state(settings)
                if st:
                    _request(int(st["port"]), "/api/health", timeout=2)
            except Exception:  # noqa: BLE001 - not running, or busy: nothing to keep alive
                pass
    threading.Thread(target=run, name="planner-keep-alive", daemon=True).start()


def ensure_running(settings: Settings) -> int:
    """Port of a running planner web app, starting one if needed."""
    port = running_port(settings)
    if port:
        return port
    spawn(settings)
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline:
        port = running_port(settings)
        if port:
            return port
        time.sleep(0.25)
    raise RuntimeError(f"The planner web app did not start. See the log: {settings.log_file}")


def show(settings: Settings, plan_file: str | None, *, browser: bool = True, connect: bool = False) -> str:
    """Show a plan in the planner (switching an open tab, or opening the browser); connect: on the sign-in window."""
    port = ensure_running(settings)
    try:
        return _request(port, "/api/show", {"plan": plan_file, "browser": browser, "connect": connect}, timeout=15)["message"]
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("error")
        except ValueError:
            msg = None
        raise RuntimeError(msg or f"The planner web app answered HTTP {e.code}") from None


def stop(settings: Settings, timeout: float = 10.0) -> bool:
    """Stop the background web app. Returns True if one was running."""
    port = running_port(settings)
    if not port:
        return False
    try:
        _request(port, "/api/shutdown", {}, timeout=5)
    except (OSError, urllib.error.URLError):
        pass
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and health(port, timeout=0.5):
        time.sleep(0.2)
    return True


def main(argv: list[str] | None = None) -> None:
    """Middle step used by spawn(): start the web app detached, then exit straight away."""
    import argparse

    from .config import load_settings

    parser = argparse.ArgumentParser(prog="garmin_planner.launcher")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args(argv)
    _spawn_app(load_settings(), port=args.port, replace=args.replace)


if __name__ == "__main__":
    main()
