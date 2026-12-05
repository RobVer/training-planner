"""Planned vs. actual per interval: line a done workout's laps up with the plan's interval steps.

Workouts sent by this tool are structured, so the watch records one or more laps per workout step,
tagged with the step (``wktStepIndex``) and its intensity (WARMUP / INTERVAL or ACTIVE / RECOVERY /
REST / COOLDOWN). Consecutive laps of the same step (e.g. auto-laps every km) are merged, then the
k-th work step done is compared with the k-th ``interval`` step of the plan (repeats expanded).
"""

from __future__ import annotations

from typing import Any

from .plan import RepeatStep, Session, TimedStep, fmt_pace

WORK = {"INTERVAL", "ACTIVE"}
PACE_TOL = 0.02   # 2 %: within the target range give or take a couple of seconds per km
POWER_TOL = 0.03  # 3 %
HR_TOL = 0.02


def planned_intervals(session: Session, athlete) -> list[dict[str, Any]]:
    """The plan's interval steps in the order they are done (repeats expanded)."""
    out: list[dict[str, Any]] = []

    def walk(steps):
        for st in steps:
            if isinstance(st, RepeatStep):
                for _ in range(st.count):
                    walk(st.steps)
            elif isinstance(st, TimedStep) and st.type == "interval":
                amount = st.distance if st.distance is not None else st.duration
                try:
                    tgt = st.target.resolve(athlete) if st.target else None
                except ValueError:
                    tgt = None
                out.append({"amount": str(amount) if amount is not None else "lap button", "target": tgt})

    walk(session.steps)
    return out


def merge_laps(laps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge consecutive laps that belong to the same workout step; time-weighted HR and power."""
    groups: list[dict[str, Any]] = []
    for lap in laps:
        key = (lap.get("wktStepIndex"), lap.get("intensityType"))
        dur = float(lap.get("duration") or 0)
        if groups and groups[-1]["key"] == key and key[0] is not None:
            g = groups[-1]
        else:
            g = {"key": key, "step": key[0], "intensity": lap.get("intensityType"), "duration_s": 0.0, "distance_m": 0.0,
                 "_hr": 0.0, "_hr_t": 0.0, "_pw": 0.0, "_pw_t": 0.0}
            groups.append(g)
        g["duration_s"] += dur
        g["distance_m"] += float(lap.get("distance") or 0)
        if lap.get("averageHR"):
            g["_hr"] += lap["averageHR"] * dur
            g["_hr_t"] += dur
        if lap.get("averagePower") is not None:
            g["_pw"] += lap["averagePower"] * dur
            g["_pw_t"] += dur
    for g in groups:
        g["hr"] = round(g["_hr"] / g["_hr_t"]) if g["_hr_t"] else None
        g["power_w"] = round(g["_pw"] / g["_pw_t"]) if g["_pw_t"] else None
        g["pace_s_km"] = round(g["duration_s"] / g["distance_m"] * 1000, 1) if g["distance_m"] > 0 else None
        for k in ("key", "_hr", "_hr_t", "_pw", "_pw_t"):
            del g[k]
    return groups


def _verdict(target, g: dict[str, Any]) -> tuple[str | None, str | None]:
    """(verdict, actual label) for one interval: on / fast / slow / over / under, or None if not checkable."""
    if target is None:
        return None, None
    if target.kind == "pace" and g["pace_s_km"]:
        speed = 1000 / g["pace_s_km"]
        label = f"{fmt_pace(g['pace_s_km'])} /km"
        if speed > target.high * (1 + PACE_TOL):
            return "fast", label
        if speed < target.low * (1 - PACE_TOL):
            return "slow", label
        return "on", label
    if target.kind == "power" and g["power_w"] is not None:
        label = f"{g['power_w']} W"
        if g["power_w"] > target.high * (1 + POWER_TOL):
            return "over", label
        if g["power_w"] < target.low * (1 - POWER_TOL):
            return "under", label
        return "on", label
    if target.kind == "hr" and g["hr"]:
        label = f"{g['hr']} bpm"
        if g["hr"] > target.high * (1 + HR_TOL):
            return "over", label
        if g["hr"] < target.low * (1 - HR_TOL):
            return "under", label
        return "on", label
    return None, None


def compare(session: Session, athlete, laps: list[dict[str, Any]]) -> dict[str, Any]:
    plan = planned_intervals(session, athlete)
    # Only laps tied to a workout step count: a free run's auto-laps are "ACTIVE" too, but have no step.
    done = [g for g in merge_laps(laps) if g["intensity"] in WORK and g["step"] is not None]
    if not plan:
        return {"reps": [], "note": "This workout has no interval steps to compare."}
    if not done:
        return {"reps": [], "note": "This activity has no workout steps recorded (it was not done as the structured "
                                    "workout from the watch), so its laps can't be matched to the intervals."}
    reps = []
    for i, (p, g) in enumerate(zip(plan, done), start=1):
        verdict, actual = _verdict(p["target"], g)
        reps.append({"n": i, "amount": p["amount"], "target": p["target"].label if p["target"] else None,
                     "actual": actual, "verdict": verdict, "duration_s": round(g["duration_s"]),
                     "distance_m": round(g["distance_m"]), "pace_s_km": g["pace_s_km"], "power_w": g["power_w"], "hr": g["hr"]})
    note = None
    if len(done) != len(plan):
        note = f"The plan has {len(plan)} intervals and the activity {len(done)}; the first {len(reps)} are compared."
    return {"reps": reps, "note": note}
