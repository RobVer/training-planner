"""The planner page's source files.

``plan_view.html`` (the plan calendar) and ``live.js`` (the local app's live Garmin controls) are shells:
each part lives in its own file under ``view/`` or ``live/`` and is pulled in by an include line,
``/*@include view/calendar.js*/`` in CSS/JS or ``<!--@include view/body.html-->`` in HTML. The line is
replaced by the part's text as it is, so the page still comes out as one self-contained file (it also
works saved to disk, without the app) and the parts share one scope, exactly as before the split.
"""

from __future__ import annotations

import re
from importlib import resources

_INCLUDE = re.compile(r"^[ \t]*(?:/\*@include ([\w./-]+)\*/|<!--@include ([\w./-]+)-->)[ \t]*\r?\n", re.M)
SOURCE_SUFFIXES = (".html", ".js", ".css")  # what the app's code-change watcher hashes


def _read(rel: str) -> str:
    return resources.files(__name__).joinpath(*rel.split("/")).read_bytes().decode("utf-8").replace("\r\n", "\n")


def assemble(name: str) -> str:
    """The full text of a shell (``plan_view.html`` or ``live.js``) with every include line filled in."""

    def part(m: re.Match) -> str:
        rel = m.group(1) or m.group(2)
        try:
            text = _read(rel)
        except FileNotFoundError:
            raise FileNotFoundError(f"{name} includes {rel}, which is missing") from None
        if _INCLUDE.search(text):
            raise ValueError(f"{rel} has an include line; parts can't include other parts")
        return text if text.endswith("\n") or not text else text + "\n"

    return _INCLUDE.sub(part, _read(name))
