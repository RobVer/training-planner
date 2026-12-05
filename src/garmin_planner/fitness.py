"""Fitness, fatigue and form over time (the "performance management" chart), on Garmin's training-load scale.

* Past days: the training load Garmin gave each activity.
* Planned workouts: an estimate. Each step counts as hours x 100 x intensity^3, where intensity is the step's
  target as a fraction of threshold (power / FTP, speed / threshold speed, heart rate / threshold heart rate).
  That number is scaled per sport so that the same formula, applied to your past activities (their duration and
  average power, pace or heart rate), matches what Garmin gave them. The cube fits Garmin's load better than
  the square TrainingPeaks uses (its load comes from EPOC, which climbs steeply with intensity).
* Fitness: 42-day exponentially weighted average of daily load. Fatigue: the same over 7 days.
  Form: yesterday's fitness minus yesterday's fatigue (how fresh you are this morning).
  All three are given per week (x 7), Garmin's scale: fitness then lines up with Garmin's "chronic load".

Watches that don't record Garmin's training load (some entry-level models), and single activities without one, get
the same formula for their past activities, with a typical scale per sport (TYPICAL_SCALE) where there is no
Garmin load to scale by. Past and plan then share one scale, so the curves still mean something; the result says
how much was estimated.

A sport with too little history (fewer than MIN_CALIBRATION activities) is left out of the planned part and
reported, rather than guessed: e.g. gym sessions when none are recorded on Garmin.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .export import SWIM_LEVEL, _seconds
from .plan import ExerciseStep, Plan, RepeatStep, Session, parse_duration
from .progress import match_sessions
from .sports import SPORTS

EXPONENT = 3
FITNESS_DAYS, FATIGUE_DAYS = 42, 7
MIN_CALIBRATION = 3
MIN_ACTIVITY_S = 600  # shorter activities are too noisy to scale with
HISTORY_DAYS = 180  # read from Garmin; the first weeks only warm the averages up
SHOW_PAST_DAYS = 56  # shown before today (8 weeks, like the Activities trend)
SHOW_AHEAD_DAYS = 14  # shown after today at least (else up to the plan's end)

# Intensity (fraction of threshold) of a step without a target, by step type.
NO_TARGET = {"warmup": 0.7, "cooldown": 0.68, "recovery": 0.65, "rest": 0.45, "interval": 0.8}
# Zone middles as a fraction of FTP (Garmin's 7 power zones) and of threshold heart rate (5 zones).
POWER_ZONE = {1: 0.45, 2: 0.65, 3: 0.83, 4: 0.98, 5: 1.13, 6: 1.35, 7: 1.6}
HR_ZONE = {1: 0.68, 2: 0.8, 3: 0.89, 4: 0.96, 5: 1.03}
EXERCISE = 0.6  # gym work, while lifting
# Scale for sports with history but no Garmin load to scale by: typical values of load / formula on watches that
# record load (cube formula). The absolute level matters little: past and plan use the same one.
TYPICAL_SCALE = {"running": 2.5, "cycling": 1.8}
TYPICAL_OTHER = 2.0
NO_INTENSITY = 0.7  # an activity without pace, power or heart rate: a steady, moderate effort


@dataclass(frozen=True)
class Ref:
    """Thresholds used on both sides (history and plan), so any error in them cancels out in the scaling."""
    ftp_w: float | None = None
    threshold_speed: float | None = None  # m/s
    threshold_hr: float | None = None
    hr_zones: tuple[tuple[float, float], ...] = ()  # Garmin's, low-high bpm per zone

    def as_dict(self) -> dict[str, Any]:
        return {"ftp_w": self.ftp_w, "threshold_pace_s": round(1000 / self.threshold_speed) if self.threshold_speed else None,
                "threshold_hr": self.threshold_hr}


def reference(plan: Plan, garmin: dict[str, Any] | None) -> Ref:
    """The plan's thresholds where it has them, else Garmin's."""
    g, a = garmin or {}, plan.athlete
    pace_s = a.threshold_pace_s or g.get("lt_pace_s")
    zones = tuple((float(lo), float(hi)) for lo, hi in (g.get("hr_zones") or []) if lo and hi)
    return Ref(ftp_w=a.ftp_w or g.get("ftp_w"), threshold_speed=1000 / pace_s if pace_s else None,
               threshold_hr=a.threshold_hr or g.get("lt_hr"), hr_zones=zones)


def _raw(seconds: float, intensity: float) -> float:
    return seconds / 3600 * 100 * intensity ** EXPONENT


# ---------------------------------------------------------------------------- history: Garmin's load, and scaling


def activity_intensity(a: dict[str, Any], ref: Ref) -> tuple[float, str] | None:
    """(intensity, what it is based on) for a summarized activity, or None when there is nothing to go on."""
    if a.get("sport") == "cycling" and ref.ftp_w and (a.get("norm_power_w") or a.get("avg_power_w")):
        return (a.get("norm_power_w") or a["avg_power_w"]) / ref.ftp_w, "power"
    if a.get("sport") == "running" and ref.threshold_speed and a.get("pace_s_per_km"):
        return 1000 / a["pace_s_per_km"] / ref.threshold_speed, "pace"
    if ref.threshold_hr and a.get("avg_hr"):
        return a["avg_hr"] / ref.threshold_hr, "hr"
    return None


def calibrate(activities: list[dict[str, Any]], ref: Ref) -> dict[tuple[str, str], tuple[float, int]]:
    """{(sport, basis): (scale, number of activities)}; basis "any" pools all of a sport's activities."""
    ratios: dict[tuple[str, str], list[float]] = defaultdict(list)
    for a in activities:
        load, secs = a.get("training_load"), a.get("duration_s") or 0
        got = activity_intensity(a, ref)
        if not load or secs < MIN_ACTIVITY_S or got is None or got[0] <= 0.2:
            continue
        r = load / _raw(secs, got[0])
        ratios[(a["sport"], got[1])].append(r)
        ratios[(a["sport"], "any")].append(r)
    return {k: (statistics.median(v), len(v)) for k, v in ratios.items() if len(v) >= MIN_CALIBRATION}


