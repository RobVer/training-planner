"""Turn a plan into JSON for the calendar view (shared by the static export and the local web app)."""

from __future__ import annotations

import json
from typing import Any

from .mapping import build_workout, estimated_seconds, stroke_label, swim_seconds_per_100m
from .sports import SPORTS
from .web import assemble
from .plan import (
    ExerciseStep,
    Plan,
    RepeatStep,
    TimedStep,
    parse_distance,
    parse_duration,
)

PLACEHOLDER = "/*__PLAN_DATA__*/null"


def _level(plan: Plan, sport: str, step: TimedStep) -> float:
    """Rough 0..1 intensity for drawing the workout profile (the middle of the target range)."""
    lo, hi = _level_range(plan, sport, step)
    return (lo + hi) / 2


def _level_range(plan: Plan, sport: str, step: TimedStep) -> tuple[float, float]:
    """Rough 0..1 intensity at the easy and the hard end of the step's target (equal when it has no range)."""
    clamp = lambda x: max(0.1, min(1.0, x))  # noqa: E731
    if step.type == "rest":
        return 0.06, 0.06
    if step.target is None:
        return 0.22, 0.22
    t = step.target.resolve(plan.athlete)
    if t.kind == "pace":  # low = slow end, high = fast end (m/s)
        return clamp((t.low - 2.4) / 2.5), clamp((t.high - 2.4) / 2.5)
    if t.kind == "hr":
        return clamp((t.low - 100) / 90), clamp((t.high - 100) / 90)
    if t.kind == "hr_zone":  # the zone's band: from the top of the zone below to its own top
        return (t.zone - 1) / 5 + 0.04, t.zone / 5
    if t.kind == "power":
        ftp = plan.athlete.ftp_w or 250
        return clamp(t.low / ftp / 1.2), clamp(t.high / ftp / 1.2)
    if t.kind == "power_zone":
        return (t.zone - 1) / 7 + 0.03, t.zone / 7
    if t.kind == "swim_intensity":
        v = SWIM_LEVEL.get(t.zone, 0.5)
        return v, v
    if t.kind == "css_offset":
        v = max(0.15, min(1.0, 0.8 - t.low / 40))
        return v, v
    return 0.3, 0.3


# swim intensity id -> drawing level
SWIM_LEVEL = {1: 0.15, 2: 0.22, 3: 0.32, 4: 0.5, 5: 0.75, 6: 0.88, 7: 1.0, 8: 0.85, 9: 0.6, 10: 0.6}


def _seconds(plan: Plan, sport: str, step: TimedStep) -> float:
    if step.duration is not None:
        return parse_duration(step.duration)
    if step.distance is not None:
        meters = parse_distance(step.distance)
        t = step.target.resolve(plan.athlete) if step.target is not None else None
        if sport == "swimming":
            return meters / 100 * swim_seconds_per_100m(plan, t)
        if t is not None and t.kind == "pace":
            return meters / ((t.low + t.high) / 2)
        if sport == "cycling":
            return meters / 8.3
        return meters / 1000 * 330
    return 60


def _walk(plan: Plan, sport: str, steps, depth: int, lines: list, profile: list, prefix: str = "") -> None:
    for n, step in enumerate(steps, 1):
        num = f"{prefix}{n}"
        if isinstance(step, RepeatStep):
            lines.append({"depth": depth, "num": num, "kind": "repeat", "count": step.count,
                          "skip": step.skip_last_rest, "note": step.note or ""})
            inner_lines: list = []
            inner_profile: list = []
            _walk(plan, sport, step.steps, depth + 1, inner_lines, inner_profile, f"{num}.")
            lines.extend(inner_lines)
            for i in range(step.count):
                chunk = inner_profile
                if step.skip_last_rest and i == step.count - 1 and chunk and chunk[-1]["type"] in ("recovery", "rest"):
                    chunk = chunk[:-1]
                profile.extend(chunk)
        elif isinstance(step, ExerciseStep):
            rest = parse_duration(step.rest)
            lines.append({"depth": depth, "num": num, "kind": "exercise", "name": step.exercise,
                          "sets": step.sets, "reps": step.reps,
                          "dur": parse_duration(step.duration) if step.duration is not None else None,
                          "kg": step.weight_kg, "rest": rest, "rpe": step.rpe_text[4:] if step.rpe is not None else None,
                          "note": step.note or ""})
            work_s = step.reps * 4 if step.reps is not None else parse_duration(step.duration)
            for _ in range(step.sets):
                profile.append({"s": work_s + 20, "lvl": 0.42, "type": "exercise", "ln": num})
                profile.append({"s": rest, "lvl": 0.06, "type": "rest", "ln": num})
            if profile and profile[-1]["type"] == "rest":
                profile[-1]["s"] = rest
        else:
            end = ({"t": "time", "v": parse_duration(step.duration)} if step.duration is not None
                   else {"t": "dist", "v": parse_distance(step.distance)} if step.distance is not None
                   else {"t": "lap"})
            tgt = None
            if step.target is not None:
                r = step.target.resolve(plan.athlete)
                tgt = {"kind": r.kind, "low": r.low, "high": r.high, "zone": r.zone, "label": r.label}
            lines.append({"depth": depth, "num": num, "kind": step.type, "end": end,
                          "stroke": stroke_label(step).strip(), "tgt": tgt, "note": step.note or ""})
            lo, hi = _level_range(plan, sport, step)
            profile.append({"s": _seconds(plan, sport, step), "lvl": (lo + hi) / 2, "lo": lo, "hi": hi,
                            "type": step.type, "ln": num})


