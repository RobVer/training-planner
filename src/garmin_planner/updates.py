"""Is there a newer release of the Claude Desktop extension? Checked against GitHub at most once a day.

The only request is GitHub's public "latest release" endpoint for the public repo, with a generic User-Agent; nothing
about the user or their training is sent. Any failure (offline, rate limit) just means "no notice". Switched off with
$GARMIN_PLANNER_UPDATE_CHECK=false (the extension's "Check for updates" setting).
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.request
from importlib import metadata
from pathlib import Path
from typing import Any

from .config import Settings

log = logging.getLogger(__name__)

REPO = "RobVer/training-planner"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases/latest"
CHECK_EVERY_S = 24 * 3600
TIMEOUT_S = 4.0
ENV = "GARMIN_PLANNER_UPDATE_CHECK"


def current_version() -> str:
    try:
        return metadata.version("garmin-planner")
    except metadata.PackageNotFoundError:  # running from a source tree that isn't installed
        text = (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
        return m.group(1) if m else "0"


def _parts(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v.lstrip("vV").split("-")[0])[:3]) or (0,)


def enabled() -> bool:
    v = (os.environ.get(ENV) or "").strip().lower()
    return v not in ("false", "0", "no", "off")


def _fetch() -> dict[str, Any] | None:
    req = urllib.request.Request(API, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "training-planner-update-check"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:  # noqa: S310 - fixed https URL
        data = json.loads(r.read().decode("utf-8"))
    tag = str(data.get("tag_name") or "")
    if not tag:
        return None
    asset = next((a.get("browser_download_url") for a in data.get("assets") or []
                  if str(a.get("name", "")).endswith(".mcpb")), None)
    return {"latest": tag.lstrip("vV"), "page": data.get("html_url") or RELEASES, "download": asset}


def check(settings: Settings, *, now: float | None = None, fetch=_fetch) -> dict[str, Any] | None:
    """{"current", "latest", "page", "download"} when a newer release exists, else None. Uses a cached answer
    (update.json in the config folder) if it is less than CHECK_EVERY_S old."""
    if not enabled():
        return None
    now = time.time() if now is None else now
    cache = settings.home / "update.json"
    try:
        cached = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cached = None
    if cached is None or now - float(cached.get("checked", 0)) > CHECK_EVERY_S:
        try:
            got = fetch()
        except Exception as e:  # noqa: BLE001 - offline, rate-limited, odd answer: no notice, try again tomorrow
            log.info("Update check failed: %s", e)
            got = None
        cached = {"checked": now, "release": got}
        try:
            cache.write_text(json.dumps(cached), encoding="utf-8")
        except OSError:
            pass
    rel = cached.get("release")
    current = current_version()
    if not rel or _parts(rel["latest"]) <= _parts(current):
        return None
    return {"current": current, **rel}


def notice(info: dict[str, Any]) -> str:
    """The update in words, for Claude to pass on."""
    return (f"Update available: Training Planner {info['latest']} (installed: {info['current']}). Download it from "
            f"{info['page']}, close the planner tabs (or click Stop the planner in its update notice), then install "
            f"it over this one in Claude Desktop (Settings > Desktop app > Extensions > Advanced settings > Install "
            f"Extension); settings and plans are kept. If Windows says EPERM / operation not permitted, the planner "
            f"is still running: wait a few minutes or restart the computer, then install again.")