def with_typical(scale: dict[tuple[str, str], tuple[float, int]], activities: list[dict[str, Any]]
                 ) -> tuple[dict[tuple[str, str], tuple[float, int]], list[str]]:
    """The scale plus a typical one for each sport that has enough history but no Garmin load to scale by.
    Returns (scale, the sports that got a typical scale)."""
    counts = Counter(a.get("sport") for a in activities if (a.get("duration_s") or 0) >= MIN_ACTIVITY_S)
    out, typical = dict(scale), []
    for sport, n in counts.items():
        if sport and n >= MIN_CALIBRATION and (sport, "any") not in scale:
            out[(sport, "any")] = (TYPICAL_SCALE.get(sport, TYPICAL_OTHER), n)
            typical.append(sport)
    return out, sorted(typical)


def activity_load(a: dict[str, Any], ref: Ref, scale: dict[tuple[str, str], tuple[float, int]]) -> tuple[float, bool] | None:
    """(load, estimated?) of a past activity: Garmin's when the watch recorded one, else the formula on the same
    scale. None when its sport can't be scaled."""
    if a.get("training_load"):
        return a["training_load"], False
    secs = a.get("duration_s") or 0
    got = activity_intensity(a, ref)
    intensity, basis = got if got else (NO_INTENSITY, "any")
    k = scale.get((a.get("sport"), basis)) or scale.get((a.get("sport"), "any"))
    if k is None or not secs:
        return None
    return k[0] * _raw(secs, intensity), True


# ---------------------------------------------------------------------------- planned workouts


