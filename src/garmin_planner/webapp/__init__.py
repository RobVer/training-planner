"""Local web app: the plan calendar plus live Garmin status and actions.

Runs as its own small background program on http://127.0.0.1:<port>/ (default
8765), started on demand by the MCP server, the CLI, or ``garmin-planner ui``
(see ``launcher.py``). Standard library only.

* Self-updating: every few seconds it compares a hash of its own source files
  with the one it started with. When they differ (and the new code imports
  cleanly) it starts a fresh copy on the same port and exits; open tabs notice
  the new version and reload.
* Exits after two hours without any request (an open tab polls, so it stays up
  while a tab is open).

Security: binds to 127.0.0.1 only; rejects requests whose Host header is not
127.0.0.1/localhost on our port (DNS rebinding); POSTs must be JSON and come
from our own Origin (CSRF). Writes use the same dry-run + confirmation-code
flow as the MCP tools, so nothing reaches Garmin without an explicit click.

Modules:
  version     the code version (a hash of the source files)
  app         PlannerApp: finding plans, showing one, binding the server
  garmin_api  endpoints that read from or write to Garmin
  edit_api    endpoints that change the plan file (all undo-able)
  handler     HTTP: guards, routes, the page
  run         the standalone program: serve, restart into new code, exit when idle
"""

from .app import DEFAULT_PORT, PlannerApp, open_browser
from .run import main, serve
from .version import CODE_VERSION, code_stamp

__all__ = ["CODE_VERSION", "DEFAULT_PORT", "PlannerApp", "code_stamp", "main", "open_browser", "serve"]
