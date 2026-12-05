"""Bring a plan in line with new thresholds (usually the ones stored in Garmin Connect).

* FTP: sets ``athlete.ftp_w``. Targets written as % FTP follow automatically (they are turned
  into watts when a workout is sent to Garmin); targets in fixed watts are left alone.
* Run paces: every pace target in a session from today on is scaled by new 5k time / old 5k time
  (both ends of each range, rounded to the second), and ``athlete.run_5k`` is set to the new time
  so the next adjustment starts from there. Heart-rate targets are left alone.

Past sessions are never changed. ``retarget_text`` only computes; the web app shows its preview
and writes the result after the user confirms.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date

from .plan import Plan, PlanError, RepeatStep, TimedStep, fmt_pace, parse_clock, parse_pace, parse_plan_text
from .plan_edit import edit_paths_text


def clock(seconds: int) -> str:
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def scale_pace(text: str, factor: float) -> str:
    """'5:30-6:00' scaled by factor (1.03 = 3 % slower), keeping the order as written."""
    parts = [p.strip() for p in str(text).split("-")]
    return "-".join(fmt_pace(round(parse_pace(p) * factor)) for p in parts)


@dataclass
class Retarget:
    wanted: list[tuple[tuple, object]] = field(default_factory=list)  # paths from the top of the plan
    groups: "OrderedDict[tuple[str, str, str], dict]" = field(default_factory=OrderedDict)
    sessions: set[str] = field(default_factory=set)

    def note(self, kind: str, old: str, new: str, session) -> None:
        g = self.groups.setdefault((kind, old, new), {"kind": kind, "old": old, "new": new, "steps": 0, "sessions": []})
        g["steps"] += 1
        if session.key not in g["sessions"]:
            g["sessions"].append(session.key)
        self.sessions.add(session.key)

    def summary(self) -> list[dict]:
        return [{**g, "sessions": len(g["sessions"])} for g in self.groups.values()]


def _walk_timed(steps, prefix=()):
    for i, st in enumerate(steps):
        if isinstance(st, RepeatStep):
            yield from _walk_timed(st.steps, (*prefix, i, "steps"))
        elif isinstance(st, TimedStep):
            yield (*prefix, i), st


def plan_retarget(plan: Plan, *, today: date, ftp_w: int | None = None,
                  pace_from: str | None = None, pace_to: str | None = None) -> Retarget:
    r = Retarget()
    future = [(i, s) for i, s in enumerate(plan.sessions) if s.date >= today]

    if ftp_w is not None:
        if not 50 <= ftp_w <= 600:
            raise PlanError(["FTP must be between 50 and 600 W"])
        old = plan.athlete.ftp_w
        if ftp_w != old:
            r.wanted.append((("athlete", "ftp_w"), ftp_w))
            for _, s in future:
                for _, st in _walk_timed(s.steps):
                    if st.target is not None and st.target.power_pct_ftp is not None:
                        lo, hi = sorted(float(x) for x in st.target.power_pct_ftp.split("-"))
                        was = f"{round((old or 0) * lo / 100)}-{round((old or 0) * hi / 100)} W" if old else "—"
                        r.note("power", f"{st.target.power_pct_ftp}% FTP: {was}",
                               f"{round(ftp_w * lo / 100)}-{round(ftp_w * hi / 100)} W", s)

    if pace_to is not None:
        if pace_from is None:
            raise PlanError(["say which 5k time this plan's paces were set for"])
        try:
            a, b = parse_clock(pace_from), parse_clock(pace_to)
        except ValueError as e:
            raise PlanError([str(e)]) from None
        for x in (a, b):
            if not 600 <= x <= 3600:
                raise PlanError(["5k times must be between 10:00 and 60:00"])
        if a != b:
            factor = b / a
            for i, s in future:
                for path, st in _walk_timed(s.steps):
                    if st.target is not None and st.target.pace is not None:
                        new = scale_pace(st.target.pace, factor)
                        if new != st.target.pace:
                            r.wanted.append((("sessions", i, "steps", *path, "target", "pace"), new))
                            r.note("pace", st.target.pace, new, s)
        if clock(b) != plan.athlete.run_5k:  # remember what the paces are now set for
            r.wanted.append((("athlete", "run_5k"), clock(b)))
    return r


def retarget_text(text: str, *, today: date, ftp_w: int | None = None, pace_from: str | None = None,
                  pace_to: str | None = None) -> tuple[str, Retarget]:
    """(new plan text, what changes). Raises PlanError when there is nothing to change or a value is invalid."""
    plan = parse_plan_text(text)
    r = plan_retarget(plan, today=today, ftp_w=ftp_w, pace_from=pace_from, pace_to=pace_to)
    if not r.wanted:
        raise PlanError(["nothing to change: the plan already uses these values"])
    new_text, _ = edit_paths_text(text, _with_athlete(text, r.wanted))
    return new_text, r


def _with_athlete(text: str, wanted):
    """If the file has no 'athlete' section yet, add it as one small mapping instead of key by key."""
    import yaml

    root = yaml.compose(text)
    has = any(getattr(k, "value", None) == "athlete" for k, _ in root.value)
    if has:
        return wanted
    athlete = {p[1]: v for p, v in wanted if p[0] == "athlete"}
    rest = [(p, v) for p, v in wanted if p[0] != "athlete"]
    return [*rest, (("athlete",), athlete)] if athlete else rest