def _step_intensity(plan: Plan, step, ref: Ref) -> tuple[float, str]:
    if step.target is None:
        return NO_TARGET.get(step.type, 0.75), "none"
    t = step.target.resolve(plan.athlete)
    mid = (t.low + t.high) / 2 if t.low is not None and t.high is not None else None
    if t.kind == "power" and ref.ftp_w:
        return mid / ref.ftp_w, "power"
    if t.kind == "power_zone":
        return POWER_ZONE.get(t.zone, 0.75), "power"
    if t.kind == "pace" and ref.threshold_speed:
        return mid / ref.threshold_speed, "pace"
    if t.kind == "hr" and ref.threshold_hr:
        return mid / ref.threshold_hr, "hr"
    if t.kind == "hr_zone":
        if ref.threshold_hr and len(ref.hr_zones) >= t.zone:
            lo, hi = ref.hr_zones[t.zone - 1]
            return (lo + hi) / 2 / ref.threshold_hr, "hr"
        return HR_ZONE.get(t.zone, 0.8), "hr"
    if t.kind == "swim_intensity":
        return 0.55 + 0.5 * SWIM_LEVEL.get(t.zone, 0.5), "none"
    if t.kind == "css_offset":
        return max(0.5, 1 - t.low / 100), "none"
    return NO_TARGET.get(step.type, 0.75), "none"


def _session_raw(plan: Plan, sport: str, steps, ref: Ref, out: dict[str, float]) -> None:
    """Add each step's hours x 100 x intensity^3 to out[basis], repeats counted out."""
    for step in steps:
        if isinstance(step, RepeatStep):
            inner: dict[str, float] = defaultdict(float)
            _session_raw(plan, sport, step.steps, ref, inner)
            last = step.steps[-1]
            for k, v in inner.items():
                out[k] += v * step.count
            if step.skip_last_rest and not isinstance(last, (RepeatStep, ExerciseStep)) and last.type in ("recovery", "rest"):
                i, basis = _step_intensity(plan, last, ref)
                out[basis] -= _raw(_seconds(plan, sport, last), i)
        elif isinstance(step, ExerciseStep):
            work = step.reps * 4 if step.reps is not None else parse_duration(step.duration)
            out["none"] += _raw(step.sets * (work + 20), EXERCISE) + _raw((step.sets - 1) * parse_duration(step.rest), 0.45)
        else:
            i, basis = _step_intensity(plan, step, ref)
            out[basis] += _raw(_seconds(plan, sport, step), i)


INTENSE = 0.9  # a step at this fraction of threshold or above is hard work (tempo/threshold and up)


def intense_seconds(plan: Plan, sport: str, steps, ref: Ref) -> float:
    """Seconds of a workout at INTENSE x threshold or above, repeats counted out (warm-up and cool-down never count)."""
    total = 0.0
    for step in steps:
        if isinstance(step, RepeatStep):
            total += step.count * intense_seconds(plan, sport, step.steps, ref)
        elif not isinstance(step, ExerciseStep) and step.type == "interval" and step.target is not None:
            i, _ = _step_intensity(plan, step, ref)
            if i >= INTENSE:
                total += _seconds(plan, sport, step)
    return total


EASY_BELOW = 0.85  # the 80/20 split: below this fraction of threshold is easy; tempo, sweet spot and up are not


def intensity_split(plan: Plan, ref: Ref, sessions=None) -> dict[str, float]:
    """Seconds of endurance work (gym left out) that is easy (< EASY_BELOW x threshold), hard (at or above), or
    unknown (a target the thresholds can't place, e.g. a pace without a threshold pace). Warm-up, cool-down,
    recovery and rest without a target count as easy."""
    out = {"easy": 0.0, "hard": 0.0, "unknown": 0.0}

    def walk(sport: str, steps, times: int) -> None:
        for step in steps:
            if isinstance(step, RepeatStep):
                walk(sport, step.steps, times * step.count)
            elif not isinstance(step, ExerciseStep):
                secs = _seconds(plan, sport, step) * times
                if step.target is None:
                    out["unknown" if step.type == "interval" else "easy"] += secs
                    continue
                i, basis = _step_intensity(plan, step, ref)
                out["unknown" if basis == "none" else "easy" if i < EASY_BELOW else "hard"] += secs

    for s in sessions if sessions is not None else plan.sessions:
        if not s.skipped and s.sport != "strength" and SPORTS[s.sport].volume != "count":
            walk(s.sport, s.steps, 1)
    return out


