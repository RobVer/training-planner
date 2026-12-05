"""Strength progress per lift: the weights and reps planned in the plan files, and the sets logged on the watch.

A point is one lift in one workout: its sets, the top set (heaviest, then most reps), the one-rep max that
top set implies (e1rm; Epley: weight x (1 + reps / 30), only for sets of 1-12 reps, where it means something)
and the estimated max (est_max): the best e1rm of the last MAX_WINDOW_DAYS. A light workout (a deload, a
taper) is not a test of strength, so it doesn't lower the estimated max; a decline that lasts longer does.
Where Garmin has logged sets for a lift on a day, those replace what was planned for it that day.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from .exercises import display_name
from .plan import ExerciseStep, Plan, RepeatStep

E1RM_MAX_REPS = 12
MAX_WINDOW_DAYS = 42


def _point(lift: str, day: str, source: str, sets: list[dict[str, Any]], **extra) -> dict[str, Any]:
    top = max(sets, key=lambda s: (s.get("kg") or 0, s.get("reps") or 0))
    e1rm = (round(top["kg"] * (1 + top["reps"] / 30), 1)
            if top.get("kg") and top.get("reps") and top["reps"] <= E1RM_MAX_REPS else None)
    return {"lift": lift, "date": day, "source": source, "sets": sets, "top_kg": top.get("kg"),
            "top_reps": top.get("reps"), "e1rm": e1rm, **extra}


def _exercise_steps(steps, times: int = 1):
    for st in steps:
        if isinstance(st, RepeatStep):
            yield from _exercise_steps(st.steps, times * st.count)
        elif isinstance(st, ExerciseStep):
            yield st, times


def planned_points(plan: Plan, file: str, *, before: date | None = None) -> list[dict[str, Any]]:
    """One point per lift per workout from a plan (only workouts dated before `before`, when given)."""
    out = []
    for s in plan.sessions:
        if s.skipped or (before is not None and s.date >= before):
            continue
        by_lift: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for st, times in _exercise_steps(s.steps):
            if st.reps is None:
                continue  # timed holds (planks, ...) aren't a weight x reps lift
            by_lift[st.exercise].extend({"reps": st.reps, "kg": st.weight_kg} for _ in range(st.sets * times))
        for lift, sets in by_lift.items():
            out.append(_point(lift, s.date.isoformat(), "planned", sets, key=s.key, title=s.title, plan=file))
    return out


def logged_points(activity: dict[str, Any], sets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One point per lift from the sets Garmin logged in a strength activity (weights come in grams)."""
    by_lift: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for st in sets:
        if st.get("setType") != "ACTIVE" or not st.get("repetitionCount"):
            continue
        ex = max(st.get("exercises") or [{}], key=lambda e: e.get("probability") or 0)
        lift = display_name(ex.get("category"), ex.get("name"))
        if lift is None:
            continue
        kg = round(st["weight"] / 1000 * 2) / 2 if st.get("weight") else None  # to the nearest 0.5 kg
        by_lift[lift].append({"reps": int(st["repetitionCount"]), "kg": kg})
    day = (activity.get("date") or "")[:10]
    return [_point(lift, day, "logged", s, activity_id=activity.get("id"), title=activity.get("name") or "")
            for lift, s in by_lift.items()]


def lifts(planned: list[dict[str, Any]], logged: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Points grouped per lift, oldest first; most-trained lifts first. A lift's unit is kg when any of its
    sets has a weight, else reps (pull-ups, push-ups, ...)."""
    have_log = {(p["lift"], p["date"]) for p in logged}
    points = [p for p in planned if (p["lift"], p["date"]) not in have_log] + logged
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in points:
        grouped[p["lift"]].append(p)
    out = []
    for lift, pts in grouped.items():
        pts.sort(key=lambda p: (p["date"], p["source"]))
        _estimated_max(pts)
        unit = "kg" if any(p["top_kg"] for p in pts) else "reps"
        out.append({"lift": lift, "unit": unit, "points": pts, "logged": sum(p["source"] == "logged" for p in pts)})
    # most-trained first; among equals the heaviest (the main lifts), then by name
    out.sort(key=lambda x: (-len(x["points"]), -max(p["top_kg"] or 0 for p in x["points"]), x["lift"]))
    return out


def _estimated_max(pts: list[dict[str, Any]]) -> None:
    """Set est_max on each point (sorted by date): the best e1rm from the MAX_WINDOW_DAYS up to and including it."""
    for i, p in enumerate(pts):
        since = (date.fromisoformat(p["date"]) - timedelta(days=MAX_WINDOW_DAYS - 1)).isoformat()
        window = [q["e1rm"] for q in pts[: i + 1] if q["e1rm"] is not None and q["date"] >= since]
        p["est_max"] = max(window) if window else None


# The big three, each with the variants that can stand in for it, in order of preference. The page shows the first one
# with any sessions and lets you pick another; each keeps its own name (a Romanian deadlift max isn't a deadlift max).
MAIN_LIFTS = (
    ("Squat", ("Barbell Back Squat", "Barbell Front Squat", "Barbell Box Squat", "Wide-stance Barbell Squat",
               "Barbell Hack Squat")),
    ("Bench press", ("Barbell Bench Press", "Close-grip Barbell Bench Press", "Wide-grip Barbell Bench Press",
                     "Incline Barbell Bench Press", "Smith Machine Bench Press", "Dumbbell Bench Press")),
    ("Deadlift", ("Barbell Deadlift", "Sumo Deadlift", "Trap-bar Deadlift", "Wide-grip Barbell Deadlift",
                  "Romanian Deadlift", "Barbell Straight-leg Deadlift")),
)


def main_lifts(all_lifts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Squat, bench press and deadlift, in that order: {"slot", "variants": [lifts with sessions, in order of
    preference]}. No variants: not in the plans yet (the page says so)."""
    by_name = {x["lift"]: x for x in all_lifts}
    return [{"slot": slot, "variants": [by_name[n] for n in names if n in by_name]} for slot, names in MAIN_LIFTS]
