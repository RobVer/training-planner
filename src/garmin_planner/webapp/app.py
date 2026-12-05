"""PlannerApp: finding the plan files, showing a plan in the browser, and running the HTTP server.

The endpoints themselves live in garmin_api.py and edit_api.py, mixed in here."""

from __future__ import annotations

import logging
import os
import threading
import time
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from ..config import Settings
from ..garmin_client import GarminClient
from ..plan import PlanError, load_plan_file, validate
from ..signin import SignIn
from ..tokens import TokenStore
from .edit_api import EditApi
from .garmin_api import GarminApi
from .handler import make_handler
from .version import CODE_VERSION, code_stamp

log = logging.getLogger(__name__)
DEFAULT_PORT = 8765


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second program bind a port that is already in use, which would
    # make the hand-over to a new version unreliable. Keep ports exclusive there.
    allow_reuse_address = os.name != "nt"


def open_browser(url: str) -> bool:
    try:
        return bool(webbrowser.open(url, new=2))
    except Exception:  # noqa: BLE001
        log.warning("Could not open a browser for %s", url)
        return False


class PlannerApp(GarminApi, EditApi):
    OPEN_TAB_WINDOW_S = 8.0  # tabs poll every 3 s; seen within this window = still open

    def __init__(self, settings: Settings, client_factory: Callable[[], GarminClient]):
        self.settings = settings
        self.client_factory = client_factory
        self.httpd: ThreadingHTTPServer | None = None
        self.port: int | None = None
        self._lock = threading.Lock()
        self.last_seen: dict[str, float] = {}  # plan file -> last poll time from an open tab
        self.pending_nav: str | None = None  # plan an open tab should switch to
        self.pending_connect = False  # an open tab should open the Connect Garmin window
        self.update_info: dict | None = None  # a newer extension release (updates.check), filled in the background
        self._update_checked = 0.0
        self.last_request = time.monotonic()
        self._undo: dict[str, tuple[Path, str, str]] = {}  # token -> (file, text before, text after)
        self._thresholds: tuple[float, dict] | None = None  # (read at, values) from Garmin
        self._overview: tuple[float, str, dict] | None = None  # (read at, day, data) for the Activities tab
        self._laps: dict[int, list[dict]] = {}  # activity id -> laps (a finished activity doesn't change)
        self._hist: tuple[float, str, list[dict]] | None = None  # (read at, day, activities) for the Progress tab
        self.signin = SignIn(settings)

    # ------------------------------------------------------------------ showing a plan
    def open_tabs(self) -> list[str]:
        now = time.monotonic()
        return [f for f, t in self.last_seen.items() if now - t < self.OPEN_TAB_WINDOW_S]

    def show(self, plan_file: str | None, *, browser: bool = True, connect: bool = False) -> str:
        """Show a plan: reuse an open planner tab if there is one, else open the browser. connect: open the Connect
        Garmin window on it (sign-in). Returns a short human-readable description of what happened."""
        if plan_file:
            self.resolve(plan_file)  # only files from the plans directory
        url = self.url_for(plan_file) + ("#connect" if connect else "")
        tabs = self.open_tabs()
        if tabs and connect:
            self.pending_connect = True
            if plan_file and plan_file not in tabs:
                self.pending_nav = plan_file
            return f"The open planner tab shows the Connect Garmin window ({url})."
        if tabs:
            if plan_file and plan_file not in tabs:
                self.pending_nav = plan_file
                return f"Switched the open planner tab to {plan_file} ({url})."
            return f"The open planner tab shows it and reloads by itself ({url})."
        if browser and not os.environ.get("GARMIN_PLANNER_NO_BROWSER") and open_browser(url):
            return f"Opened the planner in the browser: {url}"
        return f"Planner available at {url} (open it in a browser)."

    # ------------------------------------------------------------------ lifecycle
    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def bind(self, port: int = DEFAULT_PORT, *, exact: bool = False, wait_s: float = 0.0) -> str:
        """Bind the HTTP server. exact=True: only `port`, retrying for up to wait_s seconds
        (used when taking over from the previous version)."""
        with self._lock:
            if self.httpd is not None:
                return self.base_url
            handler = make_handler(self)
            candidates = [port] if exact else [port, *range(port + 1, port + 20), 0]
            deadline = time.monotonic() + wait_s
            while True:
                for candidate in candidates:
                    try:
                        self.httpd = _Server(("127.0.0.1", candidate), handler)
                        break
                    except OSError:
                        continue
                if self.httpd is not None or time.monotonic() >= deadline:
                    break
                time.sleep(0.25)
            if self.httpd is None:
                raise RuntimeError(f"could not bind a local port (tried {candidates[0]})")
            self.port = self.httpd.server_address[1]
            log.info("Planner web app (version %s) listening on %s", CODE_VERSION, self.base_url)
            return self.base_url

    def ensure_running(self, port: int = DEFAULT_PORT) -> str:
        """Bind and serve in a background thread (tests and in-process use)."""
        if self.httpd is None:
            self.bind(port)
            threading.Thread(target=self.httpd.serve_forever, name="planner-web", daemon=True).start()
        return self.base_url

    def url_for(self, plan_file: str | None = None) -> str:
        url = self.ensure_running() if self.httpd is None else self.base_url
        return url + (f"?plan={plan_file}" if plan_file else "")

    def shutdown(self) -> None:
        if self.httpd:
            httpd, self.httpd = self.httpd, None
            httpd.shutdown()
            httpd.server_close()

    # ------------------------------------------------------------------ plan files
    def plan_files(self) -> list[Path]:
        d = self.settings.plans_dir
        if not d.exists():
            return []
        return sorted([*d.glob("*.yaml"), *d.glob("*.yml"), *d.glob("*.json")], key=lambda p: p.name)

    def resolve(self, name: str | None) -> Path | None:
        files = self.plan_files()
        if not files:
            if name:
                raise FileNotFoundError(f"No plan file named {name!r} in {self.settings.plans_dir}")
            return None
        if not name:
            # Default: the most recently modified plan that is valid (else the most recent one).
            by_recent = sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)
            for f in by_recent:
                try:
                    if validate(load_plan_file(f)).ok:
                        return f
                except PlanError:
                    continue
            return by_recent[0]
        for f in files:
            if f.name == name:
                return f
        raise FileNotFoundError(f"No plan file named {name!r} in {self.settings.plans_dir}")

    def plan_path(self, name: str | None) -> Path:
        """Like resolve(), but there must be a plan file."""
        path = self.resolve(name)
        if path is None:
            raise FileNotFoundError(f"No plan files in {self.settings.plans_dir}")
        return path

    def load(self, name: str | None):
        path = self.plan_path(name)
        report = validate(load_plan_file(path))
        if not report.ok:
            raise PlanError(report.errors)
        return path, report.plan

    def plans_listing(self) -> list[dict]:
        out = []
        for f in self.plan_files():
            item = {"file": f.name, "mtime": f.stat().st_mtime}
            try:
                p = load_plan_file(f)
                item.update(id=p.id, name=p.name, start=p.start_date.isoformat(), end=p.end_date.isoformat())
            except PlanError as e:
                item.update(error=e.errors[0])
            out.append(item)
        return out

    # ------------------------------------------------------------------ the app's own endpoints
    def code_updated(self) -> bool:
        """True when the planner's source changed on disk after this process started."""
        return code_stamp() != CODE_VERSION

    def api_health(self) -> dict:
        return {"app": "garmin-planner", "version": CODE_VERSION, "pid": os.getpid(), "port": self.port}

    def _refresh_update(self) -> None:
        """Look for a newer release in the background (at most hourly here; updates.check itself caches a day)."""
        if time.monotonic() - self._update_checked < 3600 and self._update_checked:
            return
        self._update_checked = time.monotonic()

        def run() -> None:
            from ..updates import check

            self.update_info = check(self.settings)
        threading.Thread(target=run, daemon=True).start()

    def api_status(self) -> dict:
        signed_in = TokenStore(self.settings).load() is not None
        self._refresh_update()
        return {"signed_in": signed_in, "update": self.update_info, "horizon": self.settings.horizon_days, "code_updated": self.code_updated(),
                "version": CODE_VERSION, "plans_dir": str(self.settings.plans_dir),
                "hint": None if signed_in else "Connect Garmin in Settings, or run `garmin-planner login` in a terminal."}

    # ------------------------------------------------------------------ signing in to Garmin (the page's form)
    def api_signin(self, body: dict) -> dict:
        """Email and password; the answer says whether Garmin wants an MFA code next."""
        out = self.signin.start(str(body.get("email") or ""), str(body.get("password") or ""))
        if out.get("signed_in"):
            self._garmin_changed()
        return out

    def api_signin_mfa(self, body: dict) -> dict:
        out = self.signin.finish(str(body.get("pending") or ""), str(body.get("code") or ""))
        self._garmin_changed()
        return out

    def api_signout(self, body: dict) -> dict:
        self.signin.sign_out()
        self._garmin_changed()
        log.info("Signed out of Garmin")
        return {"signed_in": False}

    def _garmin_changed(self) -> None:
        """Another account, or none: reconnect, and forget everything read from the old one."""
        client = self.client_factory()
        if hasattr(client, "reset"):
            client.reset()
        self._thresholds = self._overview = self._hist = None
        self._laps.clear()

    def api_poll(self, viewing: str) -> dict:
        """An open tab checks in every few seconds: the plans list, and which plan to switch to (if any)."""
        if viewing:
            self.last_seen[viewing] = time.monotonic()
        nav, self.pending_nav = self.pending_nav, None
        connect = self.pending_connect and (nav is None or nav == viewing)  # else after switching, via its #connect
        if connect:
            self.pending_connect = False
        return {"plans": self.plans_listing(), "navigate": None if nav == viewing else nav, "connect": connect,
                "version": CODE_VERSION}

    def api_show(self, body: dict) -> dict:
        message = self.show(body.get("plan") or None, browser=bool(body.get("browser", True)),
                            connect=bool(body.get("connect")))
        return {"message": message}

    def api_shutdown(self, body: dict) -> dict:
        threading.Thread(target=self.shutdown, daemon=True).start()
        return {"stopping": True}