PRIMARY = {"cycling": "power", "running": "pace"}


def planned_load(plan: Plan, session: Session, ref: Ref, scale: dict[tuple[str, str], tuple[float, int]]) -> float | None:
    """Estimated Garmin training load of one planned workout; None when its sport can't be scaled."""
    raw: dict[str, float] = defaultdict(float)
    _session_raw(plan, session.sport, session.steps, ref, raw)
    total = 0.0
    for basis, v in raw.items():
        # steps without a target count like the sport's usual basis
        key = (session.sport, PRIMARY.get(session.sport, "hr") if basis == "none" else basis)
        k = scale.get(key) or scale.get((session.sport, "any"))
        if k is None:
            return None
        total += k[0] * v
    return max(0.0, total)


# ---------------------------------------------------------------------------- the series


def fitness_series(plan: Plan, activities: list[dict[str, Any]], today: date, garmin_thresholds: dict | None) -> dict[str, Any]:
    """Daily done / planned load with fitness, fatigue and form, from SHOW_PAST_DAYS ago to the plan's end.

    `activities` are summarized activities (summarize_activity) covering at least the last HISTORY_DAYS."""
    ref = reference(plan, garmin_thresholds)
    scale, typical = with_typical(calibrate(activities, ref), activities)
    start = today - timedelta(days=HISTORY_DAYS)
    end = max(plan.end_date, today + timedelta(days=SHOW_AHEAD_DAYS))

    done: dict[date, float] = defaultdict(float)
    counted = estimated = 0
    for a in activities:
        try:
            d = date.fromisoformat((a.get("date") or "")[:10])
        except ValueError:
            continue
        got = activity_load(a, ref, scale) if start <= d <= today else None
        if got is not None:
            done[d] += got[0]
            counted += 1
            estimated += got[1]

    matched = match_sessions(plan, activities, today)  # today's workouts that are done count as done
    planned: dict[date, float] = defaultdict(float)
    sessions, left_out = [], set()
    for s in plan.sessions:
        if s.skipped or s.date < today or (s.date == today and s.key in matched):
            continue
        load = planned_load(plan, s, ref, scale)
        if load is None:
            left_out.add(s.sport)
        else:
            planned[s.date] += load
        sessions.append({"key": s.key, "date": s.date.isoformat(), "sport": s.sport, "title": s.title,
                         "load": None if load is None else round(load),
                         "intense_s": round(intense_seconds(plan, s.sport, s.steps, ref))})

    # Start the averages from the first weeks' real average, not zero, so they need less warming up.
    first = [done.get(start + timedelta(days=i), 0.0) for i in range(FITNESS_DAYS)]
    fit, fat = sum(first) / FITNESS_DAYS, sum(first[:FATIGUE_DAYS]) / FATIGUE_DAYS
    show_from = today - timedelta(days=SHOW_PAST_DAYS)
    days = []
    d = start
    while d <= end:
        form = fit - fat  # this morning: from yesterday's values
        load_done, load_plan = done.get(d, 0.0), planned.get(d, 0.0)
        fit += (load_done + load_plan - fit) / FITNESS_DAYS
        fat += (load_done + load_plan - fat) / FATIGUE_DAYS
        if d >= show_from:
            days.append({"date": d.isoformat(), "done": round(load_done), "planned": round(load_plan),
                         "fitness": round(fit * 7), "fatigue": round(fat * 7), "form": round(form * 7)})
        d += timedelta(days=1)

    sports = sorted({s for s, _ in scale})
    source = "garmin" if not estimated else "estimated" if estimated == counted else "mixed"
    return {"today": today.isoformat(), "days": days, "sessions": sessions, "left_out": sorted(left_out),
            "load_source": source, "estimated_activities": estimated, "typical": typical,
            "scale": {s: {"basis": b, "per_unit": round(k, 2), "activities": n}
                      for (s, b), (k, n) in sorted(scale.items()) if b == "any" and s in sports},
            "thresholds": ref.as_dict(), "history_from": start.isoformat()}
