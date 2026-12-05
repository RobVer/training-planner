"""The standalone program: serve in the foreground, hand over to new code when it changes, exit when idle."""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import threading
import time

from ..config import Settings
from .app import DEFAULT_PORT, PlannerApp
from .version import CODE_VERSION, PKG_DIR, code_stamp

log = logging.getLogger(__name__)
# Stop when nothing has asked for a while: no open tab, and no MCP server (it checks in every minute while Claude
# is open, launcher.keep_alive). A running planner holds the extension's files, which blocks installing an update.
IDLE_SHUTDOWN_S = 4 * 60
STARTUP_GRACE_S = 10 * 60  # started from the command line without a browser: time to open the link
WATCH_INTERVAL_S = 2.0


def new_code_imports() -> bool:
    """Check that the updated code at least imports before handing over to it."""
    try:
        r = subprocess.run([sys.executable, "-c", "import garmin_planner.webapp"], capture_output=True,
                           timeout=60, cwd=str(PKG_DIR.parent), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("Could not test the updated planner code: %s", e)
        return False
    if r.returncode != 0:
        log.warning("Updated planner code does not import; keeping the running version:\n%s",
                    r.stderr.decode(errors="replace")[-2000:])
    return r.returncode == 0


def _watch(app: PlannerApp) -> None:
    """Restart into new code when the source changes; exit when idle."""
    from ..launcher import spawn

    tried_stamp = CODE_VERSION
    started = time.monotonic()
    while app.httpd is not None:
        time.sleep(WATCH_INTERVAL_S)
        now = time.monotonic()
        if now - started > STARTUP_GRACE_S and now - app.last_request > IDLE_SHUTDOWN_S and not app.open_tabs():
            log.info("Planner web app idle for %d s; exiting", IDLE_SHUTDOWN_S)
            app.shutdown()
            return
        stamp = code_stamp()
        if stamp == CODE_VERSION or stamp == tried_stamp:
            continue
        tried_stamp = stamp
        time.sleep(1.0)  # let a multi-file edit finish
        if code_stamp() != stamp:
            tried_stamp = CODE_VERSION  # still changing; look again next round
            continue
        if not new_code_imports():
            continue
        log.info("Planner code changed (%s -> %s); handing over to a fresh copy on port %s",
                 CODE_VERSION, stamp, app.port)
        spawn(app.settings, port=app.port, replace=True)
        app.shutdown()
        return


def serve(settings: Settings, port: int, *, replace: bool = False) -> None:
    """Run the web app in the foreground until shut down (used by the background launcher)."""
    from ..garmin_client import RealGarminClient
    from ..launcher import clear_state, write_state

    client = RealGarminClient(settings)
    app = PlannerApp(settings, lambda: client)
    app.bind(port, exact=replace, wait_s=20.0 if replace else 0.0)
    write_state(settings, port=app.port, pid=os.getpid(), version=CODE_VERSION)
    threading.Thread(target=_watch, args=(app,), name="planner-watch", daemon=True).start()
    httpd = app.httpd
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        clear_state(settings, pid=os.getpid())
        log.info("Planner web app on port %s stopped", port)


def main(argv: list[str] | None = None) -> None:
    from ..config import load_settings, setup_logging

    parser = argparse.ArgumentParser(prog="garmin_planner.webapp")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--replace", action="store_true", help="take over the port from the previous version")
    args = parser.parse_args(argv)
    settings = load_settings()
    setup_logging(settings, to_stderr=False)
    serve(settings, args.port, replace=args.replace)
