"""Planned vs. done: match recorded Garmin activities to the plan's sessions.

Rules (kept simple and predictable):

* An activity matches a session of the same sport on the same day only. (A workout done on
  another day doesn't count: move the workout in the plan to that day instead.)
* Each activity is used for at most one session; when there is a choice, the one
  whose duration is closest to the planned duration wins.
* Status per session up to today:
    ``done``    matched, and at least 80 % of the planned time (any length for
                sports the plan counts in sessions, like gym or yoga)
    ``partial`` matched, but shorter than that
    ``missed``  the day has passed and nothing matched
  Today's sessions without an activity get no status yet; future sessions none at all.
* A session marked ``completed`` in the plan (done but not recorded, e.g. gym) is ``done`` either way;
  ``manual`` is set when no activity backs it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from .mapping import estimated_seconds
from .plan import Plan, Session
from .sports import SPORTS

DONE_RATIO = 0.8


@dataclass
class Match:
    session: Session
    planned_s: int
    activity: dict[str, Any] | None
    status: str  # done | partial | missed
    shifted: bool = False
    manual: bool = False  # marked done by hand

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"status": self.status, "planned_s": self.planned_s}
        if self.manual:
            out["manual"] = True
        if self.activity is not None:
            a = self.activity
            out["activity"] = a
            out["shifted"] = self.shifted
            if self.planned_s:
                out["ratio"] = round(a.get("duration_s", 0) / self.planned_s, 2)
        return out


def _day(a: dict[str, Any]) -> str:
    return (a.get("date") or "")[:10]


def match_sessions(plan: Plan, activities: list[dict[str, Any]], today: date) -> dict[str, Match]:
    """Match summarized activities (see ``summarize_activity``) to sessions dated up to ``today``.
    Returns {session key: Match}; sessions without a status are left out."""
    sessions = sorted((s for s in plan.sessions if s.date <= today and not s.skipped), key=lambda s: s.date)
    planned = {s.key: estimated_seconds(plan, s) for s in sessions}
    used: set[int] = set()
    found: dict[str, tuple[dict[str, Any], bool]] = {}

    def pick(s: Session, day: str) -> int | None:
        options = [i for i, a in enumerate(activities)
                   if i not in used and a.get("sport") == s.sport and _day(a) == day]
        if not options:
            return None
        return min(options, key=lambda i: abs((activities[i].get("duration_s") or 0) - planned[s.key]))

    for s in sessions:  # same day only
        i = pick(s, s.date.isoformat())
        if i is not None:
            used.add(i)
            found[s.key] = (activities[i], False)

    out: dict[str, Match] = {}
    for s in sessions:
        if s.key in found:
            a, shifted = found[s.key]
            counted = SPORTS[s.sport].volume == "count"
            ok = counted or not planned[s.key] or (a.get("duration_s") or 0) >= DONE_RATIO * planned[s.key]
            out[s.key] = Match(s, planned[s.key], a, "done" if ok or s.completed else "partial", shifted)
        elif s.completed:
            out[s.key] = Match(s, planned[s.key], None, "done", manual=True)
        elif s.date < today:
            out[s.key] = Match(s, planned[s.key], None, "missed")
    return out


def progress_report(plan: Plan, activities: list[dict[str, Any]], today: date) -> dict[str, Any]:
    """JSON for the web app: per-session status plus which activity ids are linked to the plan."""
    matches = match_sessions(plan, activities, today)
    return {
        "today": today.isoformat(),
        "sessions": {k: m.as_dict() for k, m in matches.items()},
        "linked": {str(m.activity["id"]): k for k, m in matches.items()
                   if m.activity is not None and m.activity.get("id") is not None},
        # Everything recorded in the plan's period, planned or not, for the weekly load overview.
        "activities": [{"date": _day(a), "sport": a.get("sport"), "duration_s": a.get("duration_s") or 0,
                        "distance_m": a.get("distance_m") or 0} for a in activities],
    }
