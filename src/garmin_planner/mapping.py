"""Map plan sessions to Garmin Connect workout JSON, and render previews.

The JSON mirrors what the Garmin Connect web editor sends (and what
python-garminconnect's typed workout models produce): step/condition/target
type ids, pace targets in m/s with the slow end as ``targetValueOne``, custom
HR ranges in bpm, custom power ranges in watts, strength exercises as
``category``/``exerciseName`` with a REPS end condition.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from . import exercises
from .plan import (
    ExerciseStep,
    Plan,
    RepeatStep,
    ResolvedTarget,
    Session,
    TimedStep,
    WEEKDAYS,
    fmt_distance,
    fmt_duration,
    parse_distance,
    parse_duration,
    pool_length,
)
from .sports import (
    DEFAULT_SWIM_S_PER_100M,
    POOL_METERS,
    SPORTS,
    SWIM_EQUIPMENT,
    SWIM_INTENSITY,
    SWIM_STROKES,
)

SPORT = {k: {"sportTypeId": s.garmin_id, "sportTypeKey": s.garmin_key, "displayOrder": s.display_order}
         for k, s in SPORTS.items()}
STEP_TYPE = {
    "warmup": (1, 1), "cooldown": (2, 2), "interval": (3, 3),
    "recovery": (4, 4), "rest": (5, 5), "repeat": (6, 6),
}
CONDITION = {
    "lap.button": (1, 1), "time": (2, 2), "distance": (3, 3),
    "iterations": (7, 7), "fixed.rest": (8, 8), "reps": (10, 10),
}
TARGET = {
    "no.target": (1, 1), "power.zone": (2, 2), "heart.rate.zone": (4, 4), "pace.zone": (6, 6),
    "swim.css.offset": (17, 17), "swim.instruction": (18, 18),
}
DEFAULT_RUN_PACE_S_PER_KM = 330  # used only to estimate duration of distance steps
DEFAULT_RIDE_SPEED_MPS = 8.3
# Swim estimate: seconds per 100 m relative to CSS, by intensity (rough, for display only).
SWIM_INTENSITY_OFFSET = {
    "recovery": 20, "very_easy": 15, "easy": 10, "moderate": 5, "hard": 0, "very_hard": -3,
    "all_out": -6, "fast": -3, "ascend": 3, "descend": 3,
}
_INTENSITY_BY_ID = {v: k for k, v in SWIM_INTENSITY.items()}
MANAGED_MARKER = "garmin-planner"


def _step_type(key: str) -> dict:
    i, d = STEP_TYPE[key]
    return {"stepTypeId": i, "stepTypeKey": key, "displayOrder": d}


def _condition(key: str) -> dict:
    i, d = CONDITION[key]
    return {"conditionTypeId": i, "conditionTypeKey": key, "displayOrder": d, "displayable": key != "iterations"}


def _target_type(key: str) -> dict:
    i, d = TARGET[key]
    return {"workoutTargetTypeId": i, "workoutTargetTypeKey": key, "displayOrder": d}


def _target_fields(t: ResolvedTarget | None) -> dict[str, Any]:
    if t is None:
        return {"targetType": _target_type("no.target")}
    if t.kind == "pace":
        return {"targetType": _target_type("pace.zone"), "targetValueOne": round(t.low, 4), "targetValueTwo": round(t.high, 4)}
    if t.kind == "hr":
        return {"targetType": _target_type("heart.rate.zone"), "targetValueOne": t.low, "targetValueTwo": t.high}
    if t.kind == "hr_zone":
        return {"targetType": _target_type("heart.rate.zone"), "zoneNumber": t.zone}
    if t.kind == "power":
        return {"targetType": _target_type("power.zone"), "targetValueOne": t.low, "targetValueTwo": t.high}
    if t.kind == "power_zone":
        return {"targetType": _target_type("power.zone"), "zoneNumber": t.zone}
    # Swim targets are secondary targets in Garmin's format (as the web editor stores them).
    if t.kind == "swim_intensity":
        return {"targetType": _target_type("no.target"),
                "secondaryTargetType": _target_type("swim.instruction"), "secondaryTargetValueOne": float(t.zone)}
    if t.kind == "css_offset":
        return {"targetType": _target_type("no.target"),
                "secondaryTargetType": _target_type("swim.css.offset"),
                "secondaryTargetValueOne": float(t.low), "secondaryTargetValueTwo": 0.0}
    raise ValueError(f"unsupported target kind {t.kind}")


def _swim_fields(step: TimedStep) -> dict[str, Any]:
    """strokeType/equipmentType, present on every swim step (0/null when unset), as Garmin stores them."""
    stroke = SWIM_STROKES.get((step.stroke or "").strip().lower())
    equip = (step.equipment or "").strip().lower()
    eid = SWIM_EQUIPMENT.get(equip)
    return {
        "strokeType": {"strokeTypeId": stroke[0], "strokeTypeKey": stroke[1], "displayOrder": stroke[0]} if stroke
        else {"strokeTypeId": 0, "strokeTypeKey": None, "displayOrder": 0},
        "equipmentType": {"equipmentTypeId": eid, "equipmentTypeKey": equip, "displayOrder": eid} if eid
        else {"equipmentTypeId": 0, "equipmentTypeKey": None, "displayOrder": 0},
    }


def swim_seconds_per_100m(plan: Plan, target: ResolvedTarget | None) -> float:
    css = plan.athlete.swim_css_s or DEFAULT_SWIM_S_PER_100M
    if target is None:
        return css + 10
    if target.kind == "css_offset":
        return css + target.low
    if target.kind == "swim_intensity":
        return css + SWIM_INTENSITY_OFFSET.get(_INTENSITY_BY_ID.get(target.zone, ""), 5)
    return css + 5


class _Builder:
    def __init__(self, plan: Plan, session: Session):
        self.plan = plan
        self.session = session
        self.order = 0
        self.est_seconds = 0.0
        self.est_meters = 0.0
        self.swim = session.sport == "swimming"

    def next_order(self) -> int:
        self.order += 1
        return self.order

    def steps(self, steps, multiplier: int = 1) -> list[dict]:
        out = []
        for step in steps:
            if isinstance(step, RepeatStep):
                out.append(self.repeat(step, multiplier))
            elif isinstance(step, ExerciseStep):
                out.append(self.exercise(step, multiplier))
            else:
                out.append(self.timed(step, multiplier))
        return out

    def _estimate(self, step: TimedStep, target: ResolvedTarget | None) -> float:
        if step.duration is not None:
            return parse_duration(step.duration)
        if step.distance is not None:
            meters = parse_distance(step.distance)
            if self.swim:
                return meters / 100 * swim_seconds_per_100m(self.plan, target)
            if target and target.kind == "pace":
                return meters / ((target.low + target.high) / 2)
            if self.session.sport == "running":
                return meters / 1000 * DEFAULT_RUN_PACE_S_PER_KM
            return meters / DEFAULT_RIDE_SPEED_MPS
        return 60.0  # lap button: rough guess

    def timed(self, step: TimedStep, multiplier: int) -> dict:
        target = step.target.resolve(self.plan.athlete) if step.target else None
        d: dict[str, Any] = {
            "type": "ExecutableStepDTO",
            "stepOrder": self.next_order(),
            "stepType": _step_type(step.type),
        }
        if step.duration is not None:
            # Swim rest at the wall is a "fixed rest" in Garmin's format.
            d["endCondition"] = _condition("fixed.rest" if self.swim and step.type == "rest" else "time")
            d["endConditionValue"] = float(parse_duration(step.duration))
        elif step.distance is not None:
            d["endCondition"] = _condition("distance")
            d["endConditionValue"] = float(parse_distance(step.distance))
            self.est_meters += parse_distance(step.distance) * multiplier
        else:
            d["endCondition"] = _condition("lap.button")
        d.update(_target_fields(target))
        if self.swim:
            d.update(_swim_fields(step))
        if step.note:
            d["description"] = step.note
        self.est_seconds += self._estimate(step, target) * multiplier
        return d

    def repeat(self, step: RepeatStep, multiplier: int) -> dict:
        order = self.next_order()
        children = self.steps(step.steps, multiplier * step.count)
        d = {
            "type": "RepeatGroupDTO",
            "stepOrder": order,
            "stepType": _step_type("repeat"),
            "numberOfIterations": step.count,
            "endCondition": _condition("iterations"),
            "endConditionValue": float(step.count),
            "smartRepeat": False,
            "workoutSteps": children,
        }
        if step.skip_last_rest:
            d["skipLastRestStep"] = True
        return d

    def exercise(self, step: ExerciseStep, multiplier: int) -> dict:
        entry = exercises.resolve(step.exercise)
        if entry is None:
            raise ValueError(f"unknown exercise {step.exercise!r}")
        order = self.next_order()
        ex: dict[str, Any] = {
            "type": "ExecutableStepDTO",
            "stepOrder": self.next_order(),
            "stepType": _step_type("interval"),
            "category": entry["category"],
            "exerciseName": entry["exercise"],
            **_target_fields(None),
        }
        if step.reps is not None:
            ex["endCondition"] = _condition("reps")
            ex["endConditionValue"] = float(step.reps)
            work = step.reps * 4  # ~4 s per rep, for the duration estimate only
        else:
            ex["endCondition"] = _condition("time")
            ex["endConditionValue"] = float(parse_duration(step.duration))
            work = parse_duration(step.duration)
        if step.weight_kg is not None:
            ex["weightValue"] = float(step.weight_kg) * 1000.0  # Garmin stores grams
            ex["weightUnit"] = {"unitId": 8, "unitKey": "kilogram", "factor": 1000.0}
        # Garmin has no RPE field for strength, so the effort goes in front of the step's text on the watch
        text = " · ".join(x for x in (step.rpe_text, step.note) if x)
        if text:
            ex["description"] = text
        rest_s = parse_duration(step.rest)
        rest = {
            "type": "ExecutableStepDTO",
            "stepOrder": self.next_order(),
            "stepType": _step_type("rest"),
            "endCondition": _condition("time"),
            "endConditionValue": float(rest_s),
            **_target_fields(None),
        }
        self.est_seconds += (work + rest_s) * step.sets * multiplier
        return {
            "type": "RepeatGroupDTO",
            "stepOrder": order,
            "stepType": _step_type("repeat"),
            "numberOfIterations": step.sets,
            "endCondition": _condition("iterations"),
            "endConditionValue": float(step.sets),
            "smartRepeat": False,
            "workoutSteps": [ex, rest],
        }


def content_hash(plan: Plan, session: Session) -> str:
    """Stable hash of everything that ends up in Garmin for this session."""
    payload = build_workout(plan, session, with_marker=False)
    blob = json.dumps({"date": session.date.isoformat(), "workout": payload}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def marker(plan: Plan, session: Session) -> str:
    return f"[{MANAGED_MARKER} plan={plan.id} session={session.key} hash={content_hash(plan, session)}]"


def parse_marker(description: str | None) -> dict[str, str] | None:
    """Extract {'plan','session','hash'} from a workout description we wrote."""
    if not description:
        return None
    import re

    m = re.search(rf"\[{MANAGED_MARKER} plan=(\S+) session=(\S+) hash=(\w+)\]", description)
    return {"plan": m[1], "session": m[2], "hash": m[3]} if m else None


def build_workout(plan: Plan, session: Session, *, with_marker: bool = True) -> dict[str, Any]:
    """Garmin workout JSON for one session (ready for upload_workout)."""
    b = _Builder(plan, session)
    steps = b.steps(session.steps)
    description = (session.notes or "").strip()
    if with_marker:
        description = (description + "\n\n" if description else "") + marker(plan, session)
    workout: dict[str, Any] = {
        "workoutName": plan.workout_name(session),
        "sportType": SPORT[session.sport],
        "estimatedDurationInSecs": int(round(b.est_seconds)),
        "workoutSegments": [
            {"segmentOrder": 1, "sportType": SPORT[session.sport], "workoutSteps": steps}
        ],
    }
    if description:
        workout["description"] = description
    if session.sport == "swimming":
        workout["poolLength"] = pool_length(plan, session)
        workout["poolLengthUnit"] = dict(POOL_METERS)
        workout["estimatedDistanceInMeters"] = round(b.est_meters, 1)
    return workout


def stroke_label(step: TimedStep) -> str:
    """' free, pull buoy' style suffix for swim steps ('' otherwise)."""
    parts = [s.replace("_", " ") for s in ((step.stroke or "").strip().lower(), (step.equipment or "").strip().lower()) if s]
    return (" " + ", ".join(parts)) if parts else ""


def estimated_seconds(plan: Plan, session: Session) -> int:
    return build_workout(plan, session, with_marker=False)["estimatedDurationInSecs"]


# --------------------------------------------------------------------------- preview


def _end_label(step: TimedStep) -> str:
    if step.duration is not None:
        return fmt_duration(parse_duration(step.duration))
    if step.distance is not None:
        return fmt_distance(parse_distance(step.distance))
    return "until lap button"


def step_lines(plan: Plan, steps, indent: str = "    ", prefix: str = "") -> list[str]:
    lines = []
    for n, step in enumerate(steps, 1):
        num = f"{prefix}{n}."
        if isinstance(step, RepeatStep):
            skip = " (skip last rest)" if step.skip_last_rest else ""
            lines.append(f"{indent}{num} Repeat {step.count}x{skip}:")
            lines += step_lines(plan, step.steps, indent + "    ", f"{prefix}{n}.")
        elif isinstance(step, ExerciseStep):
            work = f"{step.reps} reps" if step.reps is not None else fmt_duration(parse_duration(step.duration))
            weight = f" @ {step.weight_kg:g} kg" if step.weight_kg is not None else ""
            rest = fmt_duration(parse_duration(step.rest))
            rpe = f", {step.rpe_text}" if step.rpe is not None else ""
            lines.append(f"{indent}{num} {step.exercise}: {step.sets} x {work}{weight}{rpe}, rest {rest}")
        else:
            target = step.target.resolve(plan.athlete).label if step.target else "no target"
            note = f"  ({step.note})" if step.note else ""
            lines.append(f"{indent}{num} {step.type.capitalize()} {_end_label(step)}{stroke_label(step)} @ {target}{note}")
    return lines


def session_block(plan: Plan, session: Session, status: str = "") -> str:
    day = WEEKDAYS[session.date.weekday()][:3].capitalize()
    est = fmt_duration(estimated_seconds(plan, session))
    head = f"{session.date} {day}  {session.sport.upper():<8} {plan.workout_name(session)}  (~{est})"
    if status:
        head = f"{head}  [{status}]"
    if session.skipped:
        head = f"{head}  [SKIPPED: {session.skipped}; not sent to Garmin]"
    lines = [head]
    if session.sport == "swimming":
        w = build_workout(plan, session, with_marker=False)
        lines.append(f"    Pool {w['poolLength']:g} m, total {fmt_distance(w['estimatedDistanceInMeters'])}")
    if session.notes:
        lines.append(f"    Notes: {session.notes.strip()}")
    lines += step_lines(plan, session.steps)
    return "\n".join(lines)


def plan_preview(plan: Plan) -> str:
    """Full date -> session -> steps listing for the whole plan."""
    sessions = sorted(plan.sessions, key=lambda s: (s.date, s.sport))
    out = [f"Plan '{plan.name}' (id {plan.id}), {len(sessions)} sessions, "
           f"{plan.start_date} to {plan.end_date}. Garmin names start with {plan.tag}.", ""]
    week = None
    for s in sessions:
        wk = (s.date - plan.start_date).days // 7 + 1
        if wk != week:
            week = wk
            out.append(f"=== Week {wk} ===")
        out.append(session_block(plan, s))
        out.append("")
    return "\n".join(out).rstrip() + "\n"
