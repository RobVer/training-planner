"""HTTP: the request guards (Host, Origin, JSON only), the routes, and the planner page itself."""

from __future__ import annotations

import html as _h
import json
import logging
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlparse

from .. import service
from ..export import render_html
from ..garmin_client import AuthRequired, GarminError
from ..plan import PlanError
from ..web import assemble
from .version import CODE_VERSION, RESTART_HINT

if TYPE_CHECKING:
    from .app import PlannerApp

log = logging.getLogger(__name__)

# Loaded once at startup, like the page template, so the served files always match this process's code.
LIVE_JS = assemble("live.js").encode("utf-8")  # with its parts (web/live/) filled in

SKELETON = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<style>html,body{margin:0}body{font:14px system-ui,sans-serif}img{max-width:100%}[hidden]{display:none!important}</style>
<script>window.GP_LIVE = __LIVE_CONFIG__;</script>
<script src="/static/live.js?v=__VERSION__"></script>
</head><body>
__BODY__
</body></html>""".replace("__VERSION__", CODE_VERSION)  # a new URL per code version, so a browser never runs a cached old copy

NO_PLANS = """<title>Training Planner</title><div style="max-width:640px;margin:60px auto;padding:0 16px;font-family:system-ui">
<h1>No plans yet</h1><p>Plans directory: <code>__DIR__</code></p><p>Ask Claude to create a plan, or add a YAML file there.</p></div>"""

# POST /api/<name> -> app.api_<name>(body)
POST_ROUTES = ("preview", "apply", "clear", "scheduled", "show", "shutdown", "move", "progress", "session", "edit",
               "undo", "steps", "set_thresholds", "ease", "add_session", "reorder", "thresholds", "retarget",
               "overview", "intervals", "fitness", "checks", "strength", "signin", "signin_mfa", "signout")


def _page(body: str, cfg: dict | None = None) -> bytes:
    return SKELETON.replace("__LIVE_CONFIG__", json.dumps(cfg)).replace("__BODY__", body).encode("utf-8")


def plan_page(app: PlannerApp, plan_name: str | None) -> bytes:
    """The planner page for one plan; a 'no plans yet' or 'plan has errors' page instead when needed."""
    try:
        path, plan = app.load(plan_name)
    except FileNotFoundError:
        if not app.plan_files():
            return _page(NO_PLANS.replace("__DIR__", str(app.settings.plans_dir)))
        raise
    except PlanError as e:
        name = plan_name or (app.resolve(None).name if app.plan_files() else "")
        errs = "".join(f"<li><code>{_h.escape(x)}</code></li>" for x in e.errors[:20])
        stale = (f"<p style='padding:10px 12px;border:1px solid #b7791f;border-radius:6px'>"
                 f"<b>Likely cause:</b> {_h.escape(RESTART_HINT)}</p>") if app.code_updated() else ""
        others = "".join(f"<li><a href='/?plan={_h.escape(f.name)}'>{_h.escape(f.name)}</a></li>"
                         for f in app.plan_files() if f.name != name)
        return _page(f"<title>Plan invalid</title><div style='max-width:760px;margin:40px auto;padding:0 16px;"
                     f"font-family:system-ui;line-height:1.5'><h1>{_h.escape(name)} has errors</h1>{stale}"
                     f"<ul>{errs}</ul>" + (f"<h2>Other plans</h2><ul>{others}</ul>" if others else "") + "</div>")
    cfg = {"plan": path.name, "mtime": path.stat().st_mtime, "horizon": app.settings.horizon_days,
           "version": CODE_VERSION}
    return _page(render_html(plan), cfg)


def make_handler(app: PlannerApp) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "garmin-planner"

        def log_message(self, fmt, *args):  # never write to stdout/stderr directly
            log.debug("web: " + fmt, *args)

        # -- guards
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            return host in (f"127.0.0.1:{app.port}", f"localhost:{app.port}")

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            return origin is None or origin in (f"http://127.0.0.1:{app.port}", f"http://localhost:{app.port}")

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data, status: int = 200) -> None:
            self._send(status, json.dumps(data).encode(), "application/json; charset=utf-8")

        def _error(self, e: Exception) -> None:
            if isinstance(e, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
                return  # the browser went away mid-request (tab closed / reloaded): nothing to answer
            if isinstance(e, PlanError):
                self._json({"error": "Plan is invalid:\n" + "\n".join(f"- {x}" for x in e.errors)}, 422)
            elif isinstance(e, AuthRequired):
                self._json({"error": str(e), "auth": True}, 401)
            elif isinstance(e, (GarminError, service.ConfirmationError, FileNotFoundError, ValueError)):
                self._json({"error": str(e)}, 400)
            else:
                log.exception("web request failed")
                self._json({"error": f"Unexpected error ({type(e).__name__}); see the log file."}, 500)

        # -- routes
        def do_GET(self):
            app.last_request = time.monotonic()
            if not self._host_ok():
                return self._send(HTTPStatus.FORBIDDEN, b"forbidden host", "text/plain")
            url = urlparse(self.path)
            q = parse_qs(url.query)
            try:
                if url.path == "/":
                    return self._send(200, plan_page(app, q.get("plan", [None])[0]), "text/html; charset=utf-8")
                if url.path == "/static/live.js":
                    return self._send(200, LIVE_JS, "text/javascript; charset=utf-8")
                if url.path == "/api/health":
                    return self._json(app.api_health())
                if url.path == "/api/status":
                    return self._json(app.api_status())
                if url.path == "/api/plans":
                    return self._json(app.plans_listing())
                if url.path == "/api/poll":
                    return self._json(app.api_poll(q.get("viewing", [""])[0]))
                if url.path == "/api/activities":
                    return self._json(app.api_activities(min(int(q.get("n", ["10"])[0]), 100)))
                return self._send(404, b"not found", "text/plain")
            except Exception as e:  # noqa: BLE001
                return self._error(e)

        def do_POST(self):
            app.last_request = time.monotonic()
            # Read the body first even when rejecting: answering before the client has finished
            # sending makes Windows reset the connection instead of delivering the 403.
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length > 1_000_000:
                self.close_connection = True
                return self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, b"too large", "text/plain")
            raw = self.rfile.read(length) if length else b""
            if not self._host_ok() or not self._origin_ok():
                return self._send(HTTPStatus.FORBIDDEN, b"forbidden", "text/plain")
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._send(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, b"json only", "text/plain")
            try:
                body = json.loads(raw or b"{}")
                name = urlparse(self.path).path.removeprefix("/api/")
                if name not in POST_ROUTES:
                    return self._send(404, b"not found", "text/plain")
                return self._json(getattr(app, f"api_{name}")(body))
            except Exception as e:  # noqa: BLE001
                return self._error(e)

    return Handler
