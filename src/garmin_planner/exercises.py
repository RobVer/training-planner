"""Garmin strength-exercise catalog lookup (display name -> category/exercise).

Uses the catalog bundled with python-garminconnect. Isolated here so the
rest of the code does not depend on that library's module layout.
"""

from __future__ import annotations

import difflib

from garminconnect import exercises as _catalog


def resolve(name: str) -> dict[str, str] | None:
    """Exact (case-insensitive) display name -> {'name','category','exercise'}."""
    hit = _catalog.resolve(name)
    if hit:
        return hit
    lowered = name.strip().lower()
    for entry in _catalog.EXERCISES:
        if entry["name"].lower() == lowered:
            return entry
    return None


def suggest(name: str, n: int = 5) -> list[str]:
    names = [e["name"] for e in _catalog.EXERCISES]
    contains = [e["name"] for e in _catalog.find(name)][:n]
    close = difflib.get_close_matches(name, names, n=n, cutoff=0.6)
    return list(dict.fromkeys(close + contains))[:n]


def search(term: str, limit: int = 25) -> list[str]:
    return [e["name"] for e in _catalog.find(term)][:limit]


_BY_IDS: dict[tuple[str, str], str] = {}


def display_name(category: str | None, exercise: str | None) -> str | None:
    """Garmin ids -> display name ('BENCH_PRESS', 'BARBELL_BENCH_PRESS' -> 'Barbell Bench Press').
    Ids missing from the catalog become readable text; no category gives None."""
    if not category:
        return None
    if not _BY_IDS:
        _BY_IDS.update({(e["category"], e["exercise"]): e["name"] for e in _catalog.EXERCISES})
    return _BY_IDS.get((category, exercise)) or (exercise or category).replace("_", " ").capitalize()
