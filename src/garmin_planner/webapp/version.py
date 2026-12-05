"""The planner's code version: a hash of its source files, so a running app can tell when they changed."""

from __future__ import annotations

import hashlib
from pathlib import Path

from ..web import SOURCE_SUFFIXES

PKG_DIR = Path(__file__).parent.parent  # garmin_planner/


def code_stamp() -> str:
    """Hash of the planner's own source files (content, not timestamps), in every subpackage."""
    h = hashlib.sha1()
    files = [p for p in PKG_DIR.rglob("*")
             if p.suffix in (".py", *SOURCE_SUFFIXES) and "__pycache__" not in p.parts]
    for p in sorted(files):
        try:
            h.update(p.relative_to(PKG_DIR).as_posix().encode() + b"\0" + p.read_bytes())
        except OSError:
            continue
    return h.hexdigest()[:12]


CODE_VERSION = code_stamp()
RESTART_HINT = ("The planner's code was updated after this app started. It normally restarts itself within a few "
                "seconds; if this stays, run garmin-planner ui --stop and open the planner again.")