def _run_meters(plan: Plan, steps) -> float:
    """Estimated running distance: given distances, else time x the target pace (or ~5:30/km)."""
    total = 0.0
    for step in steps:
        if isinstance(step, RepeatStep):
            inner = _run_meters(plan, step.steps) * step.count
            last = step.steps[-1]
            if step.skip_last_rest and isinstance(last, TimedStep) and last.type in ("recovery", "rest"):
                inner -= _run_meters(plan, [last])
            total += inner
        elif isinstance(step, TimedStep):
            if step.distance is not None:
                total += parse_distance(step.distance)
            else:
                t = step.target.resolve(plan.athlete) if step.target is not None else None
                speed = (t.low + t.high) / 2 if t is not None and t.kind == "pace" else 1000 / 330
                total += _seconds(plan, "running", step) * speed
    return total




def plan_data(plan: Plan) -> dict[str, Any]:
    sessions = []
    # By date; workouts on the same day keep their order in the plan file (the order they're done in).
    for s in sorted(plan.sessions, key=lambda s: s.date):
        lines: list = []
        profile: list = []
        _walk(plan, s.sport, s.steps, 0, lines, profile)
        item = {
            "key": s.key, "date": s.date.isoformat(), "sport": s.sport, "title": s.title,
            "name": plan.workout_name(s), "notes": s.notes or "", "est": estimated_seconds(plan, s),
            "lines": lines, "profile": profile,
        }
        if s.skipped:
            item["skipped"] = s.skipped
        if s.completed:
            item["completed"] = True
        if s.sport == "running":
            item["plan_m"] = round(_run_meters(plan, s.steps))  # weekly load overview only
        if s.sport == "swimming":
            w = build_workout(plan, s, with_marker=False)
            item["distance_m"] = w["estimatedDistanceInMeters"]
            item["pool_m"] = w["poolLength"]
        sessions.append(item)
    used = [k for k in SPORTS if any(s.sport == k for s in plan.sessions)]
    return {
        "sports": {k: {"label": SPORTS[k].label, "color": SPORTS[k].color, "volume": SPORTS[k].volume,
                       "icon": SPORTS[k].icon} for k in used},
        "all_sports": {k: {"label": s.label, "color": s.color, "icon": s.icon} for k, s in SPORTS.items()},
        "id": plan.id, "name": plan.name, "notes": plan.notes or "", "tag": plan.tag,
        "start": plan.start_date.isoformat(), "end": plan.end_date.isoformat(), "timezone": plan.timezone,
        "ftp": plan.athlete.ftp_w, "blocked": plan.athlete.blocked_weekdays,
        "blocked_labels": plan.athlete.blocked_labels, "week_labels": {str(k): v for k, v in plan.week_labels.items()},
        "goal": {"date": plan.goal.date.isoformat(), "name": plan.goal.name} if plan.goal else None,
        "checks": _checks(plan),
        "sessions": sessions,
    }


def _checks(plan: Plan) -> list[dict[str, Any]]:
    """How the workouts fit together (loadcheck), for the calendar's week warnings. Imported here, not at the top:
    loadcheck itself builds on this module."""
    from .loadcheck import check_items

    return check_items(plan)


def _read_template() -> str:
    return assemble("plan_view.html")  # the page with its parts (web/view/) filled in


# Loaded once at import so a long-running process always pairs this page with the data format of
# the Python code it started with (reading it per request mixed old data with a newer page).
_TEMPLATE = _read_template()


def template() -> str:
    return _TEMPLATE


def render_html(plan: Plan) -> str:
    """Static page fragment (title/style/body content/script) with the plan embedded."""
    data = json.dumps(plan_data(plan), ensure_ascii=False).replace("</", "<\\/")
    html = template()
    if PLACEHOLDER not in html:
        raise RuntimeError("plan_view.html is missing the data placeholder")
    return html.replace(PLACEHOLDER, data)
